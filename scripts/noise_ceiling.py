"""
Batas atas korelasi perubahan bulanan karena derau cacah.

GFW ideal yang menangkap setiap kedatangan MPA secara independen dengan peluang tetap disimulasikan per
kelompok kapal k dan periode:  G*_t ~ Binomial(M_t, rho_k),  rho_k = median rasio G/M kelompok itu pada periode
yang sama. Untuk semua kapal, G*_t adalah jumlah tarikan ketiga kelompok (Cargo, Passenger, Other), sehingga
pergeseran bauran kapal ikut terbawa, dan r dihitung terhadap total MPA seperti di Table III.

Dari config.NOISE_CEILING_DRAWS tarikan dilaporkan:
  - median dan persentil 2,5-97,5 r antara Delta ln(G*/D) dan Delta ln(M/D): batas atas r yang bisa dicapai bila
    satu-satunya derau adalah derau binomial
  - SD Delta ln(M/D) (sinyal) dan SD derau binomial yang diharapkan pada Delta ln G*
  - r teramati (sama dengan Table III) dan porsi tarikan dengan r* <= r teramati
  - uji silang: pendekatan analitik r = s / sqrt(s^2 + e^2) (s = SD sinyal, e = SD derau) untuk tiap kelompok

Masukan   data/processed/rq1_aligned_series.csv (validate_external.py), MPA by_type
Keluaran  outputs/tables/noise_ceiling.csv
Kunci numbers.json : ceil.*

Pemakaian (dari folder induk scripts/):  python scripts/noise_ceiling.py
"""

import numpy as np
import pandas as pd

import config
import validate_external as ve
from common import record_numbers

GROUPS = ve.GROUPS
SERIES = {"Total": "total", "Cargo": "cargo", "Passenger": "passenger", "Other": "other"}


def dlog_day(values, months):
    return np.diff(np.log(np.asarray(values, float)) - np.log(ve.days_in_month(months)))


def expected_noise_sd(M_parts, rhos):
    """SD derau binomial yang diharapkan pada Delta ln G* (pendekatan delta): Var ln G = sum p(1-p)M / (sum pM)^2."""
    num = sum(r * (1 - r) * np.asarray(m, float) for m, r in zip(M_parts, rhos))
    den = sum(r * np.asarray(m, float) for m, r in zip(M_parts, rhos)) ** 2
    v = num / den
    return float(np.sqrt(np.mean(v[1:] + v[:-1])))


def simulate(M_parts, rhos, M_ref, months, draws=config.NOISE_CEILING_DRAWS, seed=config.SEED):
    """r* untuk setiap tarikan: G* = sum_k Binomial(M_k,t, rho_k), dibandingkan dengan M_ref."""
    rng = np.random.default_rng(seed)
    dM = dlog_day(M_ref, months)
    parts = [np.asarray(m, np.int64) for m in M_parts]
    out = np.empty(draws)
    for i in range(draws):
        G = sum(rng.binomial(m, r) for m, r in zip(parts, rhos))
        out[i] = ve.pearson(dlog_day(G, months), dM)
    return out


def ceiling_row(name, period, months, G_obs, M_ref, M_parts, rhos):
    sims = simulate(M_parts, rhos, M_ref, months)
    r_obs = ve.pearson(dlog_day(G_obs, months), dlog_day(M_ref, months))
    lo, med, hi = np.percentile(sims, [2.5, 50, 97.5])
    return {"series": name, "period": period, "n_months": len(months), "n_pairs": len(months) - 1,
            "rho": rhos[0] if len(rhos) == 1 else np.nan, "sd_dlog_mpa": float(np.std(dlog_day(M_ref, months), ddof=1)),
            "noise_sd": expected_noise_sd(M_parts, rhos), "r_observed": r_obs,
            "ceiling_median": med, "ceiling_low": lo, "ceiling_high": hi, "p_sim_le_observed": float(np.mean(sims <= r_obs))}


def run(aligned, by_group):
    rows = []
    for period, first in ve.PERIODS.items():
        a = aligned[aligned["month"] >= first]
        grp = {g: a[a["series"] == g].sort_values("month") for g in SERIES}
        rhos = {g: float(np.median(grp[g]["G"] / grp[g]["M"])) for g in GROUPS}
        for g in GROUPS:
            d = grp[g]
            rows.append(ceiling_row(g, period, d["month"].to_numpy(), d["G"], d["M"], [d["M"]], [rhos[g]]))
        t = grp["Total"]
        parts = by_group[by_group["month"].isin(t["month"])].pivot(index="month", columns="group", values="M")
        parts = parts.reindex(t["month"])
        rows.append(ceiling_row("Total", period, t["month"].to_numpy(), t["G"], t["M"],
                                [parts[g] for g in GROUPS], [rhos[g] for g in GROUPS]))
    return pd.DataFrame(rows)


def main():
    aligned = pd.read_csv(config.PROCESSED_DIR / "rq1_aligned_series.csv")
    aligned = aligned[aligned["series"].isin(SERIES)]
    _, by_group, _ = ve.mpa_series()
    res = run(aligned, by_group)
    res["analytic"] = res["sd_dlog_mpa"] / np.sqrt(res["sd_dlog_mpa"] ** 2 + res["noise_sd"] ** 2)
    res.to_csv(config.TABLE_DIR / "noise_ceiling.csv", index=False)
    pd.set_option("display.width", 250)
    print(res.round(3).to_string(index=False))
    single = res["series"] != "Total"                 # total: sinyal juga memuat pergeseran bauran kapal

    values = {"ceil.draws": (config.NOISE_CEILING_DRAWS, "{:,}"),
              "ceil.analytic_max_abs_diff": (float((res.loc[single, "ceiling_median"]
                                                    - res.loc[single, "analytic"]).abs().max()), "{:.3f}")}
    sfx = {"full": "", "post": "_post"}
    for _, r in res.iterrows():
        k = SERIES[r["series"]] + sfx[r["period"]]
        p = r["p_sim_le_observed"]
        values.update({
            f"ceil.r_{k}": (r["ceiling_median"], "{:.2f}"),
            f"ceil.r_{k}_ci": (ve.fmt_ci(r["ceiling_low"], r["ceiling_high"]), "{}"),
            f"ceil.sd_dlog_mpa_{k}": (r["sd_dlog_mpa"], "{:.3f}"),
            f"ceil.noise_sd_{k}": (r["noise_sd"], "{:.3f}"),
            f"ceil.r_observed_{k}": (r["r_observed"], "{:.2f}"),
            f"ceil.p_{k}": ("< 0.001" if p < 0.001 else f"{p:.3f}", "{}"),
        })
    record_numbers("noise_ceiling.py", values)


if __name__ == "__main__":
    main()
