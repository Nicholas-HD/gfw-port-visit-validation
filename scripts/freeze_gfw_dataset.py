"""
Bekukan dataset GFW tanpa menyalin data mentah (±345 MB).

Untuk setiap berkas bulanan <YYYY>/<MM>/port_visits.csv dicatat: checksum SHA-256, ukuran, jumlah
baris, rentang waktu mulai event, isi .completed_days.txt, dan waktu berkas terakhir ditulis
(= waktu ekstraksi). Keluaran:
  data/raw/gfw/MANIFEST.csv          satu baris per berkas bulanan
  data/raw/gfw/FREEZE_SUMMARY.json   ringkasan snapshot (poligon, total, jendela ekstraksi)

Pemakaian (dari folder induk scripts/):
  python scripts/freeze_gfw_dataset.py            # buat manifest (menimpa manifest lama)
  python scripts/freeze_gfw_dataset.py --verify   # cek berkas tidak berubah sejak dibekukan
"""

import argparse
import calendar
import hashlib
import json
import platform
import sys
from datetime import datetime, timezone

import pandas as pd

import config
from common import monthly_files, record_numbers

MANIFEST = config.GFW_MANIFEST_DIR / "MANIFEST.csv"
SUMMARY = config.GFW_MANIFEST_DIR / "FREEZE_SUMMARY.json"


def sha256(path, chunk=1 << 20):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for block in iter(lambda: f.read(chunk), b""):
            h.update(block)
    return h.hexdigest()


def utc_iso(ts):
    return ts.strftime("%Y-%m-%dT%H:%M:%SZ")


def describe(path):
    """Satu baris manifest + kolom kunci untuk ringkasan."""
    df = pd.read_csv(path, usecols=["id", "start", "vessel_id", "vessel_ssvid"], low_memory=False)
    start = pd.to_datetime(df["start"], utc=True)
    days_file = path.parent / ".completed_days.txt"
    days = sorted(days_file.read_text(encoding="utf-8").split()) if days_file.exists() else []
    year, month = int(path.parent.parent.name), int(path.parent.name)
    days_in_month = calendar.monthrange(year, month)[1]
    row = {
        "file": path.relative_to(config.GFW_RAW_DIR).as_posix(),
        "bytes": path.stat().st_size,
        "sha256": sha256(path),
        "rows": len(df),
        "first_start_utc": utc_iso(start.min()),
        "last_start_utc": utc_iso(start.max()),
        "completed_days": len(days),
        "days_in_month": days_in_month,
        "last_completed_day": days[-1] if days else "",
        "modified_utc": utc_iso(datetime.fromtimestamp(path.stat().st_mtime, tz=timezone.utc)),
        # Bulan dianggap lengkap bila event terakhir mulai pada hari terakhir bulan itu (UTC)
        "complete_by_last_start": start.max().day == days_in_month,
    }
    return row, df[["id", "vessel_id", "vessel_ssvid"]]


def build():
    files = monthly_files()
    if not files:
        sys.exit(f"Tidak ada berkas di {config.GFW_RAW_DIR}")
    rows, keys = [], []
    for path in files:
        row, k = describe(path)
        rows.append(row)
        keys.append(k)
        flag = "" if row["complete_by_last_start"] else "  <-- event terakhir mulai sebelum akhir bulan"
        print(f"  {row['file']}: {row['rows']:>6,} baris, start terakhir {row['last_start_utc']}{flag}")

    manifest = pd.DataFrame(rows)
    allkeys = pd.concat(keys, ignore_index=True)
    vessel_versions = (pd.read_csv(config.GFW_VESSEL_FILE, usecols=["dataset_version"])["dataset_version"]
                       .value_counts().to_dict())
    summary = {
        "created_utc": utc_iso(datetime.now(timezone.utc)),
        "raw_dir": "<PAPER_A_RAW_ROOT>/output",   # path lokal sengaja tidak dicatat
        "events_dataset": config.GFW_EVENTS_DATASET,
        "events_dataset_note": "alias ':latest' dipakai saat unduh (fetch_portvisit.py, dulu data.py); versi yang di-resolve GFW belum tercatat",
        "vessel_identity_versions": {k: int(v) for k, v in vessel_versions.items()},
        "polygon": config.POLYGON,
        "n_files": len(manifest),
        "total_rows": int(manifest["rows"].sum()),
        "unique_event_ids": int(allkeys["id"].nunique()),
        "duplicate_event_rows": int(allkeys["id"].duplicated().sum()),
        "unique_vessel_ids": int(allkeys["vessel_id"].nunique()),
        "unique_mmsi": int(allkeys["vessel_ssvid"].nunique()),
        "first_start_utc": manifest["first_start_utc"].min(),
        "last_start_utc": manifest["last_start_utc"].max(),
        "extraction_window_utc": [manifest["modified_utc"].min(), manifest["modified_utc"].max()],
        "incomplete_months": manifest.loc[~manifest["complete_by_last_start"], "file"].tolist(),
        "python": platform.python_version(),
        "pandas": pd.__version__,
    }
    config.GFW_MANIFEST_DIR.mkdir(parents=True, exist_ok=True)
    manifest.to_csv(MANIFEST, index=False)
    SUMMARY.write_text(json.dumps(summary, indent=2, ensure_ascii=False), encoding="utf-8")

    first, last = (datetime.strptime(t, "%Y-%m-%dT%H:%M:%SZ") for t in summary["extraction_window_utc"])
    dates = (f"{first.day}–{last.day} {last:%B %Y}" if (first.year, first.month) == (last.year, last.month)
             else f"{first:%d %B %Y} – {last:%d %B %Y}")
    last_start = datetime.strptime(summary["last_start_utc"], "%Y-%m-%dT%H:%M:%SZ")
    record_numbers("freeze_gfw_dataset.py", {
        "data.n_files": (summary["n_files"], "{:,}"),
        "data.n_events_raw": (summary["total_rows"], "{:,}"),
        "data.extraction_dates": (dates, "{}"),
        "data.last_event_start": (f"{last_start.day} {last_start:%B %Y}", "{}"),
    })
    print(f"\n  {summary['n_files']} berkas, {summary['total_rows']:,} baris, "
          f"{summary['unique_vessel_ids']:,} vessel_id, {summary['unique_mmsi']:,} MMSI")
    print(f"  ekstraksi (waktu tulis berkas, UTC): {summary['extraction_window_utc']}")
    print(f"  bulan tidak lengkap: {summary['incomplete_months'] or '-'}")
    print(f"  disimpan: {MANIFEST}\n            {SUMMARY}")


def verify():
    if not MANIFEST.exists():
        sys.exit("Manifest belum ada. Jalankan tanpa --verify terlebih dahulu.")
    frozen = pd.read_csv(MANIFEST).set_index("file")
    current = {p.relative_to(config.GFW_RAW_DIR).as_posix(): p for p in monthly_files()}
    problems = []
    for name in sorted(set(frozen.index) | set(current)):
        if name not in current:
            problems.append(f"hilang  : {name}")
        elif name not in frozen.index:
            problems.append(f"baru    : {name}")
        elif sha256(current[name]) != frozen.loc[name, "sha256"]:
            problems.append(f"berubah : {name}")
    if problems:
        print("\n".join(problems))
        sys.exit(1)
    print(f"  OK: {len(frozen)} berkas sama persis dengan manifest {MANIFEST.name}")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--verify", action="store_true", help="bandingkan berkas sekarang dengan manifest")
    args = parser.parse_args()
    verify() if args.verify else build()
