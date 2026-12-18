"""
Entri ulang buta tabel BP Batam yang hanya berupa gambar.

Orang selain transkriptor awal mengisi ulang 11 tabel dari gambar/PDF tanpa melihat transkripsi pertama.
Skrip ini (1) membuat templat kosong dengan pengenal baris yang sama, dan (2) setelah templat diisi,
menghitung sel angka yang berbeda dari data/external/bpbatam/transcribed_calls.csv.

Masukan
  data/external/bpbatam/transcribed_calls.csv                     transkripsi pertama (dibantu AI)
  data/external/bpbatam/reentry/transcribed_calls_reentry.csv     entri ulang (diisi manual dari templat)
Keluaran
  data/external/bpbatam/reentry/transcribed_calls_reentry_TEMPLATE.csv   (--make-template)
  outputs/tables/bpbatam_reentry_differences.csv                 satu baris per sel yang berbeda
Kunci numbers.json : bpbatam.reentry_*

Aturan pembandingan
  - Sel angka = 5 kolom nilai x 154 baris; sel yang kosong di kedua berkas tidak dihitung.
  - Berbeda bila nilainya tidak sama, atau hanya salah satu berkas yang kosong.

Pemakaian (dari folder induk scripts/):
  python scripts/compare_bpbatam_reentry.py --make-template
  python scripts/compare_bpbatam_reentry.py
"""

import argparse

import pandas as pd

import config
from common import record_numbers

BP_DIR = config.DATA_DIR / "external" / "bpbatam"
FIRST = BP_DIR / "transcribed_calls.csv"
REENTRY_DIR = BP_DIR / "reentry"
REENTRY = REENTRY_DIR / "transcribed_calls_reentry.csv"
TEMPLATE = REENTRY_DIR / "transcribed_calls_reentry_TEMPLATE.csv"
KEYS = ["source_pdf", "image_file", "table", "row_no", "terminal_name"]
VALUES = ["same_month_last_year", "cum_last_year", "previous_month", "current_month", "cum_current_year"]


def make_template():
    first = pd.read_csv(FIRST)
    REENTRY_DIR.mkdir(parents=True, exist_ok=True)
    first[KEYS].assign(**{c: "" for c in VALUES}).to_csv(TEMPLATE, index=False)
    print(f"  templat: {TEMPLATE} ({len(first)} baris, {len(VALUES)} kolom nilai kosong)")


def compare(first, second):
    """Sel yang berbeda antara dua transkripsi dengan pengenal baris yang sama."""
    m = first.merge(second, on=KEYS, how="outer", suffixes=("_first", "_second"), indicator=True)
    if (m["_merge"] != "both").any():
        raise ValueError(f"Pengenal baris tidak sama: {int((m['_merge'] != 'both').sum())} baris")
    rows, n_cells = [], 0
    for c in VALUES:
        a, b = pd.to_numeric(m[f"{c}_first"], errors="coerce"), pd.to_numeric(m[f"{c}_second"], errors="coerce")
        filled = a.notna() | b.notna()
        n_cells += int(filled.sum())
        diff = filled & ~((a == b) | (a.isna() & b.isna()))
        for i in m.index[diff]:
            rows.append({**m.loc[i, KEYS].to_dict(), "column": c, "first": a[i], "second": b[i]})
    return pd.DataFrame(rows, columns=KEYS + ["column", "first", "second"]), n_cells


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--make-template", action="store_true")
    if ap.parse_args().make_template:
        make_template()
        return
    if not REENTRY.exists():
        print(f"  belum ada entri ulang ({REENTRY.name}); isi dari templat lalu jalankan lagi")
        return
    diff, n_cells = compare(pd.read_csv(FIRST), pd.read_csv(REENTRY))
    diff.to_csv(config.TABLE_DIR / "bpbatam_reentry_differences.csv", index=False)
    print(f"  {len(diff)} dari {n_cells} sel berbeda; tabel dengan selisih: {diff['image_file'].nunique()}")
    record_numbers("compare_bpbatam_reentry.py", {
        "bpbatam.reentry_n_tables": (pd.read_csv(FIRST)["image_file"].nunique(), "{:,}"),
        "bpbatam.reentry_n_cells": (n_cells, "{:,}"),
        "bpbatam.reentry_n_diff": (len(diff), "{:,}"),
        "bpbatam.reentry_pct_diff": (100 * len(diff) / n_cells, "{:.1f}%"),
        "bpbatam.reentry_n_tables_diff": (int(diff["image_file"].nunique()), "{:,}"),
    })


if __name__ == "__main__":
    main()
