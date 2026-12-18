"""Uji skrip unduh publik (fetch_gfw_port_visits.py, fetch_gfw_vessel_identity.py) dengan API tiruan, tanpa internet."""

import csv
import hashlib
import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import requests

from _path import PAPER_DIR  # noqa: F401

import check_gfw_version as cgv
import fetch_gfw_port_visits as fpv
import fetch_gfw_vessel_identity as fvi


def event(eid, start, vessel="v1"):
    return {"id": eid, "type": "port_visit", "start": start, "end": start, "position": {"lat": 1.2, "lon": 103.8},
            "regions": {"eez": ["8486"]}, "distances": {}, "vessel": {"id": vessel, "name": "X", "ssvid": "1"},
            "port_visit": {"visitId": eid, "confidence": 4, "durationHrs": 2.5,
                           "startAnchorage": {"id": "sgp-singapore", "atDock": True}}}


def read_rows(path):
    with open(path, encoding="utf-8", newline="") as f:
        return list(csv.DictReader(f))


class TestPortVisits(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.out = Path(self.tmp.name)
        self.addCleanup(self.tmp.cleanup)
        # tidak ada manifest beku -> guard_frozen tidak memeriksa apa pun kecuali diuji khusus
        p = mock.patch.object(fpv, "MANIFEST", self.out / "no_manifest.csv")
        p.start()
        self.addCleanup(p.stop)

    def test_day_list_inclusive_and_checked(self):
        self.assertEqual(fpv.day_list("2024-02-28", "2024-03-01"), ["2024-02-28", "2024-02-29", "2024-03-01"])
        with self.assertRaises(ValueError):
            fpv.day_list("2024-03-02", "2024-03-01")

    def test_download_keeps_only_events_starting_on_the_day_and_resumes(self):
        def fake_fetch(token, version, day):
            self.assertEqual((token, version), ("tok", "v4.0"))
            # event yang mulai sehari sebelumnya ikut dikembalikan API (overlap) dan harus dibuang
            return [], [event(f"{day}-a", f"{day}T01:00:00.000Z"), event(f"{day}-b", f"{day}T23:00:00.000Z"),
                        event("old", "2024-01-30T10:00:00.000Z")]

        with mock.patch.dict(os.environ, {"GFW_API_TOKEN": "tok"}), \
                mock.patch.object(fpv, "fetch_day", side_effect=fake_fetch) as fetch:
            rc = fpv.main(["--out", str(self.out), "--start", "2024-01-31", "--end", "2024-02-01"])
            self.assertEqual(rc, 0)
            self.assertEqual(fetch.call_count, 2)
            jan = self.out / "output" / "2024" / "01" / "port_visits.csv"
            feb = self.out / "output" / "2024" / "02" / "port_visits.csv"
            with open(jan, encoding="utf-8", newline="") as f:
                self.assertEqual(next(csv.reader(f)), cgv.CSV_FIELDS)
            self.assertEqual([r["id"] for r in read_rows(jan)], ["2024-01-31-a", "2024-01-31-b"])
            self.assertEqual([r["id"] for r in read_rows(feb)], ["2024-02-01-a", "2024-02-01-b"])
            self.assertEqual(read_rows(jan)[0]["startAnchorage_id"], "sgp-singapore")
            self.assertEqual(fpv.completed_days(self.out, "2024-01-15"), {"2024-01-31"})
            # dijalankan ulang: semua hari sudah selesai, tidak ada permintaan baru
            fpv.main(["--out", str(self.out), "--start", "2024-01-31", "--end", "2024-02-01"])
            self.assertEqual(fetch.call_count, 2)

    def test_interrupted_day_is_not_duplicated(self):
        # baris hari 2024-03-05 sudah tertulis tetapi hari belum tercatat selesai (proses terhenti)
        known = set()
        fpv.append_day(self.out, "2024-03-05", [event("e1", "2024-03-05T01:00:00Z")], known)
        (self.out / "output" / "2024" / "03" / ".completed_days.txt").unlink()
        with mock.patch.dict(os.environ, {"GFW_API_TOKEN": "tok"}), \
                mock.patch.object(fpv, "fetch_day",
                                  return_value=([], [event("e1", "2024-03-05T01:00:00Z"),
                                                     event("e2", "2024-03-05T02:00:00Z")])):
            fpv.main(["--out", str(self.out), "--start", "2024-03-05", "--end", "2024-03-05"])
        rows = read_rows(self.out / "output" / "2024" / "03" / "port_visits.csv")
        self.assertEqual([r["id"] for r in rows], ["e1", "e2"])

    def test_failed_day_is_reported_and_not_marked(self):
        with mock.patch.dict(os.environ, {"GFW_API_TOKEN": "tok"}), \
                mock.patch.object(fpv, "fetch_day", side_effect=requests.exceptions.ConnectionError("down")):
            rc = fpv.main(["--out", str(self.out), "--start", "2024-03-05", "--end", "2024-03-05"])
        self.assertEqual(rc, 1)
        self.assertEqual(fpv.completed_days(self.out, "2024-03-05"), set())

    def test_missing_token_and_dry_run(self):
        env = {k: v for k, v in os.environ.items() if k != "GFW_API_TOKEN"}
        with mock.patch.dict(os.environ, env, clear=True), mock.patch.object(fpv, "fetch_day") as fetch:
            with self.assertRaises(SystemExit):
                fpv.main(["--out", str(self.out), "--start", "2024-03-05", "--end", "2024-03-05"])
            self.assertEqual(fpv.main(["--out", str(self.out), "--dry-run"]), 0)
            fetch.assert_not_called()
        self.assertFalse((self.out / "output").exists())

    def test_refuses_to_write_into_frozen_snapshot(self):
        month = self.out / "output" / "2021" / "01"
        month.mkdir(parents=True)
        frozen = month / "port_visits.csv"
        frozen.write_bytes(b"id,start\nx,2021-01-01T00:00:00Z\n")
        manifest = self.out / "MANIFEST.csv"
        manifest.write_text("file,bytes,sha256\n2021/01/port_visits.csv,"
                            f"{frozen.stat().st_size},{hashlib.sha256(frozen.read_bytes()).hexdigest()}\n",
                            encoding="utf-8")
        with mock.patch.object(fpv, "MANIFEST", manifest), mock.patch.dict(os.environ, {"GFW_API_TOKEN": "tok"}), \
                mock.patch.object(fpv, "fetch_day") as fetch:
            with self.assertRaises(SystemExit):
                fpv.main(["--out", str(self.out), "--start", "2021-01-02", "--end", "2021-01-02"])
            fetch.assert_not_called()
        self.assertEqual(frozen.read_bytes(), b"id,start\nx,2021-01-01T00:00:00Z\n")


class FakeResponse:
    def __init__(self, status, payload=None, headers=None):
        self.status_code, self._payload, self.headers = status, payload, headers or {}

    def json(self):
        return self._payload

    def raise_for_status(self):
        if self.status_code >= 400:
            raise requests.exceptions.HTTPError(f"HTTP {self.status_code}")


PAYLOAD = {
    "dataset": "public-global-vessel-identity:v4.0",
    "selfReportedInfo": [{"ssvid": "563000000", "shipname": "SELF NAME", "flag": "SGP", "shiptype": "OTHER",
                          "transmissionDateFrom": "2020-01-01T00:00:00Z", "messagesCounter": 10}],
    "registryInfo": [{"imo": "9000000", "tonnageGt": 30000, "lengthM": 180.0, "shiptype": "BUNKER"}],
    "registryOwners": [{"name": "OWNER A"}, {"name": None}, {"name": "OWNER B"}],
    "combinedSourcesInfo": [{"shiptypes": [{"name": "CARGO"}], "geartypes": [{"name": "INCONCLUSIVE"}]}],
}


class TestVesselIdentity(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.out = Path(self.tmp.name)
        self.addCleanup(self.tmp.cleanup)
        p = mock.patch.object(fpv, "MANIFEST", self.out / "no_manifest.csv")
        p.start()
        self.addCleanup(p.stop)
        for month, ids in (("01", ["b", "a", "b", ""]), ("02", ["c", "b", "a"])):
            folder = self.out / "output" / "2024" / month
            folder.mkdir(parents=True)
            with open(folder / "port_visits.csv", "w", encoding="utf-8", newline="") as f:
                w = csv.writer(f)
                w.writerow(["id", "vessel_id"])
                w.writerows([[f"e{i}", v] for i, v in enumerate(ids)])

    def test_flatten_follows_source_priority(self):
        row = fvi.flatten_vessel("a", PAYLOAD, fvi.DEFAULT_DATASET)
        self.assertEqual(list(row), fvi.CSV_FIELDS)
        self.assertEqual(row["shiptype"], "CARGO")                  # combined sources first
        self.assertEqual(row["geartype"], "INCONCLUSIVE")
        self.assertEqual(row["tonnageGt"], 30000)
        self.assertEqual(row["lengthMeters"], 180.0)
        self.assertEqual(row["shipname"], "SELF NAME")              # self-reported before registry
        self.assertEqual(row["owner"], "OWNER A; OWNER B")
        self.assertEqual(row["dataset_version"], "public-global-vessel-identity:v4.0")
        no_combined = dict(PAYLOAD, combinedSourcesInfo=[])
        self.assertEqual(fvi.flatten_vessel("a", no_combined, fvi.DEFAULT_DATASET)["shiptype"], "OTHER")
        yearly = {"selfReportedInfo": [{"shiptypesByYear": [{"shiptype": "FISHING"}, {"shiptype": "PASSENGER"}]}]}
        self.assertEqual(fvi.flatten_vessel("a", yearly, fvi.DEFAULT_DATASET)["shiptype"], "PASSENGER")

    def test_vessel_ids_most_frequent_first(self):
        self.assertEqual(fvi.vessel_ids_by_frequency(self.out), ["b", "a", "c"])

    def test_download_found_not_found_and_resume(self):
        answers = {"a": FakeResponse(200, PAYLOAD), "b": FakeResponse(404), "c": FakeResponse(200, {})}

        def fake_get(url, headers, params, timeout):
            self.assertEqual(headers["Authorization"], "Bearer tok")
            self.assertEqual(params, {"dataset": fvi.DEFAULT_DATASET})
            return answers[url.rsplit("/", 1)[1]]

        with mock.patch.dict(os.environ, {"GFW_API_TOKEN": "tok"}), \
                mock.patch.object(fvi.requests, "Session") as session:
            session.return_value.get.side_effect = fake_get
            self.assertEqual(fvi.main(["--out", str(self.out), "--workers", "2"]), 0)
            rows = {r["vessel_id"]: r for r in read_rows(self.out / "dim_vessel.csv")}
            self.assertEqual(set(rows), {"a", "b", "c"})
            self.assertEqual((rows["a"]["status"], rows["a"]["shiptype"], rows["a"]["tonnageGt"]),
                             ("FOUND", "CARGO", "30000"))
            self.assertEqual((rows["b"]["status"], rows["b"]["shiptype"]), ("NOT_FOUND", ""))
            self.assertEqual(rows["c"]["dataset_version"], fvi.DEFAULT_DATASET)
            # dijalankan ulang: tidak ada permintaan baru, tidak ada baris ganda
            calls = session.return_value.get.call_count
            fvi.main(["--out", str(self.out)])
            self.assertEqual(session.return_value.get.call_count, calls)
            self.assertEqual(len(read_rows(self.out / "dim_vessel.csv")), 3)

    def test_rate_limit_retry_and_failure_not_written(self):
        sleeps = []
        session = mock.Mock()
        session.get.side_effect = [FakeResponse(429, headers={"Retry-After": "3"}), FakeResponse(200, PAYLOAD)]
        payload = fvi.get_vessel(session, "tok", "a", fvi.DEFAULT_DATASET, sleep=sleeps.append)
        self.assertEqual(payload, PAYLOAD)
        self.assertEqual(sleeps, [4.5])
        session.get.side_effect = [FakeResponse(429)] * fvi.RETRIES
        with self.assertRaises(requests.exceptions.HTTPError):
            fvi.get_vessel(session, "tok", "a", fvi.DEFAULT_DATASET, sleep=sleeps.append)

        with mock.patch.dict(os.environ, {"GFW_API_TOKEN": "tok"}), \
                mock.patch.object(fvi, "get_vessel", side_effect=requests.exceptions.ConnectionError("down")):
            self.assertEqual(fvi.main(["--out", str(self.out)]), 1)
        self.assertEqual(read_rows(self.out / "dim_vessel.csv"), [])

    def test_unauthorized_stops(self):
        with mock.patch.dict(os.environ, {"GFW_API_TOKEN": "bad"}), \
                mock.patch.object(fvi, "get_vessel", side_effect=fvi.Unauthorized("HTTP 401")):
            with self.assertRaises(SystemExit):
                fvi.main(["--out", str(self.out), "--workers", "1"])

    def test_refuses_to_append_next_to_frozen_snapshot(self):
        frozen = self.out / "output" / "2024" / "01" / "port_visits.csv"
        manifest = self.out / "MANIFEST.csv"
        manifest.write_text("file,bytes,sha256\n2024/01/port_visits.csv,"
                            f"{frozen.stat().st_size},{hashlib.sha256(frozen.read_bytes()).hexdigest()}\n",
                            encoding="utf-8")
        with mock.patch.object(fpv, "MANIFEST", manifest), mock.patch.dict(os.environ, {"GFW_API_TOKEN": "tok"}), \
                mock.patch.object(fvi, "get_vessel") as get:
            with self.assertRaises(SystemExit):
                fvi.main(["--out", str(self.out)])
            get.assert_not_called()
        self.assertFalse((self.out / "dim_vessel.csv").exists())

    def test_dry_run_needs_no_token(self):
        env = {k: v for k, v in os.environ.items() if k != "GFW_API_TOKEN"}
        with mock.patch.dict(os.environ, env, clear=True), mock.patch.object(fvi, "get_vessel") as get:
            self.assertEqual(fvi.main(["--out", str(self.out), "--dry-run"]), 0)
            get.assert_not_called()
        self.assertFalse((self.out / "dim_vessel.csv").exists())


if __name__ == "__main__":
    unittest.main()
