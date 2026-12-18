"""
Unduh statistik kedatangan kapal MPA Singapore dari data.gov.sg
untuk validasi eksternal event port visit GFW terhadap statistik resmi.

Dataset (semua: kapal > 75 GT, bulanan, Open Data Licence Singapore):
  total   : Vessel Arrivals (>75 GT) Total, Monthly      -> month, number_of_vessels, gross_tonnage
  by_type : Vessel Arrivals (>75 GT) Breakdown, Monthly  -> + vessel_type (Container, Freighter,
            Bulk Carrier, Tanker, Passenger, Barges, Tug, Miscellaneous)
  tanker  : Tanker Arrivals Breakdown, Monthly             -> month, category, number_of_tankers,
            gross_tonnage (mulai 2002-01)

Catatan:
- Bulan terakhir di setiap rilis adalah angka sementara (preliminary); kolom `preliminary` menandainya.
- Satuan gross_tonnage tidak tertulis di halaman dataset. Nilai Jan 1995 (58.978,63 untuk 8.876 kapal)
  hanya masuk akal bila satuannya ribu GT. Skrip mencetak rata-rata GT per kapal sebagai cek.
- data.gov.sg membatasi laju permintaan. Respons 429/5xx dicoba ulang dengan jeda bertahap, dan ada
  jeda antar-dataset. Pesan gagal menampilkan kode HTTP.
- mpa_provenance.json digabung per dataset_id, jadi menjalankan ulang satu dataset tidak menghapus
  catatan dataset lain.

Pemakaian (dari folder induk scripts/; keluaran bawaan: data/external/mpa):
  pip install pandas requests
  python scripts/download_mpa_vessel_arrivals.py --start 2021-01 --end 2026-08
  python scripts/download_mpa_vessel_arrivals.py --datasets by_type tanker     # sebagian saja

  Bila API diblokir jaringan kampus/proxy, unduh CSV lewat tombol "Download CSV" di halaman
  dataset, lalu proses file lokal itu:
  python scripts/download_mpa_vessel_arrivals.py --from-csv total=VesselArrivals75GTTotalMonthly.csv \
      by_type=VesselArrivals75GTBreakdownMonthly.csv
"""

import argparse
import json
import sys
import time
from datetime import date
from pathlib import Path

import pandas as pd
import requests

DATASETS = {
    "total": {
        "id": "d_d48c5a038904f6da3c603cd854b6c191",
        "title": "Vessel Arrivals (>75 GT) Total, Monthly",
        "file": "mpa_vessel_arrivals_total_monthly.csv",
    },
    "by_type": {
        "id": "d_8f264219109e61fffa87ac64dd5a9a65",
        "title": "Vessel Arrivals (>75 GT) Breakdown, Monthly",
        "file": "mpa_vessel_arrivals_by_type_monthly.csv",
    },
    "tanker": {
        "id": "d_c9dcfd8b85990669d1e74dd7ad71eb8b",
        "title": "Tanker Arrivals Breakdown, Monthly",
        "file": "mpa_tanker_arrivals_monthly.csv",
    },
}

API_V1 = "https://api-open.data.gov.sg/v1/public/api/datasets/{dataset_id}/{action}"
API_CKAN = "https://data.gov.sg/api/action/datastore_search"
VIEW_URL = "https://data.gov.sg/datasets/{dataset_id}/view"
DEFAULT_OUT = Path(__file__).resolve().parents[1] / "data" / "external" / "mpa"

RETRY_STATUS = {429, 500, 502, 503, 504}   # dibatasi laju atau galat server sementara
PAUSE_BETWEEN_DATASETS = 10                # detik


def get_with_retry(session: requests.Session, url: str, params=None, attempts: int = 5,
                   base_wait: float = 5) -> requests.Response:
    """GET yang dicoba ulang dengan jeda bertahap (5, 10, 20, ... detik, atau Retry-After) pada 429/5xx."""
    for attempt in range(attempts):
        resp = session.get(url, params=params, timeout=30)
        if resp.status_code not in RETRY_STATUS:
            resp.raise_for_status()
            return resp
        try:
            wait = float(resp.headers.get("Retry-After", ""))
        except ValueError:
            wait = base_wait * 2 ** attempt
        print(f"  HTTP {resp.status_code}; coba lagi dalam {wait:.0f} detik ({attempt + 1}/{attempts})")
        time.sleep(wait)
    resp.raise_for_status()
    return resp


def describe_error(exc: Exception) -> str:
    """Nama galat beserta kode HTTP bila ada."""
    resp = getattr(exc, "response", None)
    return f"{type(exc).__name__}, HTTP {resp.status_code}" if resp is not None else type(exc).__name__


def download_via_poll(dataset_id: str, session: requests.Session, max_wait: int = 90) -> pd.DataFrame:
    """Jalur resmi unduh dataset utuh: initiate-download lalu poll-download sampai URL CSV tersedia."""
    try:
        get_with_retry(session, API_V1.format(dataset_id=dataset_id, action="initiate-download"))
    except requests.RequestException:
        pass  # sebagian dataset bisa langsung di-poll

    deadline = time.time() + max_wait
    while time.time() < deadline:
        resp = get_with_retry(session, API_V1.format(dataset_id=dataset_id, action="poll-download"))
        payload = resp.json()
        url = (payload.get("data") or {}).get("url")
        if payload.get("code") == 0 and url:
            return pd.read_csv(url, dtype=str)
        time.sleep(3)
    raise TimeoutError(f"poll-download untuk {dataset_id} belum memberi URL setelah {max_wait} detik")


def download_via_datastore(dataset_id: str, session: requests.Session, page_size: int = 1000) -> pd.DataFrame:
    """Cadangan: ambil seluruh baris lewat datastore_search dengan paging."""
    rows, offset = [], 0
    while True:
        resp = get_with_retry(session, API_CKAN,
                              params={"resource_id": dataset_id, "limit": page_size, "offset": offset})
        result = resp.json()["result"]
        records = result.get("records", [])
        rows.extend(records)
        offset += page_size
        if not records or offset >= int(result.get("total", 0)):
            break
        time.sleep(1.5)  # hormati rate limit data.gov.sg
    return pd.DataFrame(rows).drop(columns=["_id"], errors="ignore").astype(str)


def type_column(df: pd.DataFrame):
    """Kolom jenis: vessel_type (by_type) atau category (tanker); None untuk total."""
    return next((c for c in ("vessel_type", "category") if c in df.columns), None)


def tidy(df: pd.DataFrame) -> pd.DataFrame:
    df = df.copy()
    df.columns = [c.strip().lower().replace(" ", "_") for c in df.columns]
    df["month"] = pd.to_datetime(df["month"].str.strip(), format="%Y-%m")
    for col in df.columns:   # number_of_vessels / number_of_tankers / gross_tonnage
        if col.startswith("number_of_") or col == "gross_tonnage":
            df[col] = pd.to_numeric(df[col].str.replace(",", "", regex=False), errors="coerce")
    type_col = type_column(df)
    if type_col:
        df[type_col] = df[type_col].str.strip()
    df["preliminary"] = df["month"] == df["month"].max()  # bulan terbaru = angka sementara
    sort_cols = ["month", type_col] if type_col else ["month"]
    return df.sort_values(sort_cols).reset_index(drop=True)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--start", default="2021-01", help="bulan awal YYYY-MM (default 2021-01)")
    parser.add_argument("--end", default="2026-08", help="bulan akhir YYYY-MM (default 2026-08)")
    parser.add_argument("--out", default=str(DEFAULT_OUT), help="folder keluaran (default data/external/mpa)")
    parser.add_argument("--datasets", nargs="+", default=list(DATASETS), choices=list(DATASETS))
    parser.add_argument("--from-csv", nargs="+", metavar="KEY=PATH", default=[],
                        help="proses CSV yang diunduh manual, mis. total=VesselArrivals75GTTotalMonthly.csv")
    args = parser.parse_args()

    local_files = {}
    for item in args.from_csv:
        key, _, path = item.partition("=")
        if key not in DATASETS or not path:
            parser.error(f"--from-csv butuh format KEY=PATH dengan KEY salah satu dari {list(DATASETS)}")
        local_files[key] = Path(path)
    if local_files:
        args.datasets = list(local_files)

    out_dir = Path(args.out)
    out_dir.mkdir(parents=True, exist_ok=True)
    start, end = pd.Timestamp(f"{args.start}-01"), pd.Timestamp(f"{args.end}-01")
    session = requests.Session()
    session.headers["User-Agent"] = "paper-a-gfw-validation/1.0"
    provenance = []

    for i, key in enumerate(args.datasets):
        meta = DATASETS[key]
        print(f"\n[{key}] {meta['title']} ({meta['id']})")
        if key in local_files:
            raw = pd.read_csv(local_files[key], dtype=str)
            route = f"local CSV ({local_files[key].name})"
        else:
            if i > 0:
                time.sleep(PAUSE_BETWEEN_DATASETS)   # beri jeda supaya tidak dibatasi laju
            try:
                raw = download_via_poll(meta["id"], session)
                route = "poll-download"
            except Exception as exc:  # jatuh ke jalur cadangan
                print(f"  poll-download gagal ({describe_error(exc)}); mencoba datastore_search ...")
                try:
                    raw = download_via_datastore(meta["id"], session)
                    route = "datastore_search"
                except requests.RequestException as exc2:
                    print(f"  datastore_search juga gagal ({describe_error(exc2)}).")
                    print(f"  Unduh manual lewat tombol 'Download CSV' di {VIEW_URL.format(dataset_id=meta['id'])}")
                    print(f"  lalu jalankan ulang dengan: --from-csv {key}=<nama_file.csv>")
                    continue

        df = tidy(raw)
        latest = df["month"].max()
        subset = df[(df["month"] >= start) & (df["month"] <= end)]
        path = out_dir / meta["file"]
        subset.assign(month=subset["month"].dt.strftime("%Y-%m")).to_csv(path, index=False)

        print(f"  jalur unduh     : {route}")
        print(f"  cakupan rilis   : {df['month'].min():%Y-%m} s.d. {latest:%Y-%m} (bulan terakhir = sementara)")
        print(f"  disimpan        : {path} ({len(subset)} baris, {args.start} s.d. {args.end})")
        if key == "total" and not subset.empty:
            last = subset.iloc[-1]
            print(f"  cek satuan GT   : {last['gross_tonnage'] / last['number_of_vessels']:.2f} per kapal "
                  f"pada {last['month']:%Y-%m} (angka 1-100 => satuan kemungkinan ribu GT)")
        type_col = type_column(df)
        if type_col:
            print(f"  kategori        : {', '.join(sorted(subset[type_col].dropna().unique()))}")

        provenance.append({
            "dataset": meta["title"],
            "dataset_id": meta["id"],
            "url": VIEW_URL.format(dataset_id=meta["id"]),
            "publisher": "Maritime and Port Authority of Singapore (MPA)",
            "licence": "Singapore Open Data Licence",
            "release_coverage": f"{df['month'].min():%Y-%m} to {latest:%Y-%m}",
            "retrieved": date.today().isoformat(),
            "route": route,
        })

    # Gabung dengan catatan lama per dataset_id, supaya run parsial tidak menghapus dataset lain
    prov_path = out_dir / "mpa_provenance.json"
    merged = {p["dataset_id"]: p for p in
              (json.loads(prov_path.read_text(encoding="utf-8")) if prov_path.exists() else [])}
    merged.update({p["dataset_id"]: p for p in provenance})
    order = [m["id"] for m in DATASETS.values()]
    records = sorted(merged.values(), key=lambda p: order.index(p["dataset_id"]) if p["dataset_id"] in order else 99)
    prov_path.write_text(json.dumps(records, indent=2, ensure_ascii=False), encoding="utf-8")
    print(f"\nCatatan provenans (untuk Data Availability): {prov_path}")
    return 0


if __name__ == "__main__":
    sys.exit(main())