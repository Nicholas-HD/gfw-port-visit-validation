"""
Tabel 3 dan 5 Laporan Kinerja BP Batam (kunjungan kapal barang dan penumpang, satuan call) ->
seri bulanan per kelompok terminal untuk validasi tingkat terminal (RQ1 sekunder).

Masukan
  data/external/bpbatam/pdf/bpbatam_<jenis>_<YYYY>_jan[-<bulan>].pdf   (nama berkas = periode laporan)
  data/external/bpbatam/transcribed_calls.csv   transkripsi (dibantu AI) tabel yang hanya berupa gambar
                                                (gambar diambil dengan extract_bpbatam_images.py)
Keluaran
  data/processed/bpbatam_terminal_raw.csv     semua nilai (sumber: teks PDF atau transkripsi)
  data/processed/bpbatam_group_monthly.csv    month, group, table, calls, source, n_sources, spread
  data/processed/bpbatam_extraction_check.csv pemeriksaan total dan identitas antar-laporan

Cara kerja
  - Teks diambil dengan `pdftotext -raw` (poppler). Blok tabel call diterima bila >= 8 baris dan total
    kumulatifnya < 150.000 (tabel GT, penumpang, dan TEU jauh lebih besar), lalu dicocokkan dengan
    kalimat "mencapai X Call" di laporan.
  - Kolom tiap laporan periode Jan..m tahun Y: (b) bulan m tahun Y-1, (c) kumulatif Jan..m tahun Y-1,
    (d) bulan sebelumnya, (e) bulan m tahun Y, (f) kumulatif Jan..m tahun Y.
  - Baris diurai dari kanan (tiga persentase, lalu lima atau tiga angka), sehingga nama terminal
    yang mengandung angka ("Sektor 3,4,5") tetap utuh.
  - Rekonstruksi bulanan dilakukan per KELOMPOK terminal (config.BPBATAM_GROUPS), bukan per baris,
    karena definisi baris berubah antar-edisi (Terminal Peti Kemas Batu Ampar dipisah sejak Jun 2026).
    Nilai bulanan langsung diambil dari laporan terbaru; bulan lain diturunkan dari selisih kumulatif.

Pemakaian (dari folder induk scripts/):  python scripts/extract_bpbatam_tables.py
"""

import re
import subprocess
import sys

import pandas as pd

import config
from common import record_numbers

MONTHS = {"jan": 1, "feb": 2, "mar": 3, "apr": 4, "mei": 5, "jun": 6, "jul": 7, "ags": 8, "agu": 8,
          "sep": 9, "okt": 10, "nov": 11, "des": 12}
COLUMN_KINDS = ["same_month_last_year", "cum_last_year", "previous_month", "current_month", "cum_current_year"]
TRANSCRIBED = config.DATA_DIR / "external" / "bpbatam" / "transcribed_calls.csv"

# Kunci terminal stabil (nama di laporan berubah antar-edisi); aturan dicek berurutan.
TERMINAL_RULES = [
    (r"Penumpang Internasional Batam Cent", "batam_centre_intl"),
    (r"Internasional Sekupang", "sekupang_intl"),
    (r"Domestik Sekupang", "sekupang_dom"),
    (r"Telaga Punggur", "telaga_punggur"),
    (r"Harbour Bay", "harbour_bay"),
    (r"Nongsa \(Ferry\)", "nongsa_ferry"),
    (r"Nongsa \(Yacht\)", "nongsa_yacht"),
    (r"Teluk Senimba", "teluk_senimba"),
    (r"Gold Coast", "gold_coast"),
    (r"\(PELNI\)", "pelni"),
    (r"Tritunas.*\(Ferry\)", "tritunas_ferry"),
    (r"Tritunas.*\(Yacht\)", "tritunas_yacht"),
    (r"Peti Kemas Batu Ampar", "tpk_batu_ampar"),
    (r"^Terminal Umum Batu Ampar$", "batu_ampar_umum"),
    (r"Magcobar", "magcobar"),
    (r"^Terminal Umum Sekupang$", "sekupang_umum"),
    (r"Roro Sekupang", "roro_sekupang"),
    (r"Sekupang Sektor 1", "kim_sekupang_1_6"),
    (r"Sekupang Sektor 2", "kim_sekupang_2"),
    (r"Sekupang Sektor 3", "kim_sekupang_3_5"),
    (r"Nongsa - Batam Cent", "kim_nongsa_batam_center"),
    (r"Curah Cair Kabil", "curah_cair_kabil"),
    (r"Citra Nusa Kabil", "citra_nusa_kabil"),
    (r"Maritim Kabil", "kim_kabil"),
    (r"Rempang Galang", "rempang_galang"),
    (r"Wilayah Kerja Perairan", "perairan"),
    (r"Mar?ti?tim Batu Ampar", "kim_batu_ampar"),
    (r"Bintang Sembilan", "bintang_99"),
]


def terminal_key(name):
    for pattern, key in TERMINAL_RULES:
        if re.search(pattern, name):
            return key
    return "other:" + re.sub(r"\W+", "_", name.lower()).strip("_")


def report_period(name):
    """bpbatam_kinerja_2025_jan-sep.pdf -> (2025, 9); ..._2026_jan.pdf -> (2026, 1)."""
    m = re.search(r"_(\d{4})_jan(?:-([a-z]+))?\.pdf$", name)
    if not m:
        raise ValueError(f"Nama berkas tidak sesuai pola: {name}")
    return int(m.group(1)), (MONTHS[m.group(2)[:3]] if m.group(2) else 1)


def month_add(year, month, delta):
    idx = year * 12 + (month - 1) + delta
    return idx // 12, idx % 12 + 1


def periods_for(year, m):
    """Periode untuk kolom b..f laporan Jan..m tahun Y."""
    return [f"{year - 1}-{m:02d}", f"{year - 1}-01..{year - 1}-{m:02d}",
            "{}-{:02d}".format(*month_add(year, m, -1)), f"{year}-{m:02d}", f"{year}-01..{year}-{m:02d}"]


# ----------------------------------------------------------------------
# TEKS PDF
# ----------------------------------------------------------------------

def is_count(tok):
    return re.fullmatch(r"\d{1,3}(,\d{3})*|\d+|-", tok) is not None


def parse_row(line):
    """'<no> <nama> b c d e f g% h% i%' -> (no, nama, [b..f]); terminal baru: (no, nama, [None, None, d, e, f])."""
    toks = line.split()
    if len(toks) < 4 or not toks[0].isdigit():
        return None
    i, n_pct = len(toks), 0
    while i > 1 and re.fullmatch(r"-?\d+%|NAIK|TURUN", toks[i - 1]) and n_pct < 3:
        i -= 1
        n_pct += 1
    want = 5 if n_pct == 3 else 3
    counts = []
    while i > 1 and len(counts) < want and is_count(toks[i - 1]):
        counts.insert(0, toks[i - 1])
        i -= 1
    if len(counts) != want or i < 2:
        return None
    name = " ".join(toks[1:i])
    if not re.search(r"[A-Za-z]", name):
        return None
    values = [None if c == "-" else int(c.replace(",", "")) for c in counts]
    return int(toks[0]), name, ([None, None] + values if want == 3 else values)


def parse_total(line):
    toks = line.split()
    nums = [t for t in toks if re.fullmatch(r"\d{1,3}(,\d{3})+|\d+", t)]
    if len(nums) >= 3 and all(is_count(t) or re.fullmatch(r"-?\d+%|NAIK|TURUN|Total", t) for t in toks):
        return [int(n.replace(",", "")) for n in nums]
    return None


def blocks_from_text(text):
    """Kelompokkan baris tabel berurutan (nomor 1, 2, 3, ...) beserta baris total sesudahnya."""
    blocks, current = [], []
    for line in text.splitlines():
        row = parse_row(line)
        if row and (not current and row[0] == 1 or current and row[0] == current[-1][0] + 1):
            current.append(row)
            continue
        if current:
            blocks.append((current, parse_total(line)))
            current = []
            if row and row[0] == 1:
                current.append(row)
    if current:
        blocks.append((current, None))
    return blocks


def extract_text_tables(path):
    year, m = report_period(path.name)
    text = subprocess.run(["pdftotext", "-raw", str(path), "-"], capture_output=True).stdout.decode("utf-8", "replace")
    narrative = {int(x.replace(".", "")) for x in re.findall(r"mencapai\s+([\d.]+)\s+Call", text)}
    found, rows, checks = set(), [], []
    for block, total in blocks_from_text(text):
        names = " ".join(r[1] for r in block)
        kind = ("passenger" if "Penumpang" in names else
                "cargo" if re.search(r"Magcobar|Wilayah Kerja|Kabil", names) else None)
        f_sum = sum(r[2][4] or 0 for r in block)
        if kind is None or kind in found or len(block) < 8 or f_sum >= 150_000:
            continue   # bukan tabel call (GT, penumpang, TEU) atau sudah ditemukan
        found.add(kind)
        table = f"{kind}_calls"
        checks.append({"source_pdf": path.name, "table": table, "source_kind": "text", "check": "block total",
                       "expected": total[-1] if total else None, "observed": f_sum,
                       "ok": bool(total and total[-1] == f_sum),
                       "note": "total kumulatif juga tertulis di narasi" if f_sum in narrative else "tidak ada di narasi"})
        for no, name, values in block:
            rows += [{"source_pdf": path.name, "source_kind": "text", "report_year": year, "report_month": m,
                      "table": table, "row_no": no, "terminal_name": name, "terminal_key": terminal_key(name),
                      "column_kind": kind_col, "period": period, "value": value}
                     for kind_col, period, value in zip(COLUMN_KINDS, periods_for(year, m), values) if value is not None]
    return rows, checks


# ----------------------------------------------------------------------
# TRANSKRIPSI
# ----------------------------------------------------------------------

def transcribed_rows():
    if not TRANSCRIBED.exists():
        return pd.DataFrame(), []
    t = pd.read_csv(TRANSCRIBED, dtype={"row_no": str})
    rows, checks = [], []
    for (pdf, table), g in t.groupby(["source_pdf", "table"]):
        year, m = report_period(pdf)
        body, total = g[g["row_no"] != "total"], g[g["row_no"] == "total"]
        for col in COLUMN_KINDS:
            if total.empty or pd.isna(total[col].iloc[0]):
                continue
            s = int(body[col].fillna(0).sum())
            checks.append({"source_pdf": pdf, "table": table, "source_kind": "transcribed",
                           "check": f"sum rows = total row ({col})", "expected": int(total[col].iloc[0]),
                           "observed": s, "ok": s == int(total[col].iloc[0]), "note": ""})
        for _, r in body.iterrows():
            for col, period in zip(COLUMN_KINDS, periods_for(year, m)):
                if pd.notna(r[col]):
                    rows.append({"source_pdf": pdf, "source_kind": "transcribed", "report_year": year,
                                 "report_month": m, "table": table, "row_no": int(r["row_no"]),
                                 "terminal_name": r["terminal_name"], "terminal_key": terminal_key(r["terminal_name"]),
                                 "column_kind": col, "period": period, "value": int(r[col])})
    return pd.DataFrame(rows), checks


# ----------------------------------------------------------------------
# PEMERIKSAAN ANTAR-LAPORAN DAN REKONSTRUKSI BULANAN
# ----------------------------------------------------------------------

TPK_SPLIT = {"batu_ampar_umum", "tpk_batu_ampar"}   # definisi berubah di edisi Jan-Jun 2026


def cross_report_checks(raw):
    """
    Revisi BP Batam antar-edisi, per terminal:
      (1) bulan yang sama tercatat berbeda di dua laporan;
      (2) identitas kumulatif: kumulatif(b) - kumulatif(a) harus sama dengan jumlah bulan a+1..b.
    'expected' = nilai laporan terbaru atau jumlah bulanan; 'observed' = nilai pembanding.
    """
    raw = raw.assign(rank=raw["report_year"] * 12 + raw["report_month"])
    direct = raw[~raw["period"].str.contains(r"\.\.")]
    cum = raw[raw["period"].str.contains(r"\.\.")]
    out = []
    for (table, key), g in direct.groupby(["table", "terminal_key"]):
        note_split = " (pemisahan Terminal Peti Kemas Batu Ampar)" if key in TPK_SPLIT else ""
        latest = {}
        for period, p in g.groupby("period"):
            p = p.sort_values("rank")
            latest[period] = int(p["value"].iloc[-1])
            if p["value"].nunique() > 1:
                out.append({"source_pdf": "; ".join(p["source_pdf"]), "table": table, "source_kind": "cross-report",
                            "check": f"{key} {period}", "expected": latest[period], "observed": int(p["value"].iloc[0]),
                            "ok": False, "note": "bulan sama, nilai beda antar-laporan" + note_split})
        c = cum[(cum["table"] == table) & (cum["terminal_key"] == key)].sort_values("rank")
        totals = {}
        for period, p in c.groupby("period"):
            totals[(int(period[:4]), int(period[-2:]))] = (int(p["value"].iloc[-1]), p["source_pdf"].iloc[-1])
        for (y, b) in sorted(totals):
            a = max([u for (yy, u) in totals if yy == y and u < b] + [0])
            months = [f"{y}-{k:02d}" for k in range(a + 1, b + 1)]
            if all(m in latest for m in months):
                expected = sum(latest[m] for m in months)
                observed = totals[(y, b)][0] - (totals[(y, a)][0] if a else 0)
                if expected != observed:
                    out.append({"source_pdf": totals[(y, b)][1], "table": table, "source_kind": "cumulative identity",
                                "check": f"{key} {y} bulan {a + 1}-{b}", "expected": expected, "observed": observed,
                                "ok": False, "note": "selisih kumulatif != jumlah bulanan" + note_split})
    return out


def group_monthly(raw):
    """Seri bulanan per kelompok terminal: langsung dari laporan terbaru, sisanya dari selisih kumulatif."""
    out = []
    specs = {**config.BPBATAM_GROUPS, **config.BPBATAM_COMPARISONS}
    for group, spec in specs.items():
        in_table = raw["table"] == spec["table"]
        g = raw[in_table & (raw["terminal_key"].isin(spec["keys"]) if spec["keys"] else in_table)]
        # jumlah kunci kelompok per laporan dan kolom -> definisi kelompok konsisten di tiap edisi
        per_report = (g.groupby(["source_pdf", "report_year", "report_month", "column_kind", "period"])["value"]
                      .sum().reset_index())
        per_report["rank"] = per_report["report_year"] * 12 + per_report["report_month"]
        monthly = {}
        direct = per_report[~per_report["period"].str.contains(r"\.\.")]
        for period, d in direct.groupby("period"):
            latest = d.sort_values("rank").iloc[-1]
            monthly[period] = {"calls": float(latest["value"]), "source": "direct", "n_sources": len(d),
                               "spread": float(d["value"].max() - d["value"].min())}
        cum = per_report[per_report["period"].str.contains(r"\.\.")].copy()
        cum["year"] = cum["period"].str[:4].astype(int)
        cum["upto"] = cum["period"].str[-2:].astype(int)
        totals = {(y, u): float(c.sort_values("rank")["value"].iloc[-1]) for (y, u), c in cum.groupby(["year", "upto"])}
        changed = True
        while changed:   # turunkan bulan yang hilang dari selisih kumulatif
            changed = False
            for (y, b) in sorted(totals):
                lowers = [u for (yy, u) in totals if yy == y and u < b] + [0]
                a = max(lowers)
                months = [f"{y}-{k:02d}" for k in range(a + 1, b + 1)]
                missing = [p for p in months if p not in monthly]
                if len(missing) == 1:
                    base = totals[(y, a)] if a else 0.0
                    value = totals[(y, b)] - base - sum(monthly[p]["calls"] for p in months if p in monthly)
                    if value >= 0:
                        monthly[missing[0]] = {"calls": value, "source": "derived", "n_sources": 1, "spread": 0.0}
                        changed = True
        out += [{"month": p, "group": group, "table": spec["table"], **v} for p, v in monthly.items()]
    return pd.DataFrame(out).sort_values(["group", "month"]).reset_index(drop=True)


def main():
    pdfs = sorted(config.BPBATAM_PDF_DIR.glob("*.pdf"))
    if not pdfs:
        sys.exit(f"Tidak ada PDF di {config.BPBATAM_PDF_DIR}")
    rows, checks = [], []
    for pdf in pdfs:
        r, c = extract_text_tables(pdf)
        rows += r
        checks += c
    trans, trans_checks = transcribed_rows()
    raw = pd.concat([pd.DataFrame(rows), trans], ignore_index=True)
    checks += trans_checks + cross_report_checks(raw)
    check = pd.DataFrame(checks)
    monthly = group_monthly(raw)

    config.PROCESSED_DIR.mkdir(parents=True, exist_ok=True)
    raw.to_csv(config.PROCESSED_DIR / "bpbatam_terminal_raw.csv", index=False)
    monthly.to_csv(config.PROCESSED_DIR / "bpbatam_group_monthly.csv", index=False)
    check.to_csv(config.PROCESSED_DIR / "bpbatam_extraction_check.csv", index=False)

    per_source = raw.groupby(["source_pdf", "source_kind", "table"]).size().unstack("table", fill_value=0)
    print(per_source.to_string())
    print(f"\nPemeriksaan: {len(check)} | gagal: {int((~check['ok'].astype(bool)).sum())}")
    print(check[~check["ok"].astype(bool)].to_string(index=False))
    months = sorted(monthly["month"].unique())
    print(f"\nBulan per kelompok: {monthly.groupby('group').size().to_dict()}")
    print(f"Rentang: {months[0]} .. {months[-1]} | turunan: {int((monthly['source'] == 'derived').sum())} baris")

    n_terminal_months = int(len(monthly))
    rev = check[check["source_kind"].isin(["cross-report", "cumulative identity"])
                & ~check["note"].str.contains("Peti Kemas")]
    rev_abs = (rev["expected"] - rev["observed"]).abs()
    record_numbers("extract_bpbatam_tables.py", {
        "bpbatam.n_revision_flags": (len(rev), "{:,}"),
        "bpbatam.revision_median_abs": (float(rev_abs.median()) if len(rev) else 0.0, "{:.0f}"),
        "bpbatam.revision_max_abs": (float(rev_abs.max()) if len(rev) else 0.0, "{:.0f}"),
        "bpbatam.n_reports": (len(pdfs), "{:,}"),
        "bpbatam.n_tables_text": (int((check["source_kind"] == "text").sum()), "{:,}"),
        "bpbatam.n_tables_transcribed": (int(raw.loc[raw["source_kind"] == "transcribed", ["source_pdf", "table"]]
                                             .drop_duplicates().shape[0]), "{:,}"),
        "bpbatam.n_months": (len(months), "{:,}"),
        "bpbatam.first_month": (pd.Period(months[0]).strftime("%B %Y"), "{}"),
        "bpbatam.last_month": (pd.Period(months[-1]).strftime("%B %Y"), "{}"),
        "bpbatam.n_direct_months": (int(monthly.loc[monthly["source"] == "direct", "month"].nunique()), "{:,}"),
        "rq1b.n_comparisons": (len(config.BPBATAM_COMPARISONS), "{:,}"),
        "rq1b.n_terminal_months_reported": (n_terminal_months, "{:,}"),
    })


if __name__ == "__main__":
    main()
