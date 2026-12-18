"""Cek sintaks (AST) semua skrip, aturan baseline yang dikunci (config.BASELINE), dan urutan run_all.py."""

import ast
import unittest

from _path import PAPER_DIR  # noqa: F401  (menambah scripts/ ke sys.path)

import config


class TestSyntax(unittest.TestCase):
    def test_all_scripts_parse(self):
        files = sorted((PAPER_DIR / "scripts").glob("*.py")) + sorted((PAPER_DIR / "literature").glob("*.py"))
        self.assertGreater(len(files), 10)
        for f in files:
            with self.subTest(file=f.name):
                ast.parse(f.read_text(encoding="utf-8"), filename=str(f))


class TestLockedBaseline(unittest.TestCase):
    def test_baseline_matches_locked_rules(self):
        self.assertEqual(config.BASELINE, {"min_confidence": 3, "max_duration_h": 720, "dock_scope": "all",
                                           "overlap": "drop"})
        self.assertEqual(config.OVERLAP_KEY, "vessel_ssvid")          # tumpang-tindih per MMSI
        self.assertEqual(config.SHIPTYPE_GROUP["GEAR"], "Excluded")    # GEAR dibuang
        self.assertEqual(config.LOCAL_TZ, "Asia/Singapore")           # bulan menurut waktu lokal UTC+8
        self.assertEqual(config.FACILITY_RADIUS_KM, 4.0)
        self.assertEqual(config.FACILITY_AMBIGUOUS_GAP_KM, 0.5)

    def test_grid_has_48_configs_and_one_baseline(self):
        g = config.grid()
        self.assertEqual(len(g), 48)
        self.assertEqual(sum(c["is_baseline"] for c in g), 1)
        self.assertEqual(len({c["config_id"] for c in g}), 48)

    def test_decomposition_periods_are_twelve_months(self):
        import pandas as pd
        for comp, spec in config.DECOMPOSITION.items():
            for side, (lo, hi) in spec.items():
                with self.subTest(comp=comp, side=side):
                    n = (pd.Period(hi, "M") - pd.Period(lo, "M")).n + 1
                    self.assertEqual(n, 12)


class TestRunAllAndPaths(unittest.TestCase):
    def test_run_all_steps_exist_and_checksums_bracket_the_run(self):
        import run_all
        self.assertEqual(run_all.STEPS[0], ["freeze_gfw_dataset.py"])
        self.assertEqual(run_all.STEPS[-1], ["freeze_gfw_dataset.py", "--verify"])   # cek checksum di akhir
        for step in run_all.STEPS:
            self.assertTrue((PAPER_DIR / "scripts" / step[0]).exists(), step[0])

    def test_reference_files_fall_back_to_repository_copies(self):
        import tempfile
        from pathlib import Path
        with tempfile.TemporaryDirectory() as tmp:
            raw, repo = Path(tmp) / "raw.csv", Path(tmp) / "repo.csv"
            self.assertEqual(config._first_existing(raw, repo), raw)        # tidak ada: lokasi utama disebut
            repo.write_text("x", encoding="utf-8")
            self.assertEqual(config._first_existing(raw, repo), repo)
            raw.write_text("x", encoding="utf-8")
            self.assertEqual(config._first_existing(raw, repo), raw)


if __name__ == "__main__":
    unittest.main()
