"""Tes fungsi bersama di scripts/common.py dengan data sintetis."""

import json
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import numpy as np
import pandas as pd

from _path import PAPER_DIR  # noqa: F401

import common
import config


def events(rows):
    """rows: (mmsi, start_jam, end_jam, confidence, start_dock, end_dock)."""
    t0 = pd.Timestamp("2024-01-01", tz="UTC")
    df = pd.DataFrame(rows, columns=["vessel_ssvid", "s", "e", "confidence", "start_dock", "end_dock"])
    df["start_utc"] = t0 + pd.to_timedelta(df["s"], unit="h")
    df["end_utc"] = t0 + pd.to_timedelta(df["e"], unit="h")
    df["duration_h"] = df["e"] - df["s"]
    return df.drop(columns=["s", "e"])


class TestOverlapsAndRules(unittest.TestCase):
    def test_flag_overlaps_marks_later_overlapping_visit(self):
        df = events([("A", 0, 10, 4, False, False), ("A", 5, 8, 4, False, False),
                     ("A", 12, 15, 4, False, False), ("B", 0, 5, 4, False, False)])
        self.assertEqual(common.flag_overlaps(df, "vessel_ssvid").tolist(), [False, True, False, False])

    def test_apply_rules_order_and_counts(self):
        df = events([("A", 0, 10, 2, False, False),     # confidence 2 -> dibuang
                     ("B", 0, 800, 3, True, False),     # > 720 jam -> dibuang (bukan di-clip)
                     ("C", 0, 720, 3, False, False),    # tepat 720 jam -> dipertahankan
                     ("D", 0, 10, 4, False, True),
                     ("D", 5, 8, 4, False, True)])      # tumpang-tindih MMSI D -> dibuang
        kept, trail = common.apply_rules(df, 3, 720, "all", "drop")
        self.assertEqual(sorted(kept["vessel_ssvid"]), ["C", "D"])
        self.assertEqual(trail["n_remaining"].tolist(), [5, 4, 3, 3, 2])
        self.assertTrue((kept["duration_h"] <= 720).all())
        docked, _ = common.apply_rules(df, 3, None, "any_dock", "keep")
        self.assertEqual(sorted(docked["vessel_ssvid"]), ["B", "D", "D"])

    def test_apply_rules_rejects_unknown_scope(self):
        df = events([("A", 0, 1, 4, False, False)])
        with self.assertRaises(ValueError):
            common.apply_rules(df, 3, 720, "berth", "drop")

    def test_duration_stats(self):
        s = common.duration_stats(pd.DataFrame({"duration_h": [1.0, 2, 3, 4, 1000]}))
        self.assertEqual(s["n_events"], 5)
        self.assertAlmostEqual(s["dur_median_h"], 3.0)
        self.assertAlmostEqual(s["dur_p90_h"], 4 + 0.6 * 996)
        self.assertAlmostEqual(s["pct_over_720h"], 20.0)
        self.assertTrue(np.isnan(common.duration_stats(pd.DataFrame({"duration_h": []}))["dur_median_h"]))


class TestGeo(unittest.TestCase):
    def test_haversine_one_degree_latitude(self):
        self.assertAlmostEqual(common.haversine_km(0, 0, 1, 0), 111.195, delta=0.01)

    def test_match_facilities_labels(self):
        fac = pd.DataFrame({"facility_name": ["F1", "F2", "F3"], "latitude": [0.0, 0.0, 1.0],
                            "longitude": [0.0, 0.03, 1.0]})
        pts = pd.DataFrame({"lat": [0.0, 0.0, 0.0, 0.5], "lon": [-0.02, 0.005, 0.015, 0.5]})
        out = common.match_facilities(pts, fac)
        self.assertEqual(out["facility_match_quality"].tolist(), ["Tunggal", "Jelas", "Ambigu", None])
        self.assertEqual(out["facility_name"].tolist()[:2], ["F1", "F1"])
        self.assertIsNone(out["facility_name"].iloc[3])


class TestRecordNumbers(unittest.TestCase):
    def test_typographic_minus_and_negative_zero(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "numbers.json"
            with mock.patch.object(config, "NUMBERS_FILE", path):
                common.record_numbers("tes", {"t.zero": (-0.001, "{:.2f}"), "t.neg": (-0.25, "{:.2f}"),
                                              "t.small": (-0.004, "{:.3f}"), "t.int": (1234, "{:,}"),
                                              "t.ci": ("-0.05 to 0.17", "{}")})
                common.record_numbers("tes", {"t.more": (np.float64(2.5), "{:.1f}")})   # menggabung, tidak menimpa
            data = json.loads(path.read_text(encoding="utf-8"))
        shown = {k: v["display"] for k, v in data.items()}
        self.assertEqual(shown["t.zero"], "0.00")
        self.assertEqual(shown["t.neg"], "−0.25")
        self.assertEqual(shown["t.small"], "−0.004")
        self.assertEqual(shown["t.int"], "1,234")
        self.assertEqual(shown["t.ci"], "−0.05 to 0.17")
        self.assertEqual(shown["t.more"], "2.5")
        self.assertIsInstance(data["t.more"]["value"], float)


if __name__ == "__main__":
    unittest.main()
