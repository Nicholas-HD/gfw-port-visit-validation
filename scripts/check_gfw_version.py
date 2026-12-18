"""
Cek versi dataset GFW dari snapshot Agustus 2026.

Snapshot 22-23 Agu 2026 diunduh dengan alias public-global-port-visits-events:latest, dan GFW merilis versi 5
pada 21 Okt 2026. Skrip ini mengunduh beberapa hari (config.GFW_VERSION_CHECK_DAYS) dengan versi EKSPLISIT
(config.GFW_VERSION_CHECK_DATASETS: v5.0, v4.0, v3.1, v3.0), memakai permintaan yang sama dengan pengunduh snapshot:
POST /v3/events, poligon studi, startDate = hari itu, endDate = hari berikutnya, dan hanya event yang mulai pada
hari itu (UTC) yang disimpan. Lalu id dan isi event dibandingkan dengan berkas beku. Versi snapshot adalah versi
yang id dan isinya identik pada semua hari.

Skrip ini tidak menyentuh <RAW_ROOT>/output (data beku). fetch_gfw_port_visits.py memakai fungsi unduh di sini.

Keluaran
  <RAW_ROOT>/output_v5/<YYYY>/<MM>/<hari>_port_visits.csv     event v5.0 (kolom CSV_FIELDS)
  <RAW_ROOT>/output_v5/_raw_json/<hari>.json                  respons API mentah per halaman (termasuk metadata)
  <RAW_ROOT>/output_v5/pembanding_<versi>/...                 sama, untuk versi pembanding (:v4.0, :v3.1, :v3.0)
  <RAW_ROOT>/output_v5/_provenance.json, README_CEK_VERSI.txt
  data/raw/gfw_versi_cek/MANIFEST.csv                         SHA-256 berkas unduhan di atas
  outputs/tables/gfw_version_check.csv                        per hari x versi: jumlah event, id sama, isi sama
Kunci numbers.json : gfwver.*
Berkas yang sudah ada tidak ditimpa kecuali dengan --force.

Token: variabel lingkungan GFW_API_TOKEN.
Pemakaian (PowerShell, dari folder induk scripts/):
  python scripts\\check_gfw_version.py --dry-run       # tampilkan rencana permintaan, tanpa internet
  $env:GFW_API_TOKEN = "<token>"
  python scripts\\check_gfw_version.py                 # unduh lalu bandingkan
  python scripts\\check_gfw_version.py --compare-only  # bandingkan berkas yang sudah diunduh
"""

import argparse
import csv
import hashlib
import json
import os
import sys
import time
from datetime import date, datetime, timedelta, timezone

import pandas as pd
import requests

import config
from common import record_numbers

BASE_URL = "https://gateway.api.globalfishingwatch.org/v3/events"
DATASET = "public-global-port-visits-events:{version}"
PAGE_LIMIT = 5_000                       # jauh di atas jumlah event harian (maks. 1.052)
TIMEOUT, RETRIES = 220, 3
POLYGON = {"type": "Polygon", "coordinates": [[
    [config.POLYGON["lon_min"], config.POLYGON["lat_min"]], [config.POLYGON["lon_max"], config.POLYGON["lat_min"]],
    [config.POLYGON["lon_max"], config.POLYGON["lat_max"]], [config.POLYGON["lon_min"], config.POLYGON["lat_max"]],
    [config.POLYGON["lon_min"], config.POLYGON["lat_min"]]]]}
# kolom dan urutannya sama dengan berkas bulanan snapshot
CSV_FIELDS = ["id", "type", "start", "end", "lat", "lon", "eez", "rfmo", "fao", "majorFao", "mpa", "highSeas",
              "startDistanceFromShoreKm", "endDistanceFromShoreKm", "startDistanceFromPortKm", "endDistanceFromPortKm",
              "vessel_id", "vessel_name", "vessel_ssvid", "visitId", "confidence", "durationHrs"]
for _p in ("startAnchorage", "intermediateAnchorage", "endAnchorage"):
    CSV_FIELDS += [f"{_p}_{f}" for f in ("id", "name", "flag", "lat", "lon", "atDock", "topDestination")]
COMPARE_FIELDS = ["start", "end", "confidence", "durationHrs", "vessel_id", "vessel_ssvid", "lat", "lon",
                  "startAnchorage_id", "intermediateAnchorage_id", "endAnchorage_id",
                  "startAnchorage_atDock", "endAnchorage_atDock"]


class DatasetUnavailable(Exception):
    """Server menolak dataset (versi tidak dilayani)."""


# ----------------------------------------------------------------------
# UNDUH
# ----------------------------------------------------------------------

def request_body(version, day):
    nxt = (date.fromisoformat(day) + timedelta(days=1)).isoformat()
    return {"datasets": [DATASET.format(version=version)], "startDate": day, "endDate": nxt, "geometry": POLYGON}


def post(token, params, body):
    headers = {"Authorization": f"Bearer {token}", "Content-Type": "application/json"}
    for attempt in range(1, RETRIES + 1):
        try:
            return requests.post(BASE_URL, headers=headers, params=params, json=body, timeout=TIMEOUT)
        except (requests.exceptions.Timeout, requests.exceptions.ConnectionError):
            if attempt == RETRIES:
                raise
            time.sleep(5 * attempt)


def fetch_day(token, version, day):
    """Semua halaman untuk satu hari. Mengembalikan (daftar payload halaman, semua entry)."""
    body, pages, entries, offset = request_body(version, day), [], [], 0
    while True:
        resp = post(token, {"offset": offset, "limit": PAGE_LIMIT}, body)
        if resp.status_code == 401:
            raise SystemExit("Token ditolak (HTTP 401). Periksa GFW_API_TOKEN.")
        if resp.status_code in (400, 404, 422):
            raise DatasetUnavailable(f"{DATASET.format(version=version)}: HTTP {resp.status_code} {resp.text[:300]}")
        resp.raise_for_status()
        payload = resp.json()
        pages.append(payload)
        batch = payload.get("entries", [])
        entries.extend(batch)
        total, nxt = payload.get("total", len(entries)), payload.get("nextOffset")
        if not batch or nxt is None or len(entries) >= total:
            return pages, entries
        offset = nxt
        time.sleep(0.2)


def keep_day(entries, day):
    """Hanya event yang mulai pada hari yang diminta (UTC), sama dengan pengunduh snapshot."""
    return [e for e in entries if (e.get("start") or "")[:10] == day]


def _anchorage(prefix, a):
    a = a or {}
    return {f"{prefix}_{f}": a.get(f) for f in ("id", "name", "flag", "lat", "lon", "atDock", "topDestination")}


def _regions(values):
    return ";".join(sorted(set(values or [])))


def flatten_event(e):
    """Satu entry JSON -> satu baris CSV, dengan format yang sama seperti berkas snapshot."""
    regions, pos = e.get("regions") or {}, e.get("position") or {}
    dist, vessel, pv = e.get("distances") or {}, e.get("vessel") or {}, e.get("port_visit") or {}
    row = {"id": e.get("id"), "type": e.get("type"), "start": e.get("start"), "end": e.get("end"),
           "lat": pos.get("lat"), "lon": pos.get("lon"),
           **{k: _regions(regions.get(k)) for k in ("eez", "rfmo", "fao", "majorFao", "mpa", "highSeas")},
           **{k: dist.get(k) for k in ("startDistanceFromShoreKm", "endDistanceFromShoreKm",
                                       "startDistanceFromPortKm", "endDistanceFromPortKm")},
           "vessel_id": vessel.get("id"), "vessel_name": vessel.get("name"), "vessel_ssvid": vessel.get("ssvid"),
           "visitId": pv.get("visitId"), "confidence": pv.get("confidence"), "durationHrs": pv.get("durationHrs")}
    for prefix in ("startAnchorage", "intermediateAnchorage", "endAnchorage"):
        row.update(_anchorage(prefix, pv.get(prefix)))
    return row


def out_dir(version):
    sub = config.GFW_VERSION_CHECK_DATASETS[version]
    return config.GFW_VERSION_CHECK_DIR / sub if sub else config.GFW_VERSION_CHECK_DIR


def day_csv(version, day):
    return out_dir(version) / day[:4] / day[5:7] / f"{day}_port_visits.csv"


def day_json(version, day):
    return out_dir(version) / "_raw_json" / f"{day}.json"


def save_day(version, day, pages, kept):
    for path in (day_csv(version, day), day_json(version, day)):
        path.parent.mkdir(parents=True, exist_ok=True)
    with open(day_csv(version, day), "w", encoding="utf-8", newline="") as f:
        w = csv.DictWriter(f, fieldnames=CSV_FIELDS)
        w.writeheader()
        w.writerows(flatten_event(e) for e in kept)
    day_json(version, day).write_text(json.dumps(pages, ensure_ascii=False), encoding="utf-8")


# ----------------------------------------------------------------------
# BANDINGKAN
# ----------------------------------------------------------------------

def frozen_day(day):
    """Event beku yang mulai pada hari itu (UTC), sebagai teks agar format angka dibandingkan apa adanya."""
    f = config.GFW_RAW_DIR / day[:4] / day[5:7] / "port_visits.csv"
    df = pd.read_csv(f, dtype=str, keep_default_na=False)
    return df[df["start"].str[:10] == day]


def compare(frozen, api):
    """Jumlah id yang sama dan, untuk id yang sama, jumlah event yang isinya identik pada COMPARE_FIELDS."""
    a, b = frozen.set_index("id"), api.set_index("id")
    common = a.index.intersection(b.index)
    same = (a.loc[common, COMPARE_FIELDS] == b.loc[common, COMPARE_FIELDS]).all(axis=1)
    return {"n_frozen": len(a), "n_api": len(b), "n_common_ids": len(common),
            "n_only_frozen": len(a.index.difference(b.index)), "n_only_api": len(b.index.difference(a.index)),
            "n_common_identical": int(same.sum())}


def diff_events(frozen, api, version, day):
    """Event yang hanya ada di salah satu sisi, dengan durasi dan apakah masuk subset baseline Singapura
    (confidence >= 3, durasi <= 720 jam, port id awal sgp-)."""
    cols = ["id", "vessel_id", "start", "end", "confidence", "startAnchorage_id", "endAnchorage_id"]
    a = frozen[~frozen["id"].isin(api["id"])][cols].assign(side="frozen_only")
    b = api[~api["id"].isin(frozen["id"])][cols].assign(side=f"{version}_only")
    d = pd.concat([a, b], ignore_index=True).assign(version=version, day=day)
    dur = (pd.to_datetime(d["end"], utc=True) - pd.to_datetime(d["start"], utc=True)).dt.total_seconds() / 3600
    d["duration_h"] = dur
    d["over_cap"] = dur > config.BASELINE["max_duration_h"]
    d["baseline_sgp"] = ((pd.to_numeric(d["confidence"]) >= config.BASELINE["min_confidence"]) & ~d["over_cap"]
                         & d["startAnchorage_id"].str.startswith(config.SGP_PREFIX))
    # pembaruan setelah unduhan: kunjungan yang berakhir sesudah ekstraksi (belum selesai saat diunduh), atau kapal
    # dengan waktu mulai yang sama di sisi lain (kunjungan yang sama, id berubah karena akhir/isinya berubah)
    d["end_after_extraction"] = pd.to_datetime(d["end"], utc=True) > extraction_end()
    key = d["vessel_id"] + "|" + d["start"]
    d["same_start_other_side"] = [((key == k) & (d["side"] != s)).any() for k, s in zip(key, d["side"])]
    return d


def extraction_end():
    """Akhir jendela ekstraksi snapshot beku (FREEZE_SUMMARY.json)."""
    summ = json.loads((config.GFW_MANIFEST_DIR / "FREEZE_SUMMARY.json").read_text(encoding="utf-8"))
    return pd.Timestamp(summ["extraction_window_utc"][1])


def same_files(versions, day):
    """True bila berkas unduhan semua versi untuk hari itu identik isinya (urutan baris diabaikan)."""
    frames = [pd.read_csv(day_csv(v, day), dtype=str, keep_default_na=False).sort_values("id").reset_index(drop=True)
              for v in versions if day_csv(v, day).exists()]
    return len(frames) == len(versions) and all(f.equals(frames[0]) for f in frames[1:])


def rejected_versions():
    """Versi yang pernah ditolak server menurut _provenance.json (tanpa berkas unduhan)."""
    prov = config.GFW_VERSION_CHECK_DIR / "_provenance.json"
    if not prov.exists():
        return set()
    runs = json.loads(prov.read_text(encoding="utf-8"))
    return {r["version"] for run in runs for r in run["requests"] if not r["available"]}


def identical(r):
    return r["n_only_frozen"] == 0 and r["n_only_api"] == 0 and r["n_common_identical"] == r["n_common_ids"]


def verdict(rows):
    """Versi yang identik pada semua hari yang tersedia; None bila tidak ada; daftar bila lebih dari satu."""
    ok = [v for v, g in rows.groupby("version") if g["available"].all() and g.apply(identical, axis=1).all()]
    return ok


def sha256(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


# ----------------------------------------------------------------------
# UTAMA
# ----------------------------------------------------------------------

def download(days, versions, force):
    token = os.environ.get("GFW_API_TOKEN")
    if not token:
        raise SystemExit('GFW_API_TOKEN belum di-set. PowerShell: $env:GFW_API_TOKEN = "<token>"')
    prov = {"retrieved_utc": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"), "endpoint": BASE_URL,
            "page_limit": PAGE_LIMIT, "polygon": POLYGON, "days": list(days), "requests": []}
    for version in versions:
        for day in days:
            if day_csv(version, day).exists() and not force:
                print(f"  {version} {day}: sudah ada, dilewati (pakai --force untuk mengunduh ulang)")
                continue
            try:
                pages, entries = fetch_day(token, version, day)
            except DatasetUnavailable as exc:
                print(f"  {version} {day}: TIDAK TERSEDIA - {exc}")
                prov["requests"].append({"version": version, "day": day, "available": False, "error": str(exc)})
                continue
            kept = keep_day(entries, day)
            save_day(version, day, pages, kept)
            meta = pages[0].get("metadata") if pages else None
            prov["requests"].append({"version": version, "day": day, "available": True, "body": request_body(version, day),
                                     "n_entries": len(entries), "n_kept": len(kept), "api_metadata": meta})
            print(f"  {version} {day}: {len(entries)} entry, {len(kept)} mulai pada hari itu")
    root = config.GFW_VERSION_CHECK_DIR
    root.mkdir(parents=True, exist_ok=True)
    old = json.loads((root / "_provenance.json").read_text(encoding="utf-8")) if (root / "_provenance.json").exists() else []
    (root / "_provenance.json").write_text(json.dumps(old + [prov], indent=2, ensure_ascii=False), encoding="utf-8")
    (root / "README_CEK_VERSI.txt").write_text(
        "Unduhan kecil untuk mengecek versi dataset GFW dari snapshot Agustus 2026 (folder output/).\n"
        "Dibuat oleh scripts/check_gfw_version.py.\n"
        "Akar folder = dataset public-global-port-visits-events:v5.0; pembanding_<versi>/ = versi lain "
        "(:v4.0, :v3.1, :v3.0). Folder pembanding_v4/ tidak ada: ':v4' ditolak API (HTTP 404).\n"
        f"Hari: {', '.join(days)}. Satu berkas per hari: <YYYY>/<MM>/<hari>_port_visits.csv; respons mentah di _raw_json/.\n"
        "Jangan digabung dengan folder output/ (data beku penelitian).\n", encoding="utf-8")


def compare_all(days, versions):
    """Satu baris per versi x hari; available = berkas unduhan ada (penolakan server tercatat di _provenance.json)."""
    rows = []
    for version in versions:
        for day in days:
            path = day_csv(version, day)
            if not path.exists():
                rows.append({"version": version, "day": day, "available": False})
                continue
            api = pd.read_csv(path, dtype=str, keep_default_na=False)
            rows.append({"version": version, "day": day, "available": True, **compare(frozen_day(day), api)})
    return pd.DataFrame(rows)


def main():
    ap = argparse.ArgumentParser(description="Cek versi pipeline GFW snapshot Agustus 2026")
    ap.add_argument("--days", nargs="+", default=list(config.GFW_VERSION_CHECK_DAYS))
    ap.add_argument("--versions", nargs="+", default=None,
                    help="default: semua versi di config untuk unduhan; versi yang sudah diunduh untuk --compare-only")
    ap.add_argument("--dry-run", action="store_true", help="tampilkan rencana permintaan saja")
    ap.add_argument("--compare-only", action="store_true", help="tanpa unduhan; bandingkan berkas yang ada")
    ap.add_argument("--force", action="store_true", help="unduh ulang hari yang sudah ada")
    a = ap.parse_args()
    explicit = a.versions is not None
    a.versions = a.versions or list(config.GFW_VERSION_CHECK_DATASETS)
    unknown = set(a.versions) - set(config.GFW_VERSION_CHECK_DATASETS)
    if unknown:
        sys.exit(f"Versi tanpa folder di config.GFW_VERSION_CHECK_DATASETS: {sorted(unknown)}")
    if a.compare_only and not explicit:     # bandingkan semua versi yang sudah punya berkas unduhan
        a.versions = [v for v in a.versions if any(day_csv(v, d).exists() for d in a.days)]

    if a.dry_run:
        for v in a.versions:
            for d in a.days:
                print(f"  POST {BASE_URL}  datasets={request_body(v, d)['datasets']}  {d} -> {day_csv(v, d)}")
        return
    if not a.compare_only:
        download(a.days, a.versions, a.force)

    res = compare_all(a.days, a.versions)
    if not res["available"].any():
        sys.exit("Belum ada berkas unduhan untuk dibandingkan.")
    res.to_csv(config.TABLE_DIR / "gfw_version_check.csv", index=False)
    print(res.to_string(index=False))
    files = sorted(p for p in config.GFW_VERSION_CHECK_DIR.rglob("*") if p.is_file())
    man = config.DATA_DIR / "raw" / "gfw_versi_cek"
    man.mkdir(parents=True, exist_ok=True)
    with open(man / "MANIFEST.csv", "w", encoding="utf-8", newline="") as f:
        w = csv.writer(f)
        w.writerow(["file", "sha256", "bytes"])
        for p in files:
            w.writerow([p.relative_to(config.RAW_ROOT).as_posix(), sha256(p), p.stat().st_size])

    ok = verdict(res)
    avail = res[res["available"]]
    same = avail.groupby("version")["n_common_identical"].sum()
    pct = 100 * same / avail.groupby("version")["n_frozen"].sum()
    best = sorted(same.index[same == same.max()])          # seri: jumlah event identik persis sama
    closest = " dan ".join(best)
    if len(best) > 1 and all(same_files(best, d) for d in a.days):
        closest += " (isi API identik satu sama lain)"
    rejected = sorted(rejected_versions() - set(avail["version"]))
    ranking = "; ".join(f"{v} {p:.1f}%" for v, p in pct.sort_values(ascending=False).items())
    label = (ok[0] if len(ok) == 1 else "tidak dapat dibedakan (" + ", ".join(ok) + ")" if ok
             else f"tidak ada yang identik 100%; paling dekat {closest} (event beku identik: {ranking})")
    if rejected:
        label += f"; ditolak API: {', '.join(rejected)}"
    print(f"\n  Versi snapshot Agustus 2026: {label}")
    diffs = []
    for _, r in res[res["available"]].iterrows():
        api = pd.read_csv(day_csv(r["version"], r["day"]), dtype=str, keep_default_na=False)
        diffs.append(diff_events(frozen_day(r["day"]), api, r["version"], r["day"]))
    diff = pd.concat(diffs, ignore_index=True)
    diff.to_csv(config.TABLE_DIR / "gfw_version_diff_events.csv", index=False)
    flags = ["over_cap", "baseline_sgp", "end_after_extraction", "same_start_other_side"]
    print(diff.groupby(["version", "side"])[flags].sum().assign(n=diff.groupby(["version", "side"]).size()).to_string())
    values = {"gfwver.verdict": (label, "{}"), "gfwver.closest": (closest, "{}"),
              "gfwver.days": (", ".join(a.days), "{}"), "gfwver.n_days": (len(a.days), "{:,}")}
    for v, g in diff.groupby("version"):
        tag = v.replace(".", "")
        updated = g["end_after_extraction"] | g["same_start_other_side"]
        values.update({
            f"gfwver.{tag}_n_diff": (len(g), "{:,}"),
            f"gfwver.{tag}_n_diff_updated": (int(updated.sum()), "{:,}"),
            f"gfwver.{tag}_n_diff_over_cap": (int(g["over_cap"].sum()), "{:,}"),
            f"gfwver.{tag}_n_diff_baseline_sgp_frozen": (int(g.loc[g["side"] == "frozen_only", "baseline_sgp"].sum()), "{:,}"),
            f"gfwver.{tag}_n_diff_baseline_sgp_new": (int(g.loc[g["side"] != "frozen_only", "baseline_sgp"].sum()), "{:,}"),
        })
    for v, g in res[res["available"]].groupby("version"):
        tag = v.replace(".", "")
        values.update({
            f"gfwver.{tag}_pct_ids_shared": (100 * g["n_common_ids"].sum() / g["n_frozen"].sum(), "{:.1f}%"),
            f"gfwver.{tag}_pct_identical": (100 * g["n_common_identical"].sum() / g["n_frozen"].sum(), "{:.1f}%"),
            f"gfwver.{tag}_n_events": (int(g["n_api"].sum()), "{:,}"),
        })
    values["gfwver.n_frozen_events"] = (int(res.groupby("day")["n_frozen"].max().sum()), "{:,}")
    record_numbers("check_gfw_version.py", values)


if __name__ == "__main__":
    main()
