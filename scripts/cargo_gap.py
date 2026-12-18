"""
Diagnostik gap kargo dan reklasifikasi kapal OTHER bertonase besar.

1. Diagnostik bulanan kunjungan GFW di Singapura (port id awal sgp-) per kelompok kapal: kunjungan sebelum
    pembersihan dan setelah baseline, kapal unik (vessel_id), kunjungan per kapal, porsi kunjungan
    confidence >= 3 yang dibuang batas 720 jam, porsi kunjungan lintas negara, durasi median, kedatangan MPA
    dan rasio GFW/MPA. Dua cara hitung yang lebih longgar memberi batas atas rasio kargo: kunjungan yang mulai
    atau berakhir di Singapura, dan semua kunjungan kargo di poligon (Singapura, Batam, Johor).
2. Reklasifikasi: shiptype OTHER dengan tonnageGt >= 5.000 dipindah ke Cargo (artefak vessel-class mismatch,
    Table VI); GT yang tidak diketahui tidak dipindah. Seri Cargo dan Other dihitung ulang, lalu metrik Table III
    (validate_external.agreement_metrics), tren piecewise dan dekomposisi Table IV (validate_external.shift_share)
    diulang dengan pengelompokan itu. Seri total tidak berubah.

Masukan
  Event GFW kapal (common.read_gfw_events + attach_identity, GEAR dikeluarkan), MPA by_type
Keluaran
  outputs/tables/cargo_gap_monthly.csv          month, group, n_raw, n_baseline, n_vessels, visits_per_vessel,
                                                pct_cap_removed, pct_cross_country, dur_median_h, M, ratio
  outputs/tables/cargo_gap_summary.csv          ringkasan per kelompok
  outputs/tables/reclass_validation_metrics.csv metrik Table III untuk Cargo dan Other setelah reklasifikasi
  outputs/tables/reclass_piecewise_trends.csv   tren log-rasio setelah reklasifikasi
  outputs/tables/reclass_decomposition.csv      dekomposisi Table IV setelah reklasifikasi
Kunci numbers.json : gap.*, recl.*

Pemakaian (dari folder induk scripts/):  python scripts/cargo_gap.py
"""

import numpy as np
import pandas as pd

import config
import validate_external as ve
from common import apply_rules, attach_identity, read_gfw_events, record_numbers

GROUPS = ve.GROUPS                      # Cargo, Passenger, Other
PERIODS = ve.PERIODS                    # full, post


def reclassify(df, shiptype=config.RECLASS_SHIPTYPE, min_gt=config.RECLASS_MIN_GT):
    """Salinan df dengan ship_group 'Cargo' untuk kapal `shiptype` bertonase >= min_gt; juga mask yang dipindah."""
    out = df.copy()
    move = (out["shiptype"] == shiptype) & (out["tonnage_gt"] >= min_gt)
    out.loc[move, "ship_group"] = "Cargo"
    return out, move


def mpa_by_group():
    _, by_group, _ = ve.mpa_series()
    return by_group.pivot(index="month", columns="group", values="M")


def monthly_diagnostics(vessels, base, M):
    """Satu baris per bulan dan kelompok untuk subset Singapura (negara awal)."""
    raw = vessels[vessels["start_country"] == "sgp"]
    conf = raw[raw["confidence"] >= config.BASELINE["min_confidence"]]
    sgp = base[base["start_country"] == "sgp"]
    cap = config.BASELINE["max_duration_h"]
    rows = []
    for grp in GROUPS:
        b = sgp[sgp["ship_group"] == grp]
        c = conf[conf["ship_group"] == grp]
        d = pd.DataFrame({
            "n_raw": raw[raw["ship_group"] == grp].groupby("month").size(),
            "n_baseline": b.groupby("month").size(),
            "n_vessels": b.groupby("month")["vessel_id"].nunique(),
            "n_conf": c.groupby("month").size(),
            "n_over_cap": c[c["duration_h"] > cap].groupby("month").size(),
            "n_cross": b[b["cross_country"]].groupby("month").size(),
            "dur_median_h": b.groupby("month")["duration_h"].median(),
        }).reindex(M.index).fillna({"n_over_cap": 0, "n_cross": 0})
        d["visits_per_vessel"] = d["n_baseline"] / d["n_vessels"]
        d["pct_cap_removed"] = 100 * d["n_over_cap"] / d["n_conf"]
        d["pct_cross_country"] = 100 * d["n_cross"] / d["n_baseline"]
        d["M"] = M[grp]
        d["ratio"] = d["n_baseline"] / d["M"]
        rows.append(d.reset_index().assign(group=grp))
    cols = ["month", "group", "n_raw", "n_baseline", "n_vessels", "visits_per_vessel", "n_conf", "n_over_cap",
            "pct_cap_removed", "n_cross", "pct_cross_country", "dur_median_h", "M", "ratio"]
    return pd.concat(rows, ignore_index=True)[cols]


def summarise(monthly, base):
    """Ringkasan per kelompok: rentang bulanan dan porsi gabungan seluruh jendela."""
    sgp = base[base["start_country"] == "sgp"]
    rows = []
    for grp, d in monthly.groupby("group", sort=False):
        b = sgp[sgp["ship_group"] == grp]
        rows.append({
            "group": grp, "n_months": len(d),
            "gfw_month_mean": d["n_baseline"].mean(), "mpa_month_mean": d["M"].mean(),
            "vessels_month_mean": d["n_vessels"].mean(), "vessels_month_min": d["n_vessels"].min(),
            "vessels_month_max": d["n_vessels"].max(), "vessels_window": b["vessel_id"].nunique(),
            "visits_per_vessel_mean": d["visits_per_vessel"].mean(),
            "visits_per_vessel_min": d["visits_per_vessel"].min(), "visits_per_vessel_max": d["visits_per_vessel"].max(),
            "pct_cap_removed": 100 * d["n_over_cap"].sum() / d["n_conf"].sum(),
            "pct_conf_removed": 100 * (1 - d["n_conf"].sum() / d["n_raw"].sum()),
            "pct_cross_country": 100 * d["n_cross"].sum() / d["n_baseline"].sum(),
            "dur_median_h": float(b["duration_h"].median()),
            "median_ratio": float(d["ratio"].median()),
        })
    return pd.DataFrame(rows)


def ratio_bounds(base, base_recl, M):
    """Median rasio bulanan kargo untuk cara hitung yang makin longgar (baseline, mulai atau berakhir di
    Singapura, seluruh poligon), dengan dan tanpa reklasifikasi."""
    def med(df, mask):
        g = df[mask & (df["ship_group"] == "Cargo")].groupby("month").size().reindex(M.index)
        return float((g / M["Cargo"]).median())
    out = {}
    for tag, df in [("", base), ("_recl", base_recl)]:
        sgp_start, sgp_any = df["start_country"] == "sgp", (df["start_country"] == "sgp") | (df["end_country"] == "sgp")
        out[f"ratio_start{tag}"] = med(df, sgp_start)
        out[f"ratio_any{tag}"] = med(df, sgp_any)
        out[f"ratio_polygon{tag}"] = med(df, pd.Series(True, index=df.index))
    return out


def gfw_monthly_table(base):
    """Format gfw_monthly.csv (baseline, sgp, negara awal, semua GT) untuk validate_external.shift_share."""
    sgp = base[base["start_country"] == "sgp"]
    months = pd.Index(sorted(base["month"].unique()), name="month")
    groups = {"All": sgp, **{g: sgp[sgp["ship_group"] == g] for g in GROUPS + ["Unknown"]}}
    rows = [d.groupby("month").agg(n_events=("id", "size"), n_vessels=("vessel_id", "nunique"))
            .reindex(months, fill_value=0).reset_index()
            .assign(cleaning="baseline", subset="sgp", cross_country_rule="start", gt_version="all", ship_group=g)
            for g, d in groups.items()]
    return pd.concat(rows, ignore_index=True)


def reclass_metrics(gfw_alt):
    _, by_group, _ = ve.mpa_series()
    rows, trends = [], []
    for grp in ["Cargo", "Other"]:
        g = ve.gfw_series(gfw_alt, group=grp)
        df = g.merge(by_group[by_group["group"] == grp][["month", "M"]], on="month")
        for period, first in PERIODS.items():
            rows.append({"series": grp, "period": period, **ve.agreement_metrics(df[df["month"] >= first])})
        trends.append({"series": grp, **ve.piecewise_trend(df)})
    return pd.DataFrame(rows), pd.DataFrame(trends)


def main():
    events = attach_identity(read_gfw_events())
    vessels = events[events["ship_group"] != "Excluded"].reset_index(drop=True)
    base, _ = apply_rules(vessels, **config.BASELINE)
    M = mpa_by_group()

    # 1. diagnostik bulanan
    monthly = monthly_diagnostics(vessels, base, M)
    monthly.to_csv(config.TABLE_DIR / "cargo_gap_monthly.csv", index=False)
    summ = summarise(monthly, base)
    summ.to_csv(config.TABLE_DIR / "cargo_gap_summary.csv", index=False)
    pd.set_option("display.width", 250)
    print(summ.round(2).to_string(index=False))

    # 2. reklasifikasi OTHER >= 5.000 GT
    base_recl, moved = reclassify(base)
    moved_sgp = moved & (base["start_country"] == "sgp")
    other_sgp = (base["ship_group"] == "Other") & (base["start_country"] == "sgp")
    bounds = ratio_bounds(base, base_recl, M)
    print({k: round(v, 3) for k, v in bounds.items()})
    gfw_alt = gfw_monthly_table(base_recl)
    tbl, pw = reclass_metrics(gfw_alt)
    tbl.to_csv(config.TABLE_DIR / "reclass_validation_metrics.csv", index=False)
    pw.to_csv(config.TABLE_DIR / "reclass_piecewise_trends.csv", index=False)
    dec = ve.shift_share(gfw_alt, out_name="reclass_decomposition.csv")
    print(tbl[["series", "period", "median_ratio", "pearson_level", "pearson_dlog_day", "pearson_yoy", "ba_sd"]]
          .round(3).to_string(index=False))
    print(dec.round(3).to_string(index=False))

    values = {}
    for _, r in summ.iterrows():
        k = r["group"].lower()
        values.update({
            f"gap.gfw_month_mean_{k}": (r["gfw_month_mean"], "{:,.0f}"),
            f"gap.mpa_month_mean_{k}": (r["mpa_month_mean"], "{:,.0f}"),
            f"gap.vessels_month_mean_{k}": (r["vessels_month_mean"], "{:,.0f}"),
            f"gap.vessels_month_range_{k}": (f"{r['vessels_month_min']:,.0f} to {r['vessels_month_max']:,.0f}", "{}"),
            f"gap.vessels_window_{k}": (int(r["vessels_window"]), "{:,}"),
            f"gap.visits_per_vessel_{k}": (r["visits_per_vessel_mean"], "{:.2f}"),
            f"gap.visits_per_vessel_range_{k}": (f"{r['visits_per_vessel_min']:.2f} to {r['visits_per_vessel_max']:.2f}", "{}"),
            f"gap.pct_cap_removed_{k}": (r["pct_cap_removed"], "{:.2f}%"),
            f"gap.pct_conf_removed_{k}": (r["pct_conf_removed"], "{:.2f}%"),
            f"gap.pct_cross_country_{k}": (r["pct_cross_country"], "{:.1f}%"),
            f"gap.dur_median_h_{k}": (r["dur_median_h"], "{:.1f} h"),
        })
    values.update({f"gap.cargo_{k}": (v, "{:.2f}") for k, v in bounds.items()})
    values.update({
        "recl.min_gt": (config.RECLASS_MIN_GT, "{:,}"),
        "recl.n_moved_sgp": (int(moved_sgp.sum()), "{:,}"),
        "recl.moved_per_month": (moved_sgp.sum() / base["month"].nunique(), "{:,.0f}"),
        "recl.pct_of_other_sgp": (100 * moved_sgp.sum() / other_sgp.sum(), "{:.1f}%"),
    })
    sfx = {"full": "", "post": "_post"}
    for _, r in tbl.iterrows():
        k = r["series"].lower() + sfx[r["period"]]
        values.update({
            f"recl.median_ratio_{k}": (r["median_ratio"], "{:.2f}"),
            f"recl.median_ratio_{k}_ci": (ve.fmt_ci(r["median_ratio_ci_low"], r["median_ratio_ci_high"]), "{}"),
            f"recl.pearson_level_{k}": (r["pearson_level"], "{:.2f}"),
            f"recl.pearson_dlog_day_{k}": (r["pearson_dlog_day"], "{:.2f}"),
            f"recl.pearson_dlog_day_{k}_ci": (ve.fmt_ci(r["pearson_dlog_day_ci_low"], r["pearson_dlog_day_ci_high"]), "{}"),
            f"recl.pearson_yoy_{k}": (r["pearson_yoy"], "{:.2f}"),
            f"recl.mape_{k}": (r["mape_pct"], "{:.1f}%"),
            f"recl.sd_logratio_{k}": (r["ba_sd"], "{:.2f}"),
        })
    for _, r in pw.iterrows():
        k = r["series"].lower()
        values.update({
            f"recl.pw_post_{k}": (r["slope_post"], "{:.3f}"),
            f"recl.pw_post_{k}_ci": (ve.fmt_ci(r["slope_post_ci_low"], r["slope_post_ci_high"], "{:.3f}"), "{}"),
        })
    for comp in config.DECOMPOSITION:
        d = dec[dec["comparison"] == comp].set_index("component")
        R = d.loc["All"]
        dR = R["rho_b"] - R["rho_a"]
        values.update({
            f"recl.dec_{comp}_within_pct": (100 * R["within"] / dR, "{:.0f}%"),
            f"recl.dec_{comp}_comp_pct": (100 * R["composition"] / dR, "{:.0f}%"),
            f"recl.dec_{comp}_unid_pct": (100 * R["unidentified"] / dR, "{:.0f}%"),
        })
        for grp in GROUPS:
            g = grp.lower()
            values.update({
                f"recl.dec_{comp}_s_a_{g}": (100 * d.loc[grp, "s_a"], "{:.1f}%"),
                f"recl.dec_{comp}_s_b_{g}": (100 * d.loc[grp, "s_b"], "{:.1f}%"),
                f"recl.dec_{comp}_rho_a_{g}": (d.loc[grp, "rho_a"], "{:.2f}"),
                f"recl.dec_{comp}_rho_b_{g}": (d.loc[grp, "rho_b"], "{:.2f}"),
                f"recl.dec_{comp}_within_{g}": (d.loc[grp, "within"], "{:.3f}"),
                f"recl.dec_{comp}_comp_{g}": (d.loc[grp, "composition"], "{:.3f}"),
            })
    record_numbers("cargo_gap.py", values)


if __name__ == "__main__":
    main()
