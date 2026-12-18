"""
RQ2 - sensitivitas volume event, kesesuaian dengan MPA, dan distribusi durasi terhadap 48 konfigurasi
aturan pembersihan (ukuran kualitas data, bukan KPI).

Masukan
  Event GFW kapal (common.read_gfw_events + attach_identity, GEAR dikeluarkan), MPA total
Keluaran
  outputs/tables/rq2_grid_results.csv
      config_id, min_confidence, max_duration_h, dock_scope, overlap, is_baseline,
      n_events, pct_retained, delta_events_pct, mape_pct, r_dlog, r_dlog_day, median_ratio,
      sd_logratio, mape_cal_pct, dur_median_h, dur_p90_h, pct_over_720h, delta_median_pct, delta_p90_pct
  outputs/tables/rq2_factor_effects.csv   rata-rata tiap ukuran per level faktor (efek utama, Table V)
Kunci numbers.json : rq2.*

Metode
  - Konfigurasi dari config.grid(); aturan diterapkan berurutan oleh common.apply_rules.
  - Volume dan durasi dihitung untuk seluruh poligon; kesesuaian dengan MPA untuk subset Singapura
    (port id awal sgp-) pada 67 bulan yang sama dengan RQ1.
  - Karena GFW hanya mencatat ±1/3 kedatangan MPA, MAPE mentah turun otomatis bila aturan
    menambah event. Kesesuaian level karena itu juga diukur bebas skala: simpangan baku log-rasio
    (lebar batas kesepakatan Bland-Altman) dan MAPE setelah kalibrasi dengan median rasio.
  - Korelasi perubahan memakai jumlah per hari (r_dlog_day); r_dlog mentah tetap disimpan.
  - Perubahan dinyatakan relatif terhadap baseline (confidence >= 3, <= 720 jam, semua event,
    tumpang-tindih MMSI dibuang).

Pemakaian (dari folder induk scripts/):  python scripts/sensitivity_grid.py
"""

import numpy as np
import pandas as pd

import config
from common import apply_rules, attach_identity, duration_stats, read_gfw_events, read_mpa, record_numbers

FACTORS = ["min_confidence", "max_duration_h", "dock_scope", "overlap"]
FACTOR_LABELS = {"min_confidence": "confidence threshold", "max_duration_h": "duration cap",
                 "dock_scope": "dock scope", "overlap": "overlap rule"}


def run_config(vessels, cfg, mpa_total):
    kept, _ = apply_rules(vessels, cfg["min_confidence"], cfg["max_duration_h"], cfg["dock_scope"], cfg["overlap"])
    g = kept[kept["start_country"] == "sgp"].groupby("month").size().rename("G")
    df = mpa_total.set_index("month").join(g, how="inner")
    G, M = df["G"].to_numpy(float), df["M"].to_numpy(float)
    ld = np.log(pd.PeriodIndex(df.index, freq="M").days_in_month.to_numpy(float))
    r_dlog = float(np.corrcoef(np.diff(np.log(G)), np.diff(np.log(M)))[0, 1])
    r_dlog_day = float(np.corrcoef(np.diff(np.log(G) - ld), np.diff(np.log(M) - ld))[0, 1])
    med = float(np.median(G / M))
    return {**cfg, **duration_stats(kept), "pct_retained": 100 * len(kept) / len(vessels),
            "mape_pct": float(100 * np.mean(np.abs(G - M) / M)), "r_dlog": r_dlog, "r_dlog_day": r_dlog_day,
            "median_ratio": med, "sd_logratio": float(np.std(np.log(G / M), ddof=1)),
            "mape_cal_pct": float(100 * np.mean(np.abs(G / med - M) / M))}


def add_deltas(res):
    b = res[res["is_baseline"]].iloc[0]
    res["delta_events_pct"] = 100 * (res["n_events"] / b["n_events"] - 1)
    res["delta_median_pct"] = 100 * (res["dur_median_h"] / b["dur_median_h"] - 1)
    res["delta_p90_pct"] = 100 * (res["dur_p90_h"] / b["dur_p90_h"] - 1)
    res["delta_mape_pp"] = res["mape_pct"] - b["mape_pct"]
    return res


MEASURES = ["pct_retained", "mape_pct", "sd_logratio", "mape_cal_pct", "r_dlog", "r_dlog_day", "dur_median_h",
            "dur_p90_h", "pct_over_720h"]


def factor_effects(res):
    """Efek utama: rata-rata tiap ukuran per level faktor (urutan level seperti di config)."""
    rows = []
    for f in FACTORS:
        levels = res[f].map(lambda v: "no cap" if pd.isna(v) else str(int(v)) if isinstance(v, float) else str(v))
        lv = res.assign(level=levels).groupby("level", sort=False)[MEASURES].mean()
        for level, r in lv.iterrows():
            rows.append({"factor": f, "level": level, **r.to_dict()})
    eff = pd.DataFrame(rows)
    span = eff.groupby("factor")[MEASURES].agg(lambda x: x.max() - x.min())
    return eff, span


def rng(series, fmt):
    return f"{fmt.format(series.min())} to {fmt.format(series.max())}"


def describe(cfg):
    dur = "no duration cap" if pd.isna(cfg["max_duration_h"]) else f"duration ≤ {int(cfg['max_duration_h'])} h"
    dock = "all visits" if cfg["dock_scope"] == "all" else "docked visits only"
    conf = "confidence = 4" if cfg["min_confidence"] == 4 else f"confidence ≥ {cfg['min_confidence']}"
    return f"{conf}, {dur}, {dock} and overlaps {'removed' if cfg['overlap'] == 'drop' else 'kept'}"


def main():
    events = attach_identity(read_gfw_events())
    vessels = events[events["ship_group"] != "Excluded"].reset_index(drop=True)
    mpa_total = read_mpa("total")[["month", "number_of_vessels"]].rename(columns={"number_of_vessels": "M"})
    rows = []
    for cfg in config.grid():
        rows.append(run_config(vessels, cfg, mpa_total))
        print(f"  {cfg['config_id']} selesai", end="\r")
    res = add_deltas(pd.DataFrame(rows))
    res.to_csv(config.TABLE_DIR / "rq2_grid_results.csv", index=False)
    eff, span = factor_effects(res)
    eff.to_csv(config.TABLE_DIR / "rq2_factor_effects.csv", index=False)
    pd.set_option("display.width", 250)
    print(res.drop(columns=["config_id"]).round(2).to_string(index=False))
    print(span.round(2).to_string())

    base = res[res["is_baseline"]].iloc[0]
    best = res.loc[res["mape_pct"].idxmin()]
    best_r = res.loc[res["r_dlog_day"].idxmax()]
    best_sd = res.loc[res["sd_logratio"].idxmin()]
    others = res[~res["is_baseline"]]
    keep_all = others[others["dock_scope"] == "all"]   # lingkup dermaga tetap 'semua event'
    all_scope = res[res["dock_scope"] == "all"]
    dominant = {m: FACTOR_LABELS[span[m].idxmax()] for m in ["pct_retained", "mape_pct", "dur_median_h", "dur_p90_h"]}
    # efek aturan tumpang-tindih: selisih pasangan konfigurasi yang hanya berbeda pada faktor ini
    key = ["min_confidence", "max_duration_h", "dock_scope"]
    pair = res.assign(max_duration_h=res["max_duration_h"].fillna(-1)).pivot_table(
        index=key, columns="overlap", values=["pct_retained", "mape_pct", "r_dlog_day", "dur_p90_h"])
    ov = {m: (pair[(m, "keep")] - pair[(m, "drop")]).abs() for m in ["pct_retained", "mape_pct", "r_dlog_day", "dur_p90_h"]}
    capped = pair.index.get_level_values("max_duration_h") > 0
    conf4 = res.query("min_confidence == 4 and max_duration_h == 720 and dock_scope == 'all' and overlap == 'drop'").iloc[0]
    corr = lambda a, b: float(all_scope[a].corr(all_scope[b]))
    record_numbers("sensitivity_grid.py", {
        "rq2.range_r_dlog_day": (rng(res["r_dlog_day"], "{:.2f}"), "{}"),
        "rq2.range_r_dlog_day_all": (rng(all_scope["r_dlog_day"], "{:.2f}"), "{}"),
        "rq2.range_sd_all": (rng(all_scope["sd_logratio"], "{:.2f}"), "{}"),
        "rq2.range_sd_docked": (rng(res.loc[res["dock_scope"] == "any_dock", "sd_logratio"], "{:.2f}"), "{}"),
        "rq2.range_mape_cal_all": (rng(all_scope["mape_cal_pct"], "{:.1f}%"), "{}"),
        "rq2.range_mape_cal_docked": (rng(res.loc[res["dock_scope"] == "any_dock", "mape_cal_pct"], "{:.1f}%"), "{}"),
        "rq2.corr_mape_r_all": (corr("mape_pct", "r_dlog_day"), "{:.2f}"),
        "rq2.corr_sd_r_all": (corr("sd_logratio", "r_dlog_day"), "{:.2f}"),
        "rq2.corr_mapecal_r_all": (corr("mape_cal_pct", "r_dlog_day"), "{:.2f}"),
        "rq2.corr_mape_retained": (float(res["mape_pct"].corr(res["pct_retained"])), "{:.2f}"),
        "rq2.n_configs_all": (len(all_scope), "{:,}"),
        "rq2.baseline_r_dlog_day": (base["r_dlog_day"], "{:.2f}"),
        "rq2.baseline_sd": (base["sd_logratio"], "{:.2f}"),
        "rq2.baseline_mape_cal": (base["mape_cal_pct"], "{:.1f}%"),
        "rq2.conf4_720_r_dlog_day": (conf4["r_dlog_day"], "{:.2f}"),
        "rq2.conf4_720_sd": (conf4["sd_logratio"], "{:.2f}"),
        "rq2.conf4_720_mape_cal": (conf4["mape_cal_pct"], "{:.1f}%"),
        "rq2.best_r_dlog_day_config": (describe(best_r), "{}"),
        "rq2.best_r_dlog_day_value": (best_r["r_dlog_day"], "{:.2f}"),
        "rq2.best_r_dlog_day_sd": (best_r["sd_logratio"], "{:.2f}"),
        "rq2.best_r_dlog_day_p90_h": (best_r["dur_p90_h"], "{:.0f} h"),
        "rq2.best_sd_config": (describe(best_sd), "{}"),
        "rq2.best_sd_value": (best_sd["sd_logratio"], "{:.2f}"),
        "rq2.best_sd_r_dlog_day": (best_sd["r_dlog_day"], "{:.2f}"),
        "rq2.best_mape_r_dlog_day": (best["r_dlog_day"], "{:.2f}"),
        "rq2.best_mape_sd": (best["sd_logratio"], "{:.2f}"),
        "rq2.overlap_max_events_pp": (float(ov["pct_retained"].max()), "{:.1f}"),
        "rq2.overlap_max_events_pp_capped": (float(ov["pct_retained"][capped].max()), "{:.2f}"),
        "rq2.overlap_max_mape_pp": (float(ov["mape_pct"].max()), "{:.1f}"),
        "rq2.overlap_max_r": (float(ov["r_dlog_day"].max()), "{:.3f}"),
        "rq2.overlap_max_p90_h": (float(ov["dur_p90_h"].max()), "{:.0f} h"),
        "rq2.overlap_max_p90_h_capped": (float(ov["dur_p90_h"][capped].max()), "{:.1f} h"),
    })
    record_numbers("sensitivity_grid.py", {
        "rq2.n_configs": (len(res), "{:,}"),
        "rq2.baseline_events": (int(base["n_events"]), "{:,}"),
        "rq2.range_retained_pct": (rng(res["pct_retained"], "{:.1f}%"), "{}"),
        "rq2.range_events_pct": (rng(others["delta_events_pct"], "{:+.1f}%"), "{}"),
        "rq2.range_mape": (rng(res["mape_pct"], "{:.1f}%"), "{}"),
        "rq2.range_r_dlog": (rng(res["r_dlog"], "{:.2f}"), "{}"),
        "rq2.range_dur_median_h": (rng(res["dur_median_h"], "{:.1f} h"), "{}"),
        "rq2.range_dur_p90_h": (rng(res["dur_p90_h"], "{:.0f} h"), "{}"),
        "rq2.range_median_pct": (rng(others["delta_median_pct"], "{:+.1f}%"), "{}"),
        "rq2.range_p90_pct": (rng(others["delta_p90_pct"], "{:+.1f}%"), "{}"),
        "rq2.max_pct_over720": (res["pct_over_720h"].max(), "{:.1f}%"),
        "rq2.mad_events_pct": (float(others["delta_events_pct"].abs().median()), "{:.1f}%"),
        "rq2.mad_median_pct": (float(others["delta_median_pct"].abs().median()), "{:.1f}%"),
        "rq2.mad_p90_pct": (float(others["delta_p90_pct"].abs().median()), "{:.1f}%"),
        "rq2.n_configs_all_scope": (len(keep_all), "{:,}"),
        "rq2.mad_events_pct_all": (float(keep_all["delta_events_pct"].abs().median()), "{:.1f}%"),
        "rq2.mad_median_pct_all": (float(keep_all["delta_median_pct"].abs().median()), "{:.1f}%"),
        "rq2.mad_p90_pct_all": (float(keep_all["delta_p90_pct"].abs().median()), "{:.1f}%"),
        "rq2.range_events_pct_all": (rng(keep_all["delta_events_pct"], "{:+.1f}%"), "{}"),
        "rq2.range_median_pct_all": (rng(keep_all["delta_median_pct"], "{:+.1f}%"), "{}"),
        "rq2.range_p90_pct_all": (rng(keep_all["delta_p90_pct"], "{:+.1f}%"), "{}"),
        "rq2.range_mape_all": (rng(res.loc[res["dock_scope"] == "all", "mape_pct"], "{:.1f}%"), "{}"),
        "rq2.range_mape_docked": (rng(res.loc[res["dock_scope"] == "any_dock", "mape_pct"], "{:.1f}%"), "{}"),
        "rq2.range_r_dlog_all": (rng(res.loc[res["dock_scope"] == "all", "r_dlog"], "{:.2f}"), "{}"),
        "rq2.conf4_720_r_dlog": (float(res.query("min_confidence == 4 and max_duration_h == 720 and dock_scope == 'all' "
                                                 "and overlap == 'drop'")["r_dlog"].iloc[0]), "{:.2f}"),
        "rq2.conf4_720_mape": (float(res.query("min_confidence == 4 and max_duration_h == 720 and dock_scope == 'all' "
                                               "and overlap == 'drop'")["mape_pct"].iloc[0]), "{:.1f}%"),
        "rq2.conf4_720_retained": (float(res.query("min_confidence == 4 and max_duration_h == 720 and dock_scope == 'all' "
                                                   "and overlap == 'drop'")["pct_retained"].iloc[0]), "{:.1f}%"),
        "rq2.dominant_factor_events": (dominant["pct_retained"], "{}"),
        "rq2.dominant_factor_mape": (dominant["mape_pct"], "{}"),
        "rq2.dominant_factor_median": (dominant["dur_median_h"], "{}"),
        "rq2.dominant_factor_p90": (dominant["dur_p90_h"], "{}"),
        "rq2.baseline_mape": (base["mape_pct"], "{:.1f}%"),
        "rq2.baseline_r_dlog": (base["r_dlog"], "{:.2f}"),
        "rq2.baseline_dur_median_h": (base["dur_median_h"], "{:.1f} h"),
        "rq2.baseline_dur_p90_h": (base["dur_p90_h"], "{:.0f} h"),
        "rq2.best_mape_config": (describe(best), "{}"),
        "rq2.best_mape_value": (best["mape_pct"], "{:.1f}%"),
        "rq2.best_mape_r_dlog": (best["r_dlog"], "{:.2f}"),
        "rq2.best_r_dlog_config": (describe(best_r), "{}"),
        "rq2.best_r_dlog_value": (best_r["r_dlog"], "{:.2f}"),
    })


if __name__ == "__main__":
    main()
