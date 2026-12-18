"""Tes scripts/check_gfw_version.py dengan respons API tiruan (tanpa internet, tanpa token)."""

import csv
import io
import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import pandas as pd

from _path import PAPER_DIR  # noqa: F401

import check_gfw_version as cgv
import config


def entry(eid, start, conf=4, anchor="sgp-singapore"):
    return {"id": eid, "type": "port_visit", "start": start, "end": "2023-10-06T02:00:00.000Z",
            "position": {"lat": 1.2655, "lon": 103.8204}, "regions": {"eez": ["8485"], "rfmo": ["WCPFC", "ACAP"]},
            "distances": {"startDistanceFromShoreKm": 1}, "vessel": {"id": "v1", "name": "A", "ssvid": "563000000"},
            "port_visit": {"visitId": "x", "confidence": conf, "durationHrs": 12.5,
                           "startAnchorage": {"id": anchor, "lat": 1.26, "lon": 103.82, "atDock": False},
                           "intermediateAnchorage": {"id": anchor}, "endAnchorage": {"id": anchor, "atDock": True}}}


def response(status=200, payload=None, text=""):
    r = mock.Mock(status_code=status, text=text)
    r.json.return_value = payload
    r.raise_for_status = mock.Mock()
    return r


def to_frame(entries):
    buf = io.StringIO()
    w = csv.DictWriter(buf, fieldnames=cgv.CSV_FIELDS)
    w.writeheader()
    w.writerows(cgv.flatten_event(e) for e in entries)
    buf.seek(0)
    return pd.read_csv(buf, dtype=str, keep_default_na=False)


class TestFetch(unittest.TestCase):
    def test_pagination_follows_next_offset(self):
        pages = [response(payload={"entries": [entry("a", "2023-10-05T01:00:00Z")], "total": 2, "nextOffset": 1,
                                   "metadata": {"datasets": ["v5.0"]}}),
                 response(payload={"entries": [entry("b", "2023-10-05T02:00:00Z")], "total": 2, "nextOffset": None})]
        with mock.patch.object(cgv.requests, "post", side_effect=pages) as post:
            got_pages, entries = cgv.fetch_day("tok", "v5.0", "2023-10-05")
        self.assertEqual([e["id"] for e in entries], ["a", "b"])
        self.assertEqual(len(got_pages), 2)
        body = post.call_args_list[0].kwargs["json"]
        self.assertEqual(body["datasets"], ["public-global-port-visits-events:v5.0"])
        self.assertEqual((body["startDate"], body["endDate"]), ("2023-10-05", "2023-10-06"))
        self.assertEqual(post.call_args_list[1].kwargs["params"]["offset"], 1)

    def test_rejected_dataset_and_bad_token(self):
        with mock.patch.object(cgv.requests, "post", return_value=response(422, text="unknown dataset")):
            with self.assertRaises(cgv.DatasetUnavailable):
                cgv.fetch_day("tok", "v4.0", "2023-10-05")
        with mock.patch.object(cgv.requests, "post", return_value=response(401)):
            with self.assertRaises(SystemExit):
                cgv.fetch_day("tok", "v4.0", "2023-10-05")

    def test_keep_day_uses_utc_start_date(self):
        es = [entry("a", "2023-10-05T23:59:00Z"), entry("b", "2023-10-04T20:00:00Z")]
        self.assertEqual([e["id"] for e in cgv.keep_day(es, "2023-10-05")], ["a"])


class TestFlattenAndCompare(unittest.TestCase):
    def test_flatten_matches_downloader_columns(self):
        row = cgv.flatten_event(entry("a", "2023-10-05T01:00:00Z"))
        self.assertEqual(list(row), cgv.CSV_FIELDS)
        self.assertEqual(len(cgv.CSV_FIELDS), 43)
        self.assertEqual(row["rfmo"], "ACAP;WCPFC")                 # urut dan unik, seperti berkas snapshot
        self.assertEqual((row["startAnchorage_atDock"], row["endAnchorage_atDock"]), (False, True))

    def test_compare_identical_and_changed(self):
        frozen = to_frame([entry("a", "2023-10-05T01:00:00Z"), entry("b", "2023-10-05T02:00:00Z")])
        same = cgv.compare(frozen, to_frame([entry("a", "2023-10-05T01:00:00Z"), entry("b", "2023-10-05T02:00:00Z")]))
        self.assertTrue(cgv.identical(same))
        changed = cgv.compare(frozen, to_frame([entry("a", "2023-10-05T01:00:00Z", conf=3),
                                                entry("c", "2023-10-05T03:00:00Z")]))
        self.assertEqual((changed["n_common_ids"], changed["n_common_identical"]), (1, 0))
        self.assertEqual((changed["n_only_frozen"], changed["n_only_api"]), (1, 1))
        self.assertFalse(cgv.identical(changed))

    def test_verdict_picks_the_identical_version(self):
        ok = {"available": True, "n_only_frozen": 0, "n_only_api": 0, "n_common_ids": 5, "n_common_identical": 5}
        bad = {**ok, "n_only_api": 3}
        res = pd.DataFrame([{"version": "v4.0", "day": "d1", **ok}, {"version": "v4.0", "day": "d2", **ok},
                            {"version": "v5.0", "day": "d1", **ok}, {"version": "v5.0", "day": "d2", **bad}])
        self.assertEqual(cgv.verdict(res), ["v4.0"])


class TestSameFiles(unittest.TestCase):
    def test_identical_content_regardless_of_row_order(self):
        es = [entry("a", "2023-10-05T01:00:00Z"), entry("b", "2023-10-05T02:00:00Z")]
        with tempfile.TemporaryDirectory() as tmp, \
                mock.patch.object(config, "GFW_VERSION_CHECK_DIR", Path(tmp) / "output_v5"):
            cgv.save_day("v3.1", "2023-10-05", [], es)
            cgv.save_day("v4.0", "2023-10-05", [], list(reversed(es)))
            cgv.save_day("v5.0", "2023-10-05", [], es[:1])
            self.assertTrue(cgv.same_files(["v3.1", "v4.0"], "2023-10-05"))
            self.assertFalse(cgv.same_files(["v3.1", "v5.0"], "2023-10-05"))
            self.assertFalse(cgv.same_files(["v3.1", "v3.0"], "2023-10-05"))   # v3.0 belum diunduh


class TestConfig(unittest.TestCase):
    def test_each_version_has_its_own_folder_outside_frozen_data(self):
        dirs = [cgv.out_dir(v) for v in config.GFW_VERSION_CHECK_DATASETS]
        self.assertEqual(len(set(dirs)), len(dirs))
        for d in dirs:
            self.assertNotEqual(d, config.GFW_RAW_DIR)
            self.assertNotIn(config.GFW_RAW_DIR, d.parents)
            self.assertTrue(d == config.GFW_VERSION_CHECK_DIR or config.GFW_VERSION_CHECK_DIR in d.parents)


class TestDownloadSafety(unittest.TestCase):
    def test_no_token_stops_before_writing(self):
        with tempfile.TemporaryDirectory() as tmp, mock.patch.dict(os.environ, {}, clear=True), \
                mock.patch.object(config, "GFW_VERSION_CHECK_DIR", Path(tmp) / "output_v5"):
            with self.assertRaises(SystemExit):
                cgv.download(["2023-10-05"], ["v5.0"], force=False)
            self.assertFalse((Path(tmp) / "output_v5").exists())

    def test_writes_only_inside_check_folder_and_skips_existing(self):
        with tempfile.TemporaryDirectory() as tmp, mock.patch.dict(os.environ, {"GFW_API_TOKEN": "tok"}), \
                mock.patch.object(config, "GFW_VERSION_CHECK_DIR", Path(tmp) / "output_v5"), \
                mock.patch.object(cgv, "fetch_day", return_value=([{"metadata": {}}],
                                                                  [entry("a", "2023-10-05T01:00:00Z")])) as fd:
            cgv.download(["2023-10-05"], ["v5.0", "v4.0"], force=False)
            cgv.download(["2023-10-05"], ["v5.0", "v4.0"], force=False)   # kedua kali: dilewati
            files = sorted(p.relative_to(tmp).as_posix() for p in Path(tmp).rglob("*") if p.is_file())
        self.assertEqual(fd.call_count, 2)
        self.assertTrue(all(f.startswith("output_v5/") for f in files))
        self.assertIn("output_v5/2023/10/2023-10-05_port_visits.csv", files)
        self.assertIn("output_v5/pembanding_v4.0/2023/10/2023-10-05_port_visits.csv", files)
        self.assertNotEqual(config.GFW_VERSION_CHECK_DIR, config.GFW_RAW_DIR)


if __name__ == "__main__":
    unittest.main()
