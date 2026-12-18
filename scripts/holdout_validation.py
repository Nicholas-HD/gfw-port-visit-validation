"""
Validasi holdout aturan pembersihan.

Konfigurasi dipilih pada jendela latih Juli 2022-Desember 2024 dan diuji pada Januari 2025-Juli 2026
(config.HOLDOUT). Keduanya setelah pemulihan feri, sehingga lonjakan restart 2022 tidak ikut. Kriteria sama
dengan RQ2: korelasi perubahan per hari subset Singapura terhadap total MPA (r_dlog_day), dihitung dari pasangan
bulan di dalam jendela. Pemilihan dilakukan atas 48 konfigurasi dan atas 24 konfigurasi yang mempertahankan semua
kunjungan (lingkup dermaga 'all'), karena kunjungan bersandar saja ditolak di RQ2 dengan alasan kesesuaian level.

Dilaporkan: konfigurasi terpilih dan peringkatnya di jendela uji, r baseline dan confidence = 4 (720 jam) di kedua
jendela, selisih berpasangan dengan CI moving-block bootstrap (blok dan ulangan sama dengan RQ1), rata-rata r per
level confidence, konfigurasi terbaik di jendela uji, dan korelasi peringkat Spearman latih-uji. Pasangan konfigurasi
yang hanya berbeda pada aturan tumpang-tindih hampir identik, jadi peringkat juga dilaporkan di antara 24 konfigurasi
dengan tumpang-tindih dibuang, bersama selisih r terbesar akibat aturan itu.
Dengan 18 pasangan bulan di jendela uji, blok 6 berarti tiga blok per ulangan: CI-nya kasar dan tidak simetris.

Masukan   Event GFW kapal (common.read_gfw_events + attach_identity, GEAR dikeluarkan), MPA total
Keluaran  outputs/tables/holdout_grid.csv      metrik tiap konfigurasi di jendela latih dan uji
          outputs/tables/holdout_summary.csv   pemilihan, peringkat dan selisih berpasangan
Kunci numbers.json : hold.*

Pemakaian (dari folder induk scripts/):  python scripts/holdout_validation.py
"""

import numpy as np
import pandas as pd
from scipy import stats

import config
import validate_external as ve
from common import apply_rules, attach_identity, read_gfw_events, read_mpa, record_numbers
from sensitivity_grid import describe

WINDOWS = config.HOLDOUT


def window_series(G, M, window):
    """G, M: Series per bulan. Mengembalikan (metrik, Delta ln G/D, Delta ln M/D) untuk bulan di dalam jendela."""
    lo, hi = window
    sel = G.index[(G.index >= lo) & (G.index <= hi)]
    g, m = G.loc[sel].to_numpy(float), M.loc[sel].to_numpy(float)
    ld = np.log(ve.days_in_month(sel))
    dG, dM = np.diff(np.log(g) - ld), np.diff(np.log(m) - ld)
    med = float(np.median(g / m))
    return ({"n_months": len(sel), "n_pairs": len(dG), "r_dlog_day": ve.pearson(dG, dM),
             "sd_logratio": float(np.std(np.log(g / m), ddof=1)), "median_ratio": med,
             "mape_cal_pct": float(100 * np.mean(np.abs(g / med - m) / m))}, dG, dM)


def select(res, pool):
    """Konfigurasi dengan r_dlog_day latih tertinggi di pool; peringkat uji di pool (1 = terbaik)."""
    sub = res[pool]
    best = sub.loc[sub["train_r_dlog_day"].idxmax()]
    rank = int(sub["test_r_dlog_day"].rank(ascending=False, method="min")[best.name])
    return best, rank


def main():
    events = attach_identity(read_gfw_events())
    vessels = events[events["ship_group"] != "Excluded"].reset_index(drop=True)
    M = read_mpa("total").set_index("month")["number_of_vessels"]
    rows, diffs = [], {}
    for cfg in config.grid():
        kept, _ = apply_rules(vessels, cfg["min_confidence"], cfg["max_duration_h"], cfg["dock_scope"], cfg["overlap"])
        G = kept[kept["start_country"] == "sgp"].groupby("month").size().reindex(M.index)
        row = dict(cfg)
        for name, window in WINDOWS.items():
            met, dG, dM = window_series(G, M, window)
            row.update({f"{name}_{k}": v for k, v in met.items()})
            diffs[(cfg["config_id"], name)] = (dG, dM)
        rows.append(row)
        print(f"  {cfg['config_id']} selesai", end="\r")
    res = pd.DataFrame(rows).set_index("config_id")
    keep_all = res["dock_scope"] == "all"
    res["test_rank_all"] = res["test_r_dlog_day"].rank(ascending=False, method="min").astype(int)
    res["test_rank_keep_all"] = res.loc[keep_all, "test_r_dlog_day"].rank(ascending=False, method="min")
    res.to_csv(config.TABLE_DIR / "holdout_grid.csv")

    base_id = res.index[res["is_baseline"]][0]
    conf4_id = res.query("min_confidence == 4 and max_duration_h == 720 and dock_scope == 'all' "
                         "and overlap == 'drop'").index[0]
    summary, values = [], {}
    for pool_name, pool in [("all", pd.Series(True, index=res.index)), ("keep_all", keep_all)]:
        best, rank = select(res, pool)
        test_best = res[pool]["test_r_dlog_day"].idxmax()
        summary.append({"pool": pool_name, "n_configs": int(pool.sum()), "selected": best.name,
                        "selected_desc": describe(best), "train_r": best["train_r_dlog_day"],
                        "test_r": best["test_r_dlog_day"], "test_rank": rank, "test_best": test_best,
                        "test_best_desc": describe(res.loc[test_best]),
                        "test_best_r": res.loc[test_best, "test_r_dlog_day"],
                        "spearman_train_test": float(stats.spearmanr(res.loc[pool, "train_r_dlog_day"],
                                                                     res.loc[pool, "test_r_dlog_day"])[0])})
        values.update({
            f"hold.n_configs_{pool_name}": (int(pool.sum()), "{:,}"),
            f"hold.sel_{pool_name}": (describe(best), "{}"),
            f"hold.sel_train_r_{pool_name}": (best["train_r_dlog_day"], "{:.2f}"),
            f"hold.sel_test_r_{pool_name}": (best["test_r_dlog_day"], "{:.2f}"),
            f"hold.sel_test_rank_{pool_name}": (rank, "{:d}"),
            f"hold.test_best_{pool_name}": (describe(res.loc[test_best]), "{}"),
            f"hold.test_best_r_{pool_name}": (res.loc[test_best, "test_r_dlog_day"], "{:.2f}"),
            f"hold.spearman_{pool_name}": (summary[-1]["spearman_train_test"], "{:.2f}"),
        })
    for name in WINDOWS:
        d4, dM = diffs[(conf4_id, name)]
        db, _ = diffs[(base_id, name)]
        d, lo, hi = ve.paired_diff_ci(d4, db, dM)
        lo_m, hi_m = WINDOWS[name]
        summary.append({"pool": f"conf4_vs_baseline_{name}", "diff_r": d, "ci_low": lo, "ci_high": hi})
        means = res[keep_all].groupby("min_confidence")[f"{name}_r_dlog_day"].mean()
        values.update({
            f"hold.{name}_period": ("–".join(pd.Period(x).strftime("%B %Y") for x in (lo_m, hi_m)), "{}"),
            f"hold.{name}_n_months": (int(res.loc[base_id, f"{name}_n_months"]), "{:,}"),
            f"hold.{name}_n_pairs": (int(res.loc[base_id, f"{name}_n_pairs"]), "{:,}"),
            f"hold.{name}_r_baseline": (res.loc[base_id, f"{name}_r_dlog_day"], "{:.2f}"),
            f"hold.{name}_r_conf4": (res.loc[conf4_id, f"{name}_r_dlog_day"], "{:.2f}"),
            f"hold.{name}_diff_conf4": (d, "{:.2f}"),
            f"hold.{name}_diff_conf4_ci": (ve.fmt_ci(lo, hi), "{}"),
            f"hold.{name}_sd_baseline": (res.loc[base_id, f"{name}_sd_logratio"], "{:.2f}"),
            f"hold.{name}_sd_conf4": (res.loc[conf4_id, f"{name}_sd_logratio"], "{:.2f}"),
            **{f"hold.{name}_mean_r_conf{c}": (v, "{:.2f}") for c, v in means.items()},
        })
    # aturan tumpang-tindih hampir tidak mengubah r: peringkat di antara konfigurasi dengan tumpang-tindih dibuang
    drop = res[res["overlap"] == "drop"]
    sel_drop, rank_drop = select(res, res["overlap"] == "drop")
    paired = res.assign(max_duration_h=res["max_duration_h"].fillna(-1)).pivot_table(
        index=["min_confidence", "max_duration_h", "dock_scope"], columns="overlap", values="test_r_dlog_day")
    values.update({
        "hold.n_configs_drop": (len(drop), "{:,}"),
        "hold.sel_drop": (describe(sel_drop), "{}"),
        "hold.sel_test_rank_drop": (rank_drop, "{:d}"),
        "hold.overlap_max_abs_diff_test": (float((paired["keep"] - paired["drop"]).abs().max()), "{:.3f}"),
    })
    out = pd.DataFrame(summary)
    out.to_csv(config.TABLE_DIR / "holdout_summary.csv", index=False)
    pd.set_option("display.width", 250)
    print(out.round(3).to_string(index=False))
    cols = ["min_confidence", "max_duration_h", "dock_scope", "overlap", "train_r_dlog_day", "test_r_dlog_day",
            "test_rank_all"]
    print(res[keep_all & (res["overlap"] == "drop")][cols].round(3).to_string())
    record_numbers("holdout_validation.py", values)


if __name__ == "__main__":
    main()
