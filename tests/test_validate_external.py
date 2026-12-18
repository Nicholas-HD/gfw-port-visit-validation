"""Tes metrik RQ1 di scripts/validate_external.py dengan deret sintetis (tanpa data GFW/MPA asli)."""

import tempfile
import unittest
from pathlib import Path
from unittest import mock

import numpy as np
import pandas as pd

from _path import PAPER_DIR  # noqa: F401

import config
import validate_external as ve

MONTHS = pd.period_range("2021-01", "2026-07", freq="M").strftime("%Y-%m").tolist()


class TestBootstrap(unittest.TestCase):
    def test_too_short_series_gives_nan(self):
        lo, hi = ve.block_bootstrap_ci(np.arange(10.0), np.arange(10.0) ** 2, ve.pearson)
        self.assertTrue(np.isnan(lo) and np.isnan(hi))

    def test_deterministic_and_brackets_estimate(self):
        rng = np.random.default_rng(1)
        x = rng.normal(size=60)
        y = x + rng.normal(scale=0.5, size=60)
        ci1, ci2 = ve.block_bootstrap_ci(x, y, ve.pearson), ve.block_bootstrap_ci(x, y, ve.pearson)
        self.assertEqual(ci1, ci2)                       # seed tetap -> hasil sama
        self.assertLess(ci1[0], ve.pearson(x, y))
        self.assertGreater(ci1[1], ve.pearson(x, y))

    def test_paired_difference(self):
        rng = np.random.default_rng(2)
        y = rng.normal(size=66)
        x_good = y + rng.normal(scale=0.5, size=66)
        x_bad = y + rng.normal(scale=2.0, size=66)
        d, lo, hi = ve.paired_diff_ci(x_good, x_bad, y)
        self.assertAlmostEqual(d, ve.pearson(x_good, y) - ve.pearson(x_bad, y))
        self.assertLess(lo, hi)
        self.assertGreater(lo, 0)                        # selisih yang besar harus terdeteksi


class TestCorrelationHelpers(unittest.TestCase):
    def test_partial_r_removes_common_driver(self):
        rng = np.random.default_rng(3)
        z = rng.normal(size=300)
        x, y = z + rng.normal(scale=0.3, size=300), z + rng.normal(scale=0.3, size=300)
        self.assertGreater(ve.pearson(x, y), 0.8)
        self.assertLess(abs(ve.partial_r(x, y, z)), 0.2)

    def test_consecutive_dlog_skips_gaps(self):
        df = pd.DataFrame({"month": ["2024-09", "2024-11", "2024-12", "2025-01", "2025-02"],
                           "G": [10, 12, 11, 13, 12], "B": [20, 25, 21, 27, 23]})
        r, n, lo, hi = ve.consecutive_dlog(df, "G", "B")
        self.assertEqual(n, 3)                           # 2024-09 -> 2024-11 bukan pasangan berurutan
        self.assertTrue(-1 <= r <= 1)
        r2, n2, _, _ = ve.consecutive_dlog(df.iloc[:3], "G", "B")
        self.assertEqual(n2, 1)
        self.assertTrue(np.isnan(r2))


class TestAgreementMetrics(unittest.TestCase):
    def test_per_day_removes_shared_calendar_effect(self):
        rng = np.random.default_rng(4)
        days = pd.PeriodIndex(MONTHS, freq="M").days_in_month.to_numpy(float)
        g_rate = 100 * np.exp(rng.normal(scale=0.02, size=len(MONTHS)))      # laju per hari independen
        m_rate = 300 * np.exp(rng.normal(scale=0.02, size=len(MONTHS)))
        df = pd.DataFrame({"month": MONTHS, "G": g_rate * days, "M": m_rate * days})
        holidays = pd.Series(1, index=MONTHS[::3])
        with mock.patch.object(ve, "HOLIDAYS", holidays):
            res = ve.agreement_metrics(df)
        self.assertGreater(res["pearson_dlog"], 0.6)                      # dibesarkan oleh panjang bulan
        self.assertLess(abs(res["pearson_dlog_day"]), 0.3)
        self.assertAlmostEqual(res["median_ratio"], np.median(df["G"] / df["M"]))
        self.assertEqual(res["n_pairs"], len(MONTHS) - 1)
        self.assertEqual(res["n_yoy"], len(MONTHS) - 12)
        self.assertAlmostEqual(res["ba_loa_high"] - res["ba_bias"], 1.96 * res["ba_sd"])

    def test_piecewise_trend_recovers_slopes(self):
        rng = np.random.default_rng(5)
        dates = pd.to_datetime(MONTHS)
        t = (dates - dates[0]).days.to_numpy() / 365.25
        t0 = (pd.Timestamp(config.RECOVERY_BREAK_MONTH + "-01") - dates[0]).days / 365.25
        P = (np.array(MONTHS) >= config.RECOVERY_BREAK_MONTH).astype(float)
        d = -1.0 + 0.05 * t + 0.2 * P + 0.05 * (t - t0) * P + rng.normal(scale=0.005, size=len(t))
        df = pd.DataFrame({"month": MONTHS, "G": 1000 * np.exp(d), "M": 1000.0})
        res = ve.piecewise_trend(df)
        self.assertAlmostEqual(res["slope_pre"], 0.05, delta=0.01)
        self.assertAlmostEqual(res["slope_post"], 0.10, delta=0.01)
        self.assertAlmostEqual(res["level_shift"], 0.2, delta=0.02)
        self.assertLess(res["resid_sd"], 0.01)


class TestShiftShare(unittest.TestCase):
    def test_pure_composition_change(self):
        """Rasio per jenis tetap; hanya porsi berubah -> seluruh kenaikan adalah komposisi."""
        rho = {"Cargo": 0.2, "Passenger": 0.8, "Other": 0.4}
        rows_m, rows_g = [], []
        for m in MONTHS:
            mix = {"Cargo": 600, "Passenger": 100, "Other": 300} if m < "2023-01" else \
                  {"Cargo": 500, "Passenger": 300, "Other": 200}
            for k, n in mix.items():
                rows_m.append({"month": m, "group": k, "M": n})
                rows_g.append({"month": m, "ship_group": k, "n_events": rho[k] * n})
            rows_g.append({"month": m, "ship_group": "Unknown", "n_events": 0.0})
            rows_g.append({"month": m, "ship_group": "All", "n_events": sum(rho[k] * n for k, n in mix.items())})
        gfw = pd.DataFrame(rows_g).assign(cleaning="baseline", subset="sgp", cross_country_rule="start", gt_version="all")
        by_group = pd.DataFrame(rows_m)
        with tempfile.TemporaryDirectory() as tmp, \
                mock.patch.object(ve, "mpa_series", return_value=(None, by_group, None)), \
                mock.patch.object(config, "TABLE_DIR", Path(tmp)):
            dec = ve.shift_share(gfw)
        full = dec[(dec["comparison"] == "full") & (dec["component"] == "All")].iloc[0]
        self.assertAlmostEqual(full["rho_a"], 0.32)
        self.assertAlmostEqual(full["rho_b"], 0.42)
        self.assertAlmostEqual(full["within"], 0.0)
        self.assertAlmostEqual(full["composition"], 0.10)
        self.assertAlmostEqual(full["unidentified"], 0.0)


if __name__ == "__main__":
    unittest.main()
