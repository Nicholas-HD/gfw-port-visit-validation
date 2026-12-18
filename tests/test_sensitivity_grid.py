"""Tes sensitivity_grid.py (run_config, factor_effects) pada data sintetis."""

import unittest

import numpy as np
import pandas as pd

from _path import PAPER_DIR  # noqa: F401

import config
import sensitivity_grid as sg


def synthetic_vessels():
    """Event kapal sintetis: 6 bulan, Singapura dan Indonesia, berbagai confidence dan durasi."""
    rng = np.random.default_rng(6)
    rows = []
    for i, month in enumerate(pd.period_range("2024-01", "2024-06", freq="M")):
        start = month.start_time.tz_localize("UTC")
        for j in range(40 + 5 * i):
            dur = float(rng.choice([5, 50, 400, 900]))
            rows.append({"vessel_ssvid": f"V{j}", "month": str(month), "confidence": int(rng.choice([2, 3, 4])),
                         "duration_h": dur, "start_dock": bool(j % 3 == 0), "end_dock": False,
                         "start_country": "sgp" if j % 2 == 0 else "idn",
                         "start_utc": start + pd.to_timedelta(float(2000 * j), unit="h"),
                         "end_utc": start + pd.to_timedelta(float(2000 * j) + dur, unit="h")})
    return pd.DataFrame(rows)


class TestGrid(unittest.TestCase):
    def test_run_config_measures(self):
        v = synthetic_vessels()
        mpa = pd.DataFrame({"month": [str(p) for p in pd.period_range("2024-01", "2024-06", freq="M")],
                            "M": [100, 90, 110, 105, 120, 115]})
        cfg = {"config_id": "X", "min_confidence": 3, "max_duration_h": 720, "dock_scope": "all", "overlap": "drop",
               "is_baseline": True}
        res = sg.run_config(v, cfg, mpa)
        kept = v[(v["confidence"] >= 3) & (v["duration_h"] <= 720)]
        self.assertEqual(res["n_events"], len(kept))
        self.assertAlmostEqual(res["pct_retained"], 100 * len(kept) / len(v))
        g = kept[kept["start_country"] == "sgp"].groupby("month").size().to_numpy(float)
        self.assertAlmostEqual(res["median_ratio"], float(np.median(g / mpa["M"].to_numpy(float))))
        self.assertAlmostEqual(res["sd_logratio"], float(np.std(np.log(g / mpa["M"].to_numpy(float)), ddof=1)))
        for key in ("r_dlog", "r_dlog_day", "mape_cal_pct"):
            self.assertTrue(np.isfinite(res[key]))

    def test_factor_effects_span(self):
        res = pd.DataFrame(config.grid())
        for m in sg.MEASURES:
            res[m] = 0.0
        res["mape_pct"] = 10.0 * res["min_confidence"]
        eff, span = sg.factor_effects(res)
        self.assertAlmostEqual(span.loc["min_confidence", "mape_pct"], 20.0)
        self.assertAlmostEqual(span.loc["dock_scope", "mape_pct"], 0.0)
        self.assertEqual(set(eff.loc[eff["factor"] == "max_duration_h", "level"]), {"168", "336", "720", "no cap"})


if __name__ == "__main__":
    unittest.main()
