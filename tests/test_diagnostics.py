"""Tes analisis pendukung pada data sintetis: integrity_checks, cargo_gap, noise_ceiling, holdout_validation,
compare_bpbatam_reentry."""

import tempfile
import unittest
from pathlib import Path
from unittest import mock

import numpy as np
import pandas as pd

from _path import PAPER_DIR  # noqa: F401

import cargo_gap
import compare_bpbatam_reentry as cbr
import config
import holdout_validation as hv
import integrity_checks as ic
import noise_ceiling as nc


class TestIntegrity(unittest.TestCase):
    def test_daily_counts_reads_logs_and_duplicates(self):
        with tempfile.TemporaryDirectory() as tmp:
            files = []
            for month, starts in [("01", ["2021-01-01T01:00:00Z", "2021-01-01T05:00:00Z", "2021-01-02T00:00:00Z"]),
                                  ("02", ["2021-02-01T03:00:00Z"])]:
                d = Path(tmp) / "2021" / month
                d.mkdir(parents=True)
                ids = ["a", "b", "c"] if month == "01" else ["c"]          # 'c' muncul dua kali
                pd.DataFrame({"id": ids, "start": starts}).to_csv(d / "port_visits.csv", index=False)
                (d / ".completed_days.txt").write_text(f"2021-{month}-01\n", encoding="utf-8")
                files.append(d / "port_visits.csv")
            counts, completed, n_dup, n = ic.daily_counts(files)
        self.assertEqual(counts.to_dict(), {"2021-01-01": 2, "2021-01-02": 1, "2021-02-01": 1})
        self.assertEqual(completed, {"2021-01-01", "2021-02-01"})
        self.assertEqual((n_dup, n), (1, 4))

    def test_flag_low_days_finds_planted_dip_and_zero_day(self):
        rng = np.random.default_rng(3)
        days = pd.date_range("2024-01-01", "2024-03-31", freq="D").strftime("%Y-%m-%d")
        counts = pd.Series(rng.integers(390, 411, len(days)), index=days)
        counts.loc["2024-02-10"] = 150
        counts = counts.drop("2024-03-05")                     # hari tanpa event
        daily = ic.flag_low_days(counts, "2024-01-01", "2024-03-31")
        self.assertEqual(len(daily), 91)
        self.assertEqual(set(daily.loc[daily["low"], "day"]), {"2024-02-10", "2024-03-05"})
        runs = ic.low_runs(daily)
        self.assertEqual(len(runs), 2)
        self.assertTrue((runs["deficit_events"] > 0).all())

    def test_pdf_text_calls_pdftotext_raw(self):
        fake = mock.Mock(stdout="Kunjungan Kapal".encode("utf-8"))
        with mock.patch.object(ic.subprocess, "run", return_value=fake) as run:
            self.assertEqual(ic.pdf_text(Path("laporan.pdf")), "Kunjungan Kapal")
        self.assertEqual(run.call_args[0][0][:2], ["pdftotext", "-raw"])

    def test_parse_summary_handles_both_separators(self):
        text = ("Kunjungan Kapal Barang periode Januari-September mencapai 22.509 Call dan\n 39,002,566 GT.\n"
                "Kunjungan Kapal Penumpang periode Januari-Desember mencapai 78.307 Call\n dan 14.451.664 GT.")
        self.assertEqual(ic.parse_summary(text), {"Barang": (22509, 39002566), "Penumpang": (78307, 14451664)})

    def test_derived_deviation_uses_direct_neighbours_only(self):
        bp = pd.DataFrame({"group": "X", "month": ["2025-06", "2025-07", "2025-08", "2025-10", "2025-11"],
                           "calls": [100.0, 150.0, 100.0, 80.0, 90.0],
                           "source": ["direct", "derived", "direct", "derived", "direct"]})
        dev = ic.derived_deviation(bp)
        self.assertEqual(dev["month"].tolist(), ["2025-07"])     # 2025-10 tidak punya tetangga 2025-09
        self.assertAlmostEqual(dev["deviation_pct"].iloc[0], 50.0)


class TestCargoGap(unittest.TestCase):
    def test_reclassify_moves_only_large_other(self):
        df = pd.DataFrame({"shiptype": ["OTHER", "OTHER", "OTHER", "CARGO", "PASSENGER"],
                           "tonnage_gt": [6000.0, 4999.0, np.nan, 300.0, 9000.0],
                           "ship_group": ["Other", "Other", "Other", "Cargo", "Passenger"]})
        out, moved = cargo_gap.reclassify(df)
        self.assertEqual(out["ship_group"].tolist(), ["Cargo", "Other", "Other", "Cargo", "Passenger"])
        self.assertEqual(moved.tolist(), [True, False, False, False, False])
        self.assertEqual(df["ship_group"].iloc[0], "Other")      # masukan tidak diubah


class TestNoiseCeiling(unittest.TestCase):
    MONTHS = pd.period_range("2022-01", "2024-12", freq="M").strftime("%Y-%m").to_numpy()

    def test_full_capture_reaches_one(self):
        M = np.random.default_rng(4).integers(500, 2000, len(self.MONTHS))
        sims = nc.simulate([M], [1.0], M, self.MONTHS, draws=5)
        np.testing.assert_allclose(sims, 1.0)

    def test_small_counts_lower_the_ceiling_and_seed_is_fixed(self):
        M = 1000 + 30 * np.sin(np.arange(len(self.MONTHS)))
        a = nc.simulate([M], [0.15], M, self.MONTHS, draws=200)
        b = nc.simulate([M], [0.15], M, self.MONTHS, draws=200)
        np.testing.assert_array_equal(a, b)
        self.assertLess(np.median(a), 0.9)

    def test_expected_noise_sd_single_group(self):
        M = np.full(10, 1000.0)
        sd = nc.expected_noise_sd([M], [0.2])
        self.assertAlmostEqual(sd, np.sqrt(2 * 0.8 / (0.2 * 1000)))


class TestHoldout(unittest.TestCase):
    def test_window_series_perfect_proportional_capture(self):
        months = pd.period_range("2022-07", "2026-07", freq="M").strftime("%Y-%m")
        M = pd.Series(np.linspace(9000, 12000, len(months)) * (1 + 0.05 * np.sin(np.arange(len(months)))), index=months)
        met, dG, dM = hv.window_series(0.3 * M, M, config.HOLDOUT["test"])
        self.assertEqual(met["n_months"], 19)
        self.assertEqual(met["n_pairs"], 18)
        self.assertAlmostEqual(met["r_dlog_day"], 1.0)
        self.assertAlmostEqual(met["sd_logratio"], 0.0)
        self.assertAlmostEqual(met["median_ratio"], 0.3)

    def test_select_uses_train_and_ranks_on_test(self):
        res = pd.DataFrame({"train_r_dlog_day": [0.1, 0.5, 0.3], "test_r_dlog_day": [0.6, 0.4, 0.2]},
                           index=["C01", "C02", "C03"])
        best, rank = hv.select(res, pd.Series(True, index=res.index))
        self.assertEqual(best.name, "C02")
        self.assertEqual(rank, 2)

    def test_holdout_windows_follow_recovery(self):
        self.assertGreaterEqual(config.HOLDOUT["train"][0], config.RECOVERY_BREAK_MONTH)
        self.assertLess(config.HOLDOUT["train"][1], config.HOLDOUT["test"][0])
        self.assertLessEqual(config.HOLDOUT["test"][1], config.STUDY_LAST_MONTH)


class TestReentry(unittest.TestCase):
    def frame(self, values):
        base = {"source_pdf": "a.pdf", "image_file": ["x.png", "x.png", "y.png"], "table": "cargo_calls",
                "row_no": [1, 2, 1], "terminal_name": ["T1", "T2", "T1"]}
        return pd.DataFrame({**base, **{c: v for c, v in zip(cbr.VALUES, values)}})

    def test_counts_changed_and_one_sided_cells(self):
        first = self.frame([[10, 20, 30], [None, None, None], [1, 2, 3], [4, 5, 6], [None, 7, None]])
        second = self.frame([[10, 21, 30], [None, None, None], [1, 2, 3], [4, 5, 6], [None, None, 8]])
        diff, n_cells = cbr.compare(first, second)
        self.assertEqual(n_cells, 3 + 3 + 3 + 2)              # sel kosong di kedua berkas tidak dihitung
        self.assertEqual(sorted(diff["column"]), ["cum_current_year", "cum_current_year", "same_month_last_year"])

    def test_mismatched_rows_raise(self):
        first = self.frame([[1, 2, 3]] * 5)
        second = first.assign(row_no=[1, 2, 2])
        with self.assertRaises(ValueError):
            cbr.compare(first, second)


if __name__ == "__main__":
    unittest.main()
