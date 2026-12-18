"""
Cek integritas data: kelengkapan unduhan GFW (tanpa internet) dan dua masalah data BP Batam (keterangan Fig. 5
dan Limitations artikel).

Masukan
  <RAW_ROOT>/output/<YYYY>/<MM>/port_visits.csv dan .completed_days.txt   (hanya dibaca)
  data/external/bpbatam/pdf/bpbatam_kinerja_2025_jan-{sep,des}.pdf     (teks lewat pdftotext -raw)
  data/processed/bpbatam_group_monthly.csv
Keluaran
  outputs/tables/integrity_daily_counts.csv     day (UTC), n_events, completed, rolling_median, robust_z, low
  outputs/tables/integrity_low_runs.csv         rangkaian hari rendah dan defisitnya terhadap median bergulir
  outputs/tables/integrity_bpbatam_summary.csv  call dan GT ringkasan edisi Jan-Sep dan Jan-Des 2025
  outputs/tables/integrity_bpbatam_derived.csv  bulan turunan vs rata-rata bulan langsung di sebelahnya
Kunci numbers.json : integ.*

Metode
  - Kelengkapan unduhan GFW. Pengunduh meminta event per hari UTC dan mengikuti paginasi (nextOffset, total), sehingga
    pemotongan hanya mungkin bila server membatasi halaman tanpa memberi tahu. Tanda pemotongan yang dicek:
    hari tanpa event, hari tanpa catatan selesai, id ganda, jumlah harian yang sama dengan ukuran halaman,
    dan hari dengan jumlah sangat rendah (robust z < -3,5 terhadap median bergulir 29 hari). Hari rendah yang
    berurutan (z < -2 di sekitar hari yang ditandai) digabung menjadi satu rangkaian; defisitnya adalah selisih
    dengan median bergulir, dinyatakan juga sebagai porsi jumlah event bulan itu.
    Perbandingan total bulanan dengan endpoint statistik GFW butuh permintaan API baru dan tidak dijalankan
    di sini.
  - Tepi jendela: berkas pertama dimulai 1 Jan 2021 00:00 UTC, sedangkan bulan dihitung dalam SGT (UTC+8),
    jadi event yang mulai 1 Jan 2021 00:00-08:00 SGT tidak terunduh.
  - BP Batam. Call dan GT kunjungan kapal penumpang dan barang dibaca dari kalimat ringkasan edisi
    Jan-Sep 2025 dan Jan-Des 2025. Bulan turunan (selisih kumulatif antar-edisi) dibandingkan dengan
    rata-rata bulan langsung tepat sebelum dan sesudahnya.

Pemakaian (dari folder induk scripts/):  python scripts/integrity_checks.py
"""

import re
import subprocess

import numpy as np
import pandas as pd

import config
from common import monthly_files, record_numbers

SUMMARY_EDITIONS = {"2025_jan_sep": "bpbatam_kinerja_2025_jan-sep.pdf",
                    "2025_jan_dec": "bpbatam_kinerja_2025_jan-des.pdf"}
SUMMARY_LINE = re.compile(r"Kunjungan Kapal (Penumpang|Barang) periode\s+Januari-\w+\s+mencapai\s+([\d.,]+)\s+"
                          r"Call\s+dan\s+([\d.,]+)\s+GT")


# ----------------------------------------------------------------------
# KELENGKAPAN UNDUHAN GFW
# ----------------------------------------------------------------------

def daily_counts(files=None):
    """Jumlah event per hari UTC (dari waktu mulai), hari yang tercatat selesai, jumlah id ganda dan total event."""
    files = monthly_files() if files is None else files
    frames, completed = [], set()
    for f in files:
        frames.append(pd.read_csv(f, usecols=["id", "start"]))
        log = f.parent / ".completed_days.txt"
        if log.exists():
            completed.update(ln.strip() for ln in log.read_text(encoding="utf-8").splitlines() if ln.strip())
    ev = pd.concat(frames, ignore_index=True)
    counts = ev["start"].str[:10].value_counts().sort_index()
    return counts, completed, int(ev["id"].duplicated().sum()), len(ev)


def flag_low_days(counts, first, last, window=config.LOW_DAY_WINDOW_DAYS, z=config.LOW_DAY_Z):
    """Deret harian lengkap first..last (hari tanpa event = 0) dengan robust z terhadap median bergulir."""
    days = pd.date_range(first, last, freq="D").strftime("%Y-%m-%d")
    s = counts.reindex(days, fill_value=0).astype(float)
    med = s.rolling(window, center=True, min_periods=window // 2).median()
    mad = (s - med).abs().rolling(window, center=True, min_periods=window // 2).median()
    rz = (s - med) / (1.4826 * mad.replace(0, np.nan))
    return pd.DataFrame({"day": days, "n_events": s.astype(int).to_numpy(), "rolling_median": med.to_numpy(),
                         "robust_z": rz.to_numpy(), "low": (rz < z).to_numpy()})


def low_runs(daily, z_edge=-2.0):
    """Rangkaian hari berurutan dengan robust z < z_edge yang memuat paling sedikit satu hari 'low'.
    Defisit = jumlah (median bergulir - jumlah event) atas hari dalam rangkaian."""
    weak = (daily["robust_z"] < z_edge).to_numpy()
    runs, start = [], None
    for i, w in enumerate(np.append(weak, False)):
        if w and start is None:
            start = i
        elif not w and start is not None:
            seg = daily.iloc[start:i]
            if seg["low"].any():
                runs.append(seg)
            start = None
    month_total = daily.groupby(daily["day"].str[:7])["n_events"].sum()
    rows = []
    for seg in runs:
        deficit = float((seg["rolling_median"] - seg["n_events"]).sum())
        month = seg["day"].iloc[0][:7]
        rows.append({"first_day": seg["day"].iloc[0], "last_day": seg["day"].iloc[-1], "n_days": len(seg),
                     "n_low_days": int(seg["low"].sum()),
                     "mean_shortfall_pct": float(100 * (1 - seg["n_events"].sum() / seg["rolling_median"].sum())),
                     "deficit_events": deficit, "month": month,
                     "deficit_pct_of_month": 100 * deficit / (month_total[month] + deficit)})
    return pd.DataFrame(rows, columns=["first_day", "last_day", "n_days", "n_low_days", "mean_shortfall_pct",
                                       "deficit_events", "month", "deficit_pct_of_month"])


def completeness():
    counts, completed, n_dup, n_events = daily_counts()
    first = f"{config.STUDY_FIRST_MONTH}-01"
    last = pd.Period(config.STUDY_LAST_MONTH, freq="M").end_time.strftime("%Y-%m-%d")
    daily = flag_low_days(counts, first, last)
    daily["completed"] = daily["day"].isin(completed)
    daily.to_csv(config.TABLE_DIR / "integrity_daily_counts.csv", index=False)
    runs = low_runs(daily)
    runs.to_csv(config.TABLE_DIR / "integrity_low_runs.csv", index=False)
    longest = runs.sort_values(["n_days", "deficit_events"]).iloc[-1]
    smallest_page = min(config.GFW_DOWNLOAD_PAGE_LIMITS)
    n = daily["n_events"]
    low = daily[daily["low"]]
    print(f"  {len(daily):,} hari UTC; tanpa event {int((n == 0).sum())}; belum selesai "
          f"{int((~daily['completed']).sum())}; id ganda {n_dup}; maks {n.max():,} per hari; rendah {len(low)}")
    print(runs.round(1).to_string(index=False))
    record_numbers("integrity_checks.py", {
        "integ.n_low_runs": (len(runs), "{:,}"),
        "integ.longest_low_run": (f"{pd.Timestamp(longest['first_day']).day}–{pd.Timestamp(longest['last_day']).day} "
                                  f"{pd.Timestamp(longest['last_day']).strftime('%B %Y')}", "{}"),
        "integ.longest_low_run_days": (int(longest["n_days"]), "{:,}"),
        "integ.longest_low_run_shortfall": (longest["mean_shortfall_pct"], "{:.0f}%"),
        "integ.longest_low_run_deficit": (longest["deficit_events"], "{:,.0f}"),
        "integ.longest_low_run_month_pct": (longest["deficit_pct_of_month"], "{:.1f}%"),
    })
    record_numbers("integrity_checks.py", {
        "integ.n_days_window": (len(daily), "{:,}"),
        "integ.n_days_without_events": (int((n == 0).sum()), "{:,}"),
        "integ.n_days_not_completed": (int((~daily["completed"]).sum()), "{:,}"),
        "integ.n_event_ids_files": (n_events, "{:,}"),
        "integ.n_duplicate_ids": (n_dup, "{:,}"),
        "integ.daily_median": (float(n.median()), "{:,.0f}"),
        "integ.daily_min": (int(n.min()), "{:,}"),
        "integ.daily_max": (int(n.max()), "{:,}"),
        "integ.page_limit_min": (smallest_page, "{:,}"),
        "integ.daily_max_pct_of_page": (100 * n.max() / smallest_page, "{:.0f}%"),
        "integ.n_days_at_page_limit": (int(n.isin(config.GFW_DOWNLOAD_PAGE_LIMITS).sum()), "{:,}"),
        "integ.n_low_days": (len(low), "{:,}"),
        "integ.edge_missing_hours": (8, "{:d} h"),
        "integ.edge_missing_pct_jan2021": (100 * 8 / (24 * 31), "{:.1f}%"),   # 8 dari 744 jam Januari 2021 (SGT)
    })


# ----------------------------------------------------------------------
# BP BATAM
# ----------------------------------------------------------------------

def pdf_text(path):
    """Teks PDF dengan pdftotext -raw, sama seperti extract_bpbatam_tables.py."""
    return subprocess.run(["pdftotext", "-raw", str(path), "-"], capture_output=True).stdout.decode("utf-8", "replace")


def parse_summary(text):
    """{'Penumpang'|'Barang': (call, GT)} dari kalimat ringkasan laporan; pemisah ribuan titik atau koma."""
    digits = lambda s: int(re.sub(r"\D", "", s))
    return {kind: (digits(calls), digits(gt)) for kind, calls, gt in SUMMARY_LINE.findall(text)}


def derived_deviation(bp):
    """Simpangan bulan turunan dari rata-rata bulan langsung tepat sebelum dan sesudahnya (%)."""
    rows = []
    for group, d in bp.groupby("group"):
        d = d.set_index(pd.PeriodIndex(d["month"], freq="M")).sort_index()
        for per, r in d[d["source"] == "derived"].iterrows():
            nb = [per - 1, per + 1]
            direct = [d.loc[p, "calls"] for p in nb if p in d.index and d.loc[p, "source"] == "direct"]
            if len(direct) == 2:
                ref = float(np.mean(direct))
                rows.append({"group": group, "month": str(per), "calls": r["calls"], "neighbour_mean": ref,
                             "deviation_pct": 100 * (r["calls"] / ref - 1)})
    return pd.DataFrame(rows)


def bpbatam_checks():
    summ = {}
    for edition, fname in SUMMARY_EDITIONS.items():
        parsed = parse_summary(pdf_text(config.BPBATAM_PDF_DIR / fname))
        if set(parsed) != {"Penumpang", "Barang"}:
            raise ValueError(f"Kalimat ringkasan tidak lengkap di {fname}: {parsed}")
        summ[edition] = parsed
    rows = [{"edition": e, "ships": k, "calls": c, "gt": g} for e, p in summ.items() for k, (c, g) in p.items()]
    pd.DataFrame(rows).to_csv(config.TABLE_DIR / "integrity_bpbatam_summary.csv", index=False)

    bp = pd.read_csv(config.PROCESSED_DIR / "bpbatam_group_monthly.csv")
    dev = derived_deviation(bp)
    dev.to_csv(config.TABLE_DIR / "integrity_bpbatam_derived.csv", index=False)
    comp = dev[dev["group"].isin(config.BPBATAM_COMPARISONS)]
    pax = dev[dev["group"] == "Batam passenger terminals (all)"].set_index("month")
    print(comp.round(1).to_string(index=False))

    values = {"integ.bpb_gt_identical_pax": ("yes" if summ["2025_jan_sep"]["Penumpang"][1]
                                             == summ["2025_jan_dec"]["Penumpang"][1] else "no", "{}"),
              "integ.bpb_derived_max_abs_dev": (float(comp["deviation_pct"].abs().max()), "{:.0f}%")}
    for edition, parsed in summ.items():
        for kind, key in [("Penumpang", "pax"), ("Barang", "cargo")]:
            values[f"integ.bpb_{key}_calls_{edition}"] = (parsed[kind][0], "{:,}")
            values[f"integ.bpb_{key}_gt_{edition}"] = (parsed[kind][1], "{:,}")
    for month, r in pax.iterrows():
        tag = month.replace("-", "_")
        values[f"integ.bpb_derived_pax_{tag}"] = (float(r["calls"]), "{:,.0f}")
        values[f"integ.bpb_derived_pax_{tag}_ref"] = (r["neighbour_mean"], "{:,.0f}")
        values[f"integ.bpb_derived_pax_{tag}_dev"] = (r["deviation_pct"], "{:+.0f}%")
    record_numbers("integrity_checks.py", values)


def main():
    config.TABLE_DIR.mkdir(parents=True, exist_ok=True)
    completeness()
    bpbatam_checks()


if __name__ == "__main__":
    main()
