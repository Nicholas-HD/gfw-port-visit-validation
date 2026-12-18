"""
RQ1 - validasi eksternal: GFW vs MPA (Singapura), GFW vs BP Batam (terminal), triangulasi feri.

Masukan
  data/processed/gfw_monthly.csv, gfw_batam_comparison_monthly.csv, gfw_batam_terminal_monthly.csv
  data/processed/bpbatam_group_monthly.csv                     (extract_bpbatam_tables.py)
  data/external/mpa/*.csv                                      (download_mpa_vessel_arrivals.py)
  <RAW_ROOT>/tanggal_libur_nasional/dim_date_holiday.csv       (libur nasional Singapura, hanya dibaca)
Keluaran
  data/processed/rq1_aligned_series.csv   month, series, G, M, ratio, d = ln G - ln M
  outputs/tables/tbl3_validation_metrics.csv     metrik per seri, periode penuh dan setelah pemulihan feri
  outputs/tables/rq1_piecewise_trends.csv        tren log-rasio dengan patahan Juli 2022
  outputs/tables/rq1_decomposition.csv           dekomposisi shift-share rasio GFW/MPA
  outputs/tables/rq1_conf4_vs_baseline.csv       selisih r per hari confidence = 4 vs baseline, CI berpasangan
  outputs/tables/rq1b_batam_comparisons.csv, rq1b_facility_attribution.csv
  outputs/tables/rq1c_ferry_triangulation.csv, rq1c_ferry_periods.csv
Kunci numbers.json : rq1.*, rq1b.*, rq1c.*

Metode
  - Jendela config.STUDY_FIRST_MONTH..STUDY_LAST_MONTH; bulan sementara MPA dibuang.
  - Versi utama: subset sgp, event lintas negara dihitung di negara awal, semua GT, semua kelompok
    kapal kecuali GEAR. Uji: lintas negara dikeluarkan; mulai atau berakhir di Singapura; hanya GT > 75
    yang diketahui; confidence = 4.
  - Periode: penuh (67 bulan) dan setelah pemulihan feri (config.RECOVERY_BREAK_MONTH dst.).
  - Korelasi perubahan: Delta ln jumlah (mentah) dan Delta ln (jumlah / hari dalam bulan);
    varian libur: korelasi parsial setelah mengeluarkan Delta jumlah hari libur nasional Singapura.
  - CI 95% korelasi: moving-block bootstrap pada pasangan bulan (blok 6, 2.000 ulangan, seed tetap).
  - Tren log-rasio: model piecewise d = a + b1 t + c P + b2 (t - t0) P, P = 1 sejak bulan patahan;
    SE HAC Newey-West (lag 6).
  - Dekomposisi shift-share: R = sum_k s_k rho_k + u, dengan rata-rata dua periode sebagai
    bobot, sehingga dR = dalam-jenis + komposisi + d(u) tepat.

Pemakaian (dari folder induk scripts/):  python scripts/validate_external.py
"""

import numpy as np
import pandas as pd
import statsmodels.api as sm
from scipy import stats

import config
from common import read_mpa, record_numbers

GROUPS = ["Cargo", "Passenger", "Other"]
SERIES_KEYS = {"Total": "total", "Passenger": "passenger", "Cargo": "cargo", "Other": "other",
               "Total, cross-country excluded": "excl_cross", "Total, start or end in Singapore": "any",
               "Total, known GT > 75 only": "gtknown", "Total, confidence = 4": "conf4"}
PERIODS = {"full": config.STUDY_FIRST_MONTH, "post": config.RECOVERY_BREAK_MONTH}


# ----------------------------------------------------------------------
# METRIK
# ----------------------------------------------------------------------

def block_bootstrap_ci(x, y, stat, block=config.BOOTSTRAP_BLOCK_MONTHS, n=config.BOOTSTRAP_N, seed=config.SEED):
    """CI 95% (persentil) untuk stat(x, y) dengan moving-block bootstrap pada pasangan pengamatan."""
    x, y = np.asarray(x, float), np.asarray(y, float)
    L = len(x)
    if L < 2 * block:
        return np.nan, np.nan
    rng = np.random.default_rng(seed)
    n_blocks = int(np.ceil(L / block))
    vals = []
    for _ in range(n):
        starts = rng.integers(0, L - block + 1, n_blocks)
        idx = np.concatenate([np.arange(s, s + block) for s in starts])[:L]
        if np.std(x[idx]) > 0 and np.std(y[idx]) > 0:
            vals.append(stat(x[idx], y[idx]))
    return tuple(np.percentile(vals, [2.5, 97.5]))


def pearson(x, y):
    return float(np.corrcoef(x, y)[0, 1])


def paired_diff_ci(x1, x2, y, block=config.BOOTSTRAP_BLOCK_MONTHS, n=config.BOOTSTRAP_N, seed=config.SEED):
    """Selisih r(x1, y) - r(x2, y) dengan CI 95% moving-block bootstrap berpasangan: blok bulan yang sama
    diambil untuk kedua konfigurasi, sehingga korelasi antar-konfigurasi ikut diperhitungkan."""
    x1, x2, y = (np.asarray(a, float) for a in (x1, x2, y))
    L = len(y)
    rng = np.random.default_rng(seed)
    n_blocks = int(np.ceil(L / block))
    vals = []
    for _ in range(n):
        starts = rng.integers(0, L - block + 1, n_blocks)
        idx = np.concatenate([np.arange(s, s + block) for s in starts])[:L]
        vals.append(pearson(x1[idx], y[idx]) - pearson(x2[idx], y[idx]))
    return pearson(x1, y) - pearson(x2, y), *np.percentile(vals, [2.5, 97.5])


def dlog_per_day(df, col):
    """Delta ln (jumlah / hari dalam bulan) untuk deret bulanan berurutan."""
    df = df.sort_values("month")
    return np.diff(np.log(df[col].to_numpy(float)) - np.log(days_in_month(df["month"])))


def partial_r(x, y, z):
    """Korelasi x dan y setelah pengaruh linear z dikeluarkan dari keduanya."""
    Z = sm.add_constant(np.asarray(z, float))
    return pearson(sm.OLS(x, Z).fit().resid, sm.OLS(y, Z).fit().resid)


def lin_ccc(x, y):
    x, y = np.asarray(x, float), np.asarray(y, float)
    sxy = np.cov(x, y, ddof=0)[0, 1]
    return float(2 * sxy / (x.var() + y.var() + (x.mean() - y.mean()) ** 2))


def days_in_month(months):
    return pd.PeriodIndex(months, freq="M").days_in_month.to_numpy(float)


def holidays_per_month():
    h = pd.read_csv(config.HOLIDAY_FILE)
    h = h[h["country"] == config.HOLIDAY_COUNTRY]
    return h.assign(month=h["date"].str[:7]).groupby("month").size()


HOLIDAYS = None


def agreement_metrics(df):
    """df: kolom month (YYYY-MM berurutan), G, M. Mengembalikan dict metrik Table III."""
    global HOLIDAYS
    if HOLIDAYS is None:
        HOLIDAYS = holidays_per_month()
    df = df.sort_values("month").reset_index(drop=True)
    G, M = df["G"].to_numpy(float), df["M"].to_numpy(float)
    lg, lm, ld = np.log(G), np.log(M), np.log(days_in_month(df["month"]))
    dG, dM = np.diff(lg), np.diff(lm)
    dGd, dMd = np.diff(lg - ld), np.diff(lm - ld)
    dH = np.diff(df["month"].map(HOLIDAYS).fillna(0).to_numpy(float))
    yG, yM = lg[12:] - lg[:-12], lm[12:] - lm[:-12]
    d = lg - lm
    t = (pd.to_datetime(df["month"]) - pd.to_datetime(df["month"].iloc[0])).dt.days.to_numpy() / 365.25
    ols = sm.OLS(d, sm.add_constant(t)).fit(cov_type="HAC", cov_kwds={"maxlags": 6})
    slope_ci = ols.conf_int()[1]
    lvl_ci = block_bootstrap_ci(G, M, pearson)
    dlog_ci = block_bootstrap_ci(dG, dM, pearson)
    dday_ci = block_bootstrap_ci(dGd, dMd, pearson)
    yoy_ci = (block_bootstrap_ci(yG, yM, pearson, block=config.YOY_BOOTSTRAP_BLOCK_MONTHS)
              if len(yG) >= 2 * config.YOY_BOOTSTRAP_BLOCK_MONTHS else (np.nan, np.nan))
    med_ci = block_bootstrap_ci(G, M, lambda g, m: float(np.median(g / m)))
    sd = float(np.std(d, ddof=1))
    med = float(np.median(G / M))
    return {
        "n_months": len(df), "n_pairs": len(dG), "n_yoy": len(yG),
        "pearson_yoy_ci_low": yoy_ci[0], "pearson_yoy_ci_high": yoy_ci[1],
        "median_ratio_ci_low": med_ci[0], "median_ratio_ci_high": med_ci[1],
        "pearson_level": pearson(G, M), "pearson_level_ci_low": lvl_ci[0], "pearson_level_ci_high": lvl_ci[1],
        "spearman_level": float(stats.spearmanr(G, M)[0]),
        "pearson_dlog": pearson(dG, dM), "pearson_dlog_ci_low": dlog_ci[0], "pearson_dlog_ci_high": dlog_ci[1],
        "pearson_dlog_day": pearson(dGd, dMd), "pearson_dlog_day_ci_low": dday_ci[0],
        "pearson_dlog_day_ci_high": dday_ci[1], "pearson_dlog_day_hol": partial_r(dGd, dMd, dH),
        "pearson_yoy": pearson(yG, yM) if len(yG) > 2 else np.nan,
        "mape_pct": float(100 * np.mean(np.abs(G - M) / M)),
        "mape_cal_pct": float(100 * np.mean(np.abs(G / med - M) / M)),
        "median_ratio": med,
        "ba_bias": float(d.mean()), "ba_sd": sd,
        "ba_loa_low": float(d.mean() - 1.96 * sd), "ba_loa_high": float(d.mean() + 1.96 * sd),
        "ba_trend_per_year": float(ols.params[1]), "ba_trend_ci_low": float(slope_ci[0]),
        "ba_trend_ci_high": float(slope_ci[1]), "ba_trend_p": float(ols.pvalues[1]),
        "ccc_level": lin_ccc(G, M),
    }


def piecewise_trend(df, break_month=config.RECOVERY_BREAK_MONTH):
    """d_t = a + b1 t + c P_t + b2 (t - t0) P_t, P_t = 1 sejak break_month; t dalam tahun. SE HAC (lag 6)."""
    df = df.sort_values("month").reset_index(drop=True)
    d = np.log(df["G"].to_numpy(float) / df["M"].to_numpy(float))
    dates = pd.to_datetime(df["month"])
    t = (dates - dates.iloc[0]).dt.days.to_numpy() / 365.25
    t0 = (pd.Timestamp(break_month + "-01") - dates.iloc[0]).days / 365.25
    P = (df["month"] >= break_month).to_numpy(float)
    X = np.column_stack([np.ones_like(t), t, P, (t - t0) * P])
    fit = sm.OLS(d, X).fit(cov_type="HAC", cov_kwds={"maxlags": 6})
    post = fit.t_test([0, 1, 0, 1])
    ci_pre, ci_post = fit.conf_int()[1], post.conf_int()[0]
    return {"t0_years": t0, "a": fit.params[0], "b1": fit.params[1], "c": fit.params[2], "b2": fit.params[3],
            "sd": float(np.std(d, ddof=1)), "resid_sd": float(np.sqrt(fit.ssr / fit.df_resid)),
            "slope_pre": fit.params[1], "slope_pre_ci_low": ci_pre[0], "slope_pre_ci_high": ci_pre[1],
            "slope_pre_p": fit.pvalues[1],
            "slope_post": float(np.squeeze(post.effect)), "slope_post_ci_low": ci_post[0],
            "slope_post_ci_high": ci_post[1], "slope_post_p": float(np.squeeze(post.pvalue)),
            "level_shift": fit.params[2], "level_shift_p": fit.pvalues[2]}


# ----------------------------------------------------------------------
# SINGAPURA
# ----------------------------------------------------------------------

def mpa_series():
    total = read_mpa("total")[["month", "number_of_vessels"]].rename(columns={"number_of_vessels": "M"})
    bt = read_mpa("by_type")
    bt["group"] = bt["vessel_type"].map(config.MPA_TYPE_GROUP)
    if bt["group"].isna().any():
        raise ValueError(f"Jenis MPA tanpa pemetaan: {sorted(bt.loc[bt['group'].isna(), 'vessel_type'].unique())}")
    by_group = bt.groupby(["month", "group"])["number_of_vessels"].sum().rename("M").reset_index()
    passenger = bt[bt["vessel_type"] == "Passenger"][["month", "number_of_vessels"]].rename(columns={"number_of_vessels": "M"})
    return total, by_group, passenger


def gfw_series(gfw, rule="start", gt="all", group="All", subset="sgp", cleaning="baseline"):
    sel = gfw.query("cleaning == @cleaning and subset == @subset and cross_country_rule == @rule "
                    "and gt_version == @gt and ship_group == @group")
    return sel[["month", "n_events"]].rename(columns={"n_events": "G"})


def singapore(gfw):
    total, by_group, _ = mpa_series()
    cases = {
        "Total": (gfw_series(gfw), total),
        "Passenger": (gfw_series(gfw, group="Passenger"), by_group[by_group["group"] == "Passenger"]),
        "Cargo": (gfw_series(gfw, group="Cargo"), by_group[by_group["group"] == "Cargo"]),
        "Other": (gfw_series(gfw, group="Other"), by_group[by_group["group"] == "Other"]),
        "Total, cross-country excluded": (gfw_series(gfw, rule="exclude"), total),
        "Total, start or end in Singapore": (gfw_series(gfw, rule="any"), total),
        "Total, known GT > 75 only": (gfw_series(gfw, gt="gt_known_gt75"), total),
        "Total, confidence = 4": (gfw_series(gfw, cleaning="conf4_720"), total),
    }
    rows, series, trends = [], [], []
    for name, (g, m) in cases.items():
        df = g.merge(m[["month", "M"]], on="month")
        for period, first in PERIODS.items():
            rows.append({"series": name, "period": period, **agreement_metrics(df[df["month"] >= first])})
        sens = agreement_metrics(df[df["month"] >= config.RECOVERY_SENSITIVITY_MONTH])
        rows.append({"series": name, "period": "post2023", **sens})
        trends.append({"series": name, **piecewise_trend(df)})
        series.append(df.assign(series=name, ratio=df["G"] / df["M"], d=np.log(df["G"] / df["M"])))
    tbl = pd.DataFrame(rows)
    tbl.to_csv(config.TABLE_DIR / "tbl3_validation_metrics.csv", index=False)
    pw = pd.DataFrame(trends)
    pw.to_csv(config.TABLE_DIR / "rq1_piecewise_trends.csv", index=False)
    aligned = pd.concat(series)
    aligned.to_csv(config.PROCESSED_DIR / "rq1_aligned_series.csv", index=False)
    # uji selisih korelasi per hari confidence = 4 vs baseline (bootstrap berpasangan)
    diff = []
    for period, first in PERIODS.items():
        a = aligned[(aligned["series"] == "Total, confidence = 4") & (aligned["month"] >= first)]
        b = aligned[(aligned["series"] == "Total") & (aligned["month"] >= first)]
        if not (a["month"].to_numpy() == b["month"].to_numpy()).all():
            raise ValueError("Bulan seri confidence = 4 dan baseline tidak sejajar")
        d, lo, hi = paired_diff_ci(dlog_per_day(a, "G"), dlog_per_day(b, "G"), dlog_per_day(b, "M"))
        diff.append({"period": period, "diff_r_dlog_day": d, "ci_low": lo, "ci_high": hi})
    pd.DataFrame(diff).to_csv(config.TABLE_DIR / "rq1_conf4_vs_baseline.csv", index=False)
    return tbl, pw, pd.DataFrame(diff).set_index("period")


def shift_share(gfw, out_name="rq1_decomposition.csv"):
    """Dekomposisi R = G/M = sum_k s_k rho_k + u antara dua periode (config.DECOMPOSITION).
    out_name: berkas keluaran di outputs/tables (cargo_gap.py memakai nama lain untuk varian reklasifikasi)."""
    _, by_group, _ = mpa_series()
    G = gfw.query("cleaning == 'baseline' and subset == 'sgp' and cross_country_rule == 'start' "
                  "and gt_version == 'all'").pivot(index="month", columns="ship_group", values="n_events")
    M = by_group.pivot(index="month", columns="group", values="M")
    M["All"] = M[GROUPS].sum(axis=1)
    rows = []
    for comp, spec in config.DECOMPOSITION.items():
        per = {}
        for side, (lo, hi) in spec.items():
            g, m = G.loc[lo:hi].sum(), M.loc[lo:hi].sum()
            per[side] = {"R": g["All"] / m["All"], "u": g["Unknown"] / m["All"],
                         "s": {k: m[k] / m["All"] for k in GROUPS}, "rho": {k: g[k] / m[k] for k in GROUPS}}
        a, b = per["a"], per["b"]
        for k in GROUPS:
            s_bar, rho_bar = (a["s"][k] + b["s"][k]) / 2, (a["rho"][k] + b["rho"][k]) / 2
            rows.append({"comparison": comp, "component": k, "period_a": "–".join(spec["a"]),
                         "period_b": "–".join(spec["b"]), "s_a": a["s"][k], "s_b": b["s"][k],
                         "rho_a": a["rho"][k], "rho_b": b["rho"][k],
                         "within": s_bar * (b["rho"][k] - a["rho"][k]),
                         "composition": rho_bar * (b["s"][k] - a["s"][k])})
        rows.append({"comparison": comp, "component": "Unidentified", "period_a": "–".join(spec["a"]),
                     "period_b": "–".join(spec["b"]), "rho_a": a["u"], "rho_b": b["u"], "within": b["u"] - a["u"],
                     "composition": 0.0})
        rows.append({"comparison": comp, "component": "All", "period_a": "–".join(spec["a"]),
                     "period_b": "–".join(spec["b"]), "s_a": 1.0, "s_b": 1.0, "rho_a": a["R"], "rho_b": b["R"]})
    dec = pd.DataFrame(rows)
    for comp in config.DECOMPOSITION:
        parts = dec[(dec["comparison"] == comp) & (dec["component"] != "All")]
        tot = (dec["comparison"] == comp) & (dec["component"] == "All")
        dec.loc[tot, "within"] = parts.loc[parts["component"] != "Unidentified", "within"].sum()
        dec.loc[tot, "composition"] = parts["composition"].sum()
        dec.loc[tot, "unidentified"] = parts.loc[parts["component"] == "Unidentified", "within"].sum()
        R = dec.loc[tot].iloc[0]
        gap = (R["rho_b"] - R["rho_a"]) - (R["within"] + R["composition"] + R["unidentified"])
        if abs(gap) > 1e-9:
            raise AssertionError(f"Dekomposisi {comp} tidak tepat: selisih {gap}")
    dec.to_csv(config.TABLE_DIR / out_name, index=False)
    return dec


# ----------------------------------------------------------------------
# BATAM
# ----------------------------------------------------------------------

def consecutive_dlog(df, a, b, per_day=False):
    """Korelasi perubahan log antarbulan, hanya untuk pasangan bulan yang berurutan.
    Mengembalikan (r, n pasangan, CI bawah, CI atas); CI dari moving-block bootstrap pada pasangan."""
    df = df.sort_values("month").reset_index(drop=True)
    idx = pd.PeriodIndex(df["month"], freq="M")
    ok = (idx[1:] - idx[:-1]).map(lambda x: x.n) == 1
    ld = np.log(days_in_month(df["month"])) if per_day else 0.0
    da = np.diff(np.log(df[a].to_numpy(float)) - ld)[ok]
    db = np.diff(np.log(df[b].to_numpy(float)) - ld)[ok]
    n = int(ok.sum())
    if n <= 2:
        return np.nan, n, np.nan, np.nan
    return (pearson(da, db), n, *block_bootstrap_ci(da, db, pearson))


def batam(gfw_comp, bp):
    rows = []
    for name in config.BPBATAM_COMPARISONS:
        g = gfw_comp[gfw_comp["comparison"] == name][["month", "n_events"]].rename(columns={"n_events": "G"})
        # hanya bulan yang dilaporkan langsung: bulan turunan dari selisih kumulatif terganggu revisi antar-edisi
        b = bp[(bp["group"] == name) & (bp["source"] == "direct")][["month", "calls", "source"]].rename(columns={"calls": "B"})
        df = g.merge(b, on="month")
        df = df.sort_values("month").reset_index(drop=True)
        rho, p_rho = stats.spearmanr(df["G"], df["B"])
        r_d, n_d, r_d_lo, r_d_hi = consecutive_dlog(df, "G", "B")
        r_dd, _, r_dd_lo, r_dd_hi = consecutive_dlog(df, "G", "B", per_day=True)
        G, B = df["G"].to_numpy(float), df["B"].to_numpy(float)
        med_ci = block_bootstrap_ci(G, B, lambda g, m: float(np.median(g / m)))
        rho_ci = block_bootstrap_ci(G, B, lambda g, m: float(stats.spearmanr(g, m)[0]))
        rows.append({"comparison": name, "n_months": len(df), "first_month": df["month"].min(),
                     "last_month": df["month"].max(), "gfw_median": df["G"].median(), "bpbatam_median": df["B"].median(),
                     "median_ratio": float(np.median(G / B)), "median_ratio_ci_low": med_ci[0],
                     "median_ratio_ci_high": med_ci[1],
                     "mape_pct": float(100 * np.mean(np.abs(G - B) / B)),
                     "pearson_level": pearson(G, B), "spearman_level": float(rho), "spearman_p": float(p_rho),
                     "spearman_ci_low": rho_ci[0], "spearman_ci_high": rho_ci[1],
                     "pearson_dlog": r_d, "pearson_dlog_ci_low": r_d_lo, "pearson_dlog_ci_high": r_d_hi,
                     "pearson_dlog_day": r_dd, "pearson_dlog_day_ci_low": r_dd_lo, "pearson_dlog_day_ci_high": r_dd_hi,
                     "n_dlog_pairs": n_d})
    tbl = pd.DataFrame(rows)
    tbl.to_csv(config.TABLE_DIR / "rq1b_batam_comparisons.csv", index=False)
    return tbl


def facility_attribution(gfw_fac, bp):
    """Diagnostik: event GFW per fasilitas hasil pencocokan 4 km vs call BP Batam per kelompok terminal."""
    bp = bp[bp["source"] == "direct"]
    months = sorted(bp["month"].unique())
    rows = []
    for name, spec in config.BPBATAM_GROUPS.items():
        g = gfw_fac[(gfw_fac["facility_name"] == spec["facility"]) & (gfw_fac["ships"] == spec["ships"])
                    & (gfw_fac["facility_match_quality"] != "Ambigu") & gfw_fac["month"].isin(months)]["n_events"].sum()
        b = bp[(bp["group"] == name) & bp["month"].isin(months)]["calls"].sum()
        rows.append({"terminal_group": name, "facility": spec["facility"], "ships": spec["ships"],
                     "gfw_events": int(g), "bpbatam_calls": int(b), "ratio": g / b if b else np.nan})
    tbl = pd.DataFrame(rows)
    tbl.to_csv(config.TABLE_DIR / "rq1b_facility_attribution.csv", index=False)
    return tbl


def ferry_triangulation(gfw_comp, bp):
    _, _, passenger = mpa_series()
    g = gfw_comp[gfw_comp["comparison"] == config.FERRY_COMPARISON][["month", "n_events"]].rename(columns={"n_events": "gfw"})
    b = (bp[(bp["group"] == config.FERRY_COMPARISON) & (bp["source"] == "direct")][["month", "calls"]]
         .rename(columns={"calls": "bpbatam"}))
    df = (passenger.rename(columns={"M": "mpa_passenger"}).merge(g, on="month", how="left")
          .merge(b, on="month", how="left").sort_values("month"))
    df.to_csv(config.TABLE_DIR / "rq1c_ferry_triangulation.csv", index=False)
    gm = df.dropna(subset=["gfw"])
    rows = []
    for period, first in {**PERIODS, "post2023": config.RECOVERY_SENSITIVITY_MONTH}.items():
        p = gm[gm["month"] >= first]
        r_d, n_d, r_d_lo, r_d_hi = consecutive_dlog(p, "gfw", "mpa_passenger")
        r_dd, _, r_dd_lo, r_dd_hi = consecutive_dlog(p, "gfw", "mpa_passenger", per_day=True)
        lvl_ci = block_bootstrap_ci(p["gfw"].to_numpy(float), p["mpa_passenger"].to_numpy(float), pearson)
        rows.append({"period": period, "n_months": len(p), "r_level": pearson(p["gfw"], p["mpa_passenger"]),
                     "r_level_ci_low": lvl_ci[0], "r_level_ci_high": lvl_ci[1],
                     "r_dlog": r_d, "r_dlog_ci_low": r_d_lo, "r_dlog_ci_high": r_d_hi,
                     "r_dlog_day": r_dd, "r_dlog_day_ci_low": r_dd_lo, "r_dlog_day_ci_high": r_dd_hi,
                     "n_dlog_pairs": n_d})
    per = pd.DataFrame(rows)
    per.to_csv(config.TABLE_DIR / "rq1c_ferry_periods.csv", index=False)
    gb = df.dropna(subset=["gfw", "bpbatam"])
    r_gb_d, n_gb_d, _, _ = consecutive_dlog(gb, "gfw", "bpbatam")
    r_gb_dd, _, r_gb_dd_lo, r_gb_dd_hi = consecutive_dlog(gb, "gfw", "bpbatam", per_day=True)
    gb_ci = block_bootstrap_ci(gb["gfw"].to_numpy(float), gb["bpbatam"].to_numpy(float), pearson)
    return per.set_index("period"), {
        "n_months_bp": len(gb), "r_gfw_bp_level": pearson(gb["gfw"], gb["bpbatam"]), "r_gfw_bp_dlog": r_gb_d,
        "r_gfw_bp_level_ci": gb_ci, "r_gfw_bp_dlog_day_ci": (r_gb_dd_lo, r_gb_dd_hi),
        "r_gfw_bp_dlog_day": r_gb_dd, "n_gfw_bp_dlog": n_gb_d,
        "gfw_growth_2021_2025": float(gm[gm["month"].str[:4] == "2025"]["gfw"].mean()
                                      / gm[gm["month"].str[:4] == "2021"]["gfw"].mean()),
        "mpa_growth_2021_2025": float(gm[gm["month"].str[:4] == "2025"]["mpa_passenger"].mean()
                                      / gm[gm["month"].str[:4] == "2021"]["mpa_passenger"].mean())}


# ----------------------------------------------------------------------
# ANGKA HASIL
# ----------------------------------------------------------------------

def fmt_ci(lo, hi, fmt="{:.2f}"):
    return f"{fmt.format(lo)} to {fmt.format(hi)}"


def fmt_p(p):
    return "p < 0.001" if p < 0.001 else f"p = {p:.3f}"


def metric_values(tbl):
    """rq1.<metrik>_<seri>[_post|_post2023] untuk semua seri dan periode."""
    values = {}
    suffix = {"full": "", "post": "_post", "post2023": "_post2023"}
    for _, r in tbl.iterrows():
        k = SERIES_KEYS[r["series"]] + suffix[r["period"]]
        values.update({
            f"rq1.n_months_{k}": (int(r["n_months"]), "{:,}"),
            f"rq1.n_pairs_{k}": (int(r["n_pairs"]), "{:,}"),
            f"rq1.n_yoy_{k}": (int(r["n_yoy"]), "{:,}"),
            f"rq1.pearson_yoy_{k}_ci": (fmt_ci(r["pearson_yoy_ci_low"], r["pearson_yoy_ci_high"]), "{}"),
            f"rq1.median_ratio_{k}_ci": (fmt_ci(r["median_ratio_ci_low"], r["median_ratio_ci_high"]), "{}"),
            f"rq1.pearson_level_{k}": (r["pearson_level"], "{:.2f}"),
            f"rq1.pearson_level_{k}_ci": (fmt_ci(r["pearson_level_ci_low"], r["pearson_level_ci_high"]), "{}"),
            f"rq1.spearman_level_{k}": (r["spearman_level"], "{:.2f}"),
            f"rq1.pearson_dlog_{k}": (r["pearson_dlog"], "{:.2f}"),
            f"rq1.pearson_dlog_{k}_ci": (fmt_ci(r["pearson_dlog_ci_low"], r["pearson_dlog_ci_high"]), "{}"),
            f"rq1.pearson_dlog_day_{k}": (r["pearson_dlog_day"], "{:.2f}"),
            f"rq1.pearson_dlog_day_{k}_ci": (fmt_ci(r["pearson_dlog_day_ci_low"], r["pearson_dlog_day_ci_high"]), "{}"),
            f"rq1.pearson_dlog_day_hol_{k}": (r["pearson_dlog_day_hol"], "{:.2f}"),
            f"rq1.pearson_yoy_{k}": (r["pearson_yoy"], "{:.2f}"),
            f"rq1.mape_{k}": (r["mape_pct"], "{:.1f}%"),
            f"rq1.mape_cal_{k}": (r["mape_cal_pct"], "{:.1f}%"),
            f"rq1.median_ratio_{k}": (r["median_ratio"], "{:.2f}"),
            f"rq1.ba_bias_{k}": (r["ba_bias"], "{:.2f}"),
            f"rq1.ba_sd_{k}": (r["ba_sd"], "{:.2f}"),
            f"rq1.ba_loa_{k}": (fmt_ci(r["ba_loa_low"], r["ba_loa_high"]), "{}"),
            f"rq1.ccc_{k}": (r["ccc_level"], "{:.2f}"),
        })
    return values


def main():
    gfw = pd.read_csv(config.PROCESSED_DIR / "gfw_monthly.csv")
    gfw = gfw[gfw["month"].between(config.STUDY_FIRST_MONTH, config.STUDY_LAST_MONTH)]
    tbl, pw, c4 = singapore(gfw)
    pd.set_option("display.width", 250)
    print(tbl.drop(columns=[c for c in tbl.columns if c.endswith(("_low", "_high"))]).round(3).to_string(index=False))
    print(pw.round(3).to_string(index=False))
    dec = shift_share(gfw)
    print(dec.round(3).to_string(index=False))

    values = metric_values(tbl)
    full = tbl[tbl["period"] == "full"]
    values["rq1.hol_max_abs_change"] = (float((full["pearson_dlog_day_hol"] - full["pearson_dlog_day"]).abs().max()),
                                        "{:.2f}")
    post = tbl[tbl["period"] == "post"].set_index("series")["pearson_dlog_day"]
    sens = tbl[tbl["period"] == "post2023"].set_index("series")["pearson_dlog_day"]
    values["rq1.sens_max_abs_change"] = (float((post - sens).abs().max()), "{:.2f}")
    values["rq1.n_months"] = values["rq1.n_months_total"]
    values["rq1.break_month"] = (pd.Period(config.RECOVERY_BREAK_MONTH).strftime("%B %Y"), "{}")
    values["rq1.sens_month"] = (pd.Period(config.RECOVERY_SENSITIVITY_MONTH).strftime("%B %Y"), "{}")
    for _, r in pw.iterrows():
        k = SERIES_KEYS[r["series"]]
        values.update({
            f"rq1.pw_pre_{k}": (r["slope_pre"], "{:.3f}"),
            f"rq1.pw_pre_{k}_ci": (fmt_ci(r["slope_pre_ci_low"], r["slope_pre_ci_high"], "{:.3f}"), "{}"),
            f"rq1.pw_pre_{k}_p": (fmt_p(r["slope_pre_p"]), "{}"),
            f"rq1.pw_post_{k}": (r["slope_post"], "{:.3f}"),
            f"rq1.pw_post_{k}_ci": (fmt_ci(r["slope_post_ci_low"], r["slope_post_ci_high"], "{:.3f}"), "{}"),
            f"rq1.pw_post_{k}_p": (fmt_p(r["slope_post_p"]), "{}"),
            f"rq1.pw_shift_{k}": (r["level_shift"], "{:.2f}"),
            f"rq1.pw_resid_sd_{k}": (r["resid_sd"], "{:.2f}"),
            f"rq1.pw_post_{k}_pct": (100 * (np.exp(r["slope_post"]) - 1), "{:.0f}%"),
        })
    for period, sfx in [("full", ""), ("post", "_post")]:
        r = c4.loc[period]
        values[f"rq1.conf4_diff_r_day{sfx}"] = (r["diff_r_dlog_day"], "{:.2f}")
        values[f"rq1.conf4_diff_r_day{sfx}_ci"] = (fmt_ci(r["ci_low"], r["ci_high"]), "{}")
    # komposisi jenis: MPA vs GFW subset Singapura (jendela studi)
    _, by_group, _ = mpa_series()
    mpa_share = 100 * by_group.groupby("group")["M"].sum() / by_group["M"].sum()
    g_sgp = gfw.query("cleaning == 'baseline' and subset == 'sgp' and cross_country_rule == 'start' "
                      "and gt_version == 'all' and ship_group != 'All'")
    gfw_share = 100 * g_sgp.groupby("ship_group")["n_events"].sum() / g_sgp["n_events"].sum()
    for grp in GROUPS:
        values[f"rq1.mpa_share_{grp.lower()}"] = (float(mpa_share[grp]), "{:.1f}%")
        values[f"rq1.gfw_sgp_share_{grp.lower()}"] = (float(gfw_share[grp]), "{:.1f}%")
    values["rq1.gfw_sgp_share_unknown"] = (float(gfw_share["Unknown"]), "{:.1f}%")
    aligned = pd.read_csv(config.PROCESSED_DIR / "rq1_aligned_series.csv")
    yearly = (aligned[aligned["series"] == "Total"].assign(year=lambda x: x["month"].str[:4])
              .groupby("year")["ratio"].median())
    yearly.rename("median_ratio").to_csv(config.TABLE_DIR / "rq1_ratio_by_year.csv")
    values["rq1.ratio_2021_total"] = (float(yearly.loc["2021"]), "{:.2f}")
    values["rq1.ratio_2026_total"] = (float(yearly.loc["2026"]), "{:.2f}")
    # dekomposisi
    for comp in config.DECOMPOSITION:
        d = dec[dec["comparison"] == comp].set_index("component")
        R = d.loc["All"]
        dR = R["rho_b"] - R["rho_a"]
        values.update({
            f"rq1.dec_{comp}_period_a": ("–".join(pd.Period(x).strftime("%B %Y") for x in config.DECOMPOSITION[comp]["a"]), "{}"),
            f"rq1.dec_{comp}_period_b": ("–".join(pd.Period(x).strftime("%B %Y") for x in config.DECOMPOSITION[comp]["b"]), "{}"),
            f"rq1.dec_{comp}_R_a": (R["rho_a"], "{:.2f}"), f"rq1.dec_{comp}_R_b": (R["rho_b"], "{:.2f}"),
            f"rq1.dec_{comp}_dR": (dR, "{:.3f}"),
            f"rq1.dec_{comp}_within": (R["within"], "{:.3f}"), f"rq1.dec_{comp}_comp": (R["composition"], "{:.3f}"),
            f"rq1.dec_{comp}_unid": (R["unidentified"], "{:.3f}"),
            f"rq1.dec_{comp}_within_pct": (100 * R["within"] / dR, "{:.0f}%"),
            f"rq1.dec_{comp}_comp_pct": (100 * R["composition"] / dR, "{:.0f}%"),
            f"rq1.dec_{comp}_unid_pct": (100 * R["unidentified"] / dR, "{:.0f}%"),
        })
        for grp in GROUPS:
            g = grp.lower()
            values.update({
                f"rq1.dec_{comp}_s_a_{g}": (100 * d.loc[grp, "s_a"], "{:.1f}%"),
                f"rq1.dec_{comp}_s_b_{g}": (100 * d.loc[grp, "s_b"], "{:.1f}%"),
                f"rq1.dec_{comp}_rho_a_{g}": (d.loc[grp, "rho_a"], "{:.2f}"),
                f"rq1.dec_{comp}_rho_b_{g}": (d.loc[grp, "rho_b"], "{:.2f}"),
                f"rq1.dec_{comp}_within_{g}": (d.loc[grp, "within"], "{:.3f}"),
                f"rq1.dec_{comp}_comp_{g}": (d.loc[grp, "composition"], "{:.3f}"),
            })

    bp = pd.read_csv(config.PROCESSED_DIR / "bpbatam_group_monthly.csv")
    comp = pd.read_csv(config.PROCESSED_DIR / "gfw_batam_comparison_monthly.csv")
    fac = pd.read_csv(config.PROCESSED_DIR / "gfw_batam_terminal_monthly.csv")
    bt = batam(comp, bp)
    fa = facility_attribution(fac, bp)
    ferry, ferry_bp = ferry_triangulation(comp, bp)
    print(bt.round(3).to_string(index=False))
    print(fa.round(3).to_string(index=False))
    print(ferry.round(3).to_string())
    print({k: round(v, 3) if isinstance(v, float) else v for k, v in ferry_bp.items()})

    b = bt.set_index("comparison")
    for key, name in [("centre", "Batam Centre terminal"), ("pax", "Batam passenger terminals (all)"),
                      ("cargo", "Batam cargo terminals (all)")]:
        values[f"rq1b.{key}_n_months"] = (int(b.loc[name, "n_months"]), "{:,}")
        values[f"rq1b.{key}_n_pairs"] = (int(b.loc[name, "n_dlog_pairs"]), "{:,}")
        values[f"rq1b.{key}_median_ratio"] = (b.loc[name, "median_ratio"], "{:.2f}")
        values[f"rq1b.{key}_mape"] = (b.loc[name, "mape_pct"], "{:.1f}%")
        values[f"rq1b.{key}_spearman"] = (b.loc[name, "spearman_level"], "{:.2f}")
        values[f"rq1b.{key}_pearson_dlog"] = (b.loc[name, "pearson_dlog"], "{:.2f}")
        values[f"rq1b.{key}_pearson_dlog_day"] = (b.loc[name, "pearson_dlog_day"], "{:.2f}")
        for col in ["median_ratio", "spearman", "pearson_dlog", "pearson_dlog_day"]:
            values[f"rq1b.{key}_{col}_ci"] = (fmt_ci(b.loc[name, f"{col}_ci_low"], b.loc[name, f"{col}_ci_high"]), "{}")
    values["rq1b.first_month"] = (pd.Period(b["first_month"].min()).strftime("%B %Y"), "{}")
    values["rq1b.last_month"] = (pd.Period(b["last_month"].max()).strftime("%B %Y"), "{}")
    f = fa.set_index("terminal_group")
    values["rq1b.attr_ratio_centre"] = (f.loc["Batam Centre", "ratio"], "{:.2f}")
    values["rq1b.attr_ratio_harbour_bay"] = (f.loc["Harbour Bay", "ratio"], "{:.3f}")
    values["rq1b.attr_ratio_sekupang_ferry"] = (f.loc["Sekupang ferry", "ratio"], "{:.3f}")
    values["rq1b.attr_ratio_telaga_punggur"] = (f.loc["Telaga Punggur", "ratio"], "{:.2f}")
    values["rq1b.attr_ratio_kabil"] = (f.loc["Kabil", "ratio"], "{:.3f}")
    values["rq1b.attr_ratio_sekupang_cargo"] = (f.loc["Sekupang cargo", "ratio"], "{:.3f}")
    values["rq1b.attr_ratio_batu_ampar"] = (f.loc["Batu Ampar", "ratio"], "{:.2f}")
    for period, sfx in [("full", ""), ("post", "_post"), ("post2023", "_post2023")]:
        r = ferry.loc[period]
        values.update({
            f"rq1c.n_months{sfx}": (int(r["n_months"]), "{:,}"),
            f"rq1c.corr_gfw_mpa_passenger{sfx}": (r["r_level"], "{:.2f}"),
            f"rq1c.corr_gfw_mpa_passenger_dlog{sfx}": (r["r_dlog"], "{:.2f}"),
            f"rq1c.corr_gfw_mpa_passenger_dlog_day{sfx}": (r["r_dlog_day"], "{:.2f}"),
            f"rq1c.corr_gfw_mpa_passenger{sfx}_ci": (fmt_ci(r["r_level_ci_low"], r["r_level_ci_high"]), "{}"),
            f"rq1c.corr_gfw_mpa_passenger_dlog{sfx}_ci": (fmt_ci(r["r_dlog_ci_low"], r["r_dlog_ci_high"]), "{}"),
            f"rq1c.corr_gfw_mpa_passenger_dlog_day{sfx}_ci": (fmt_ci(r["r_dlog_day_ci_low"], r["r_dlog_day_ci_high"]), "{}"),
            f"rq1c.n_pairs{sfx}": (int(r["n_dlog_pairs"]), "{:,}"),
        })
    values.update({
        "rq1c.n_months_bp": (ferry_bp["n_months_bp"], "{:,}"),
        "rq1c.n_pairs_bp": (ferry_bp["n_gfw_bp_dlog"], "{:,}"),
        "rq1c.corr_gfw_bpbatam": (ferry_bp["r_gfw_bp_level"], "{:.2f}"),
        "rq1c.corr_gfw_bpbatam_dlog": (ferry_bp["r_gfw_bp_dlog"], "{:.2f}"),
        "rq1c.corr_gfw_bpbatam_dlog_day": (ferry_bp["r_gfw_bp_dlog_day"], "{:.2f}"),
        "rq1c.corr_gfw_bpbatam_ci": (fmt_ci(*ferry_bp["r_gfw_bp_level_ci"]), "{}"),
        "rq1c.corr_gfw_bpbatam_dlog_day_ci": (fmt_ci(*ferry_bp["r_gfw_bp_dlog_day_ci"]), "{}"),
        "rq1c.gfw_growth_2021_2025": (ferry_bp["gfw_growth_2021_2025"], "{:.1f}"),
        "rq1c.mpa_growth_2021_2025": (ferry_bp["mpa_growth_2021_2025"], "{:.1f}"),
    })
    record_numbers("validate_external.py", values)


if __name__ == "__main__":
    main()
