"""
Fungsi bersama: membaca event GFW, menambahkan identitas kapal, menerapkan aturan pembersihan, menghitung
statistik durasi, mencocokkan titik dermaga ke fasilitas, dan mencatat angka hasil ke outputs/numbers.json.

Definisi operasional di sini adalah yang dijelaskan di bagian metode artikel.
"""

import json
import re
import sys
from datetime import datetime, timezone
from pathlib import Path

import numpy as np
import pandas as pd

import config

if hasattr(sys.stdout, "reconfigure"):
    try:
        sys.stdout.reconfigure(encoding="utf-8")
    except Exception:
        pass


EVENT_COLUMNS = [
    "id", "start", "end", "lat", "lon", "vessel_id", "vessel_ssvid", "confidence",
    "startDistanceFromShoreKm", "endDistanceFromShoreKm",
    "startAnchorage_id", "startAnchorage_lat", "startAnchorage_lon", "startAnchorage_atDock",
    "intermediateAnchorage_id", "intermediateAnchorage_lat", "intermediateAnchorage_lon",
    "endAnchorage_id", "endAnchorage_lat", "endAnchorage_lon", "endAnchorage_atDock",
]


# ----------------------------------------------------------------------
# MEMBACA DATA
# ----------------------------------------------------------------------

def monthly_files(root=config.GFW_RAW_DIR):
    """Daftar berkas port_visits.csv bulanan, urut <YYYY>/<MM>."""
    return sorted(Path(root).glob("*/*/port_visits.csv"))


def to_bool(series):
    """'True'/'False' (string atau bool) -> bool."""
    return series.astype(str).str.strip().str.lower().isin(["true", "1", "yes"])


def read_gfw_events(columns=EVENT_COLUMNS, window=True):
    """
    Gabungkan semua berkas bulanan dan tambahkan kolom turunan:
      start_utc, end_utc  : waktu event (UTC)
      duration_h          : end - start dalam jam (selisih dengan durationHrs GFW < 1 detik)
      month               : bulan waktu MULAI menurut SGT (UTC+8), format YYYY-MM
      start_dock/end_dock : atDock titik awal/akhir (bool)
      start_country/end_country : awalan port id (sgp, idn, mys, ...)
      cross_country       : negara awal != negara akhir
      visit_category      : Anchorage Only / Anchorage to Berth / Berth to Anchorage / Berth Only
    window=True memotong ke STUDY_FIRST_MONTH..STUDY_LAST_MONTH (bulan SGT).
    """
    files = monthly_files()
    if not files:
        raise FileNotFoundError(f"Tidak ada port_visits.csv di {config.GFW_RAW_DIR}")
    wanted = set(columns)
    df = pd.concat((pd.read_csv(f, usecols=lambda c: c in wanted, low_memory=False) for f in files),
                   ignore_index=True)

    df["start_utc"] = pd.to_datetime(df["start"], utc=True, format="ISO8601")
    df["end_utc"] = pd.to_datetime(df["end"], utc=True, format="ISO8601")
    df["duration_h"] = (df["end_utc"] - df["start_utc"]).dt.total_seconds() / 3600
    df["month"] = df["start_utc"].dt.tz_convert(config.LOCAL_TZ).dt.strftime("%Y-%m")

    for side in ("start", "end"):
        df[f"{side}_dock"] = to_bool(df[f"{side}Anchorage_atDock"])
        df[f"{side}_country"] = df[f"{side}Anchorage_id"].str.split("-").str[0]
    df["cross_country"] = df["start_country"] != df["end_country"]

    sd, ed = df["start_dock"], df["end_dock"]
    conditions = [~sd & ~ed, ~sd & ed, sd & ~ed, sd & ed]
    labels = [config.VISIT_CATEGORY[k] for k in [(False, False), (False, True), (True, False), (True, True)]]
    df["visit_category"] = np.select(conditions, labels, default="Unknown")

    if window:
        df = df[df["month"].between(config.STUDY_FIRST_MONTH, config.STUDY_LAST_MONTH)]
    return df.reset_index(drop=True)


def attach_identity(df):
    """Tambahkan shiptype, tonnage_gt, dan ship_group (pemetaan config.SHIPTYPE_GROUP) dari GFW vessel identity."""
    vessels = (pd.read_csv(config.GFW_VESSEL_FILE, usecols=["vessel_id", "shiptype", "tonnageGt"])
               .drop_duplicates("vessel_id")
               .rename(columns={"tonnageGt": "tonnage_gt"}))
    out = df.merge(vessels, on="vessel_id", how="left")
    out["shiptype"] = out["shiptype"].fillna("UNKNOWN")
    unmapped = sorted(set(out["shiptype"]) - set(config.SHIPTYPE_GROUP) - {"UNKNOWN"})
    if unmapped:
        print(f"  [!] shiptype tanpa pemetaan (masuk {config.UNKNOWN_GROUP}): {unmapped}")
    out["ship_group"] = out["shiptype"].map(config.SHIPTYPE_GROUP).fillna(config.UNKNOWN_GROUP)
    return out


def read_mpa(kind="total", drop_preliminary=True):
    """Baca keluaran download_mpa_vessel_arrivals.py (kind: total / by_type / tanker)."""
    path = config.MPA_FILES[kind]
    if not path.exists():
        raise FileNotFoundError(f"{path} belum ada. Jalankan scripts/download_mpa_vessel_arrivals.py dulu.")
    df = pd.read_csv(path)
    if drop_preliminary and "preliminary" in df.columns:
        df = df[~df["preliminary"].astype(str).str.lower().eq("true")]
    return df[df["month"].between(config.STUDY_FIRST_MONTH, config.STUDY_LAST_MONTH)].reset_index(drop=True)


# ----------------------------------------------------------------------
# ATURAN PEMBERSIHAN
# ----------------------------------------------------------------------

def flag_overlaps(df, key=config.OVERLAP_KEY):
    """
    True untuk event yang mulai sebelum event lain dengan kunci yang sama (MMSI secara default)
    selesai. Diurutkan menurut start naik lalu end turun, sehingga event yang mulai paling awal
    dipertahankan dan event berikutnya yang menumpang ditandai.
    """
    d = df[[key, "start_utc", "end_utc"]].sort_values([key, "start_utc", "end_utc"],
                                                       ascending=[True, True, False])
    end_ns = d["end_utc"].astype("int64")
    prev_max_end = end_ns.groupby(d[key]).cummax().groupby(d[key]).shift()
    flag = d["start_utc"].astype("int64") < prev_max_end
    return flag.reindex(df.index).fillna(False).astype(bool)


def apply_rules(df, min_confidence, max_duration_h, dock_scope, overlap, overlap_key=config.OVERLAP_KEY):
    """
    Terapkan aturan secara berurutan: confidence -> durasi -> lingkup dermaga -> tumpang-tindih.
    Event di luar batas disaring (dibuang), tidak di-clipping. Tumpang-tindih dideteksi pada event
    yang lolos tiga filter sebelumnya. Mengembalikan (event lolos, jejak jumlah per langkah).
    """
    trail = [("raw", len(df))]
    out = df[df["confidence"] >= min_confidence]
    trail.append((f"confidence >= {min_confidence}", len(out)))

    if max_duration_h is not None:
        out = out[out["duration_h"] <= max_duration_h]
    trail.append((f"duration <= {max_duration_h} h" if max_duration_h else "duration: no cap", len(out)))

    if dock_scope == "any_dock":
        out = out[out["start_dock"] | out["end_dock"]]
    elif dock_scope != "all":
        raise ValueError(f"dock_scope tidak dikenal: {dock_scope}")
    trail.append((f"dock scope = {dock_scope}", len(out)))

    if overlap == "drop":
        out = out[~flag_overlaps(out, overlap_key)]
    elif overlap != "keep":
        raise ValueError(f"overlap tidak dikenal: {overlap}")
    trail.append((f"overlap = {overlap} ({overlap_key})", len(out)))

    return out, pd.DataFrame(trail, columns=["step", "n_remaining"])


def filter_impact(df, rules=config.BASELINE):
    """
    Dampak tiap filter baseline (Table II artikel), dalam dua cara:
      marginal  : filter diterapkan sendirian ke data mentah
      sequential: filter diterapkan berurutan (seperti apply_rules)
    """
    n_raw = len(df)
    always = pd.Series(True, index=df.index)
    marginal = {
        "confidence": df["confidence"] >= rules["min_confidence"],
        "duration": df["duration_h"] <= rules["max_duration_h"] if rules["max_duration_h"] else always,
        "dock_scope": (df["start_dock"] | df["end_dock"]) if rules["dock_scope"] == "any_dock" else always,
        "overlap": ~flag_overlaps(df) if rules["overlap"] == "drop" else always,
    }
    _, trail = apply_rules(df, **rules)
    removed_seq = (trail["n_remaining"].shift() - trail["n_remaining"]).iloc[1:].astype(int).to_numpy()
    rows = []
    for (name, keep), n_seq in zip(marginal.items(), removed_seq):
        n_marg = int((~keep).sum())
        rows.append({"filter": name, "removed_marginal": n_marg, "pct_marginal": 100 * n_marg / n_raw,
                     "removed_sequential": int(n_seq), "pct_sequential": 100 * n_seq / n_raw})
    return pd.DataFrame(rows), trail


# ----------------------------------------------------------------------
# DISTRIBUSI DURASI EVENT (atribut kualitas data, bukan KPI)
# ----------------------------------------------------------------------

def duration_stats(df):
    """Jumlah event, median dan P90 durasi (jam), serta porsi event > 720 jam (%)."""
    x = df["duration_h"]
    if not len(x):
        return {"n_events": 0, "dur_median_h": np.nan, "dur_p90_h": np.nan, "pct_over_720h": np.nan}
    return {"n_events": int(len(x)), "dur_median_h": float(x.median()), "dur_p90_h": float(x.quantile(0.9)),
            "pct_over_720h": float(100 * (x > config.LONG_DURATION_H).mean())}


# ----------------------------------------------------------------------
# PENCOCOKAN FASILITAS
# ----------------------------------------------------------------------

def haversine_km(lat1, lon1, lat2, lon2):
    """Jarak Haversine (km), R = 6.371,0088 km; menerima skalar atau array (broadcast)."""
    p1, p2 = np.radians(lat1), np.radians(lat2)
    a = (np.sin((p2 - p1) / 2) ** 2
         + np.cos(p1) * np.cos(p2) * np.sin(np.radians(np.asarray(lon2) - np.asarray(lon1)) / 2) ** 2)
    return 2 * 6371.0088 * np.arcsin(np.sqrt(a))


def match_facilities(points, facilities=None, radius_km=config.FACILITY_RADIUS_KM,
                     gap_km=config.FACILITY_AMBIGUOUS_GAP_KM):
    """
    Cocokkan titik dermaga unik (kolom lat, lon) ke fasilitas terdekat dalam radius.
    Label kualitas: Tunggal = satu kandidat; Jelas = selisih kandidat 1 dan 2
    >= 0,5 km; Ambigu = selisih < 0,5 km. Titik tanpa kandidat: facility_name = None.
    """
    if facilities is None:
        facilities = pd.read_csv(config.FACILITY_FILE)
    d = haversine_km(points["lat"].to_numpy()[:, None], points["lon"].to_numpy()[:, None],
                     facilities["latitude"].to_numpy()[None, :], facilities["longitude"].to_numpy()[None, :])
    order = np.argsort(d, axis=1)
    rows = np.arange(len(d))
    d1 = d[rows, order[:, 0]]
    d2 = d[rows, order[:, 1]] if d.shape[1] > 1 else np.full(len(d), np.inf)
    n_cand = (d <= radius_km).sum(axis=1)
    quality = np.where(n_cand == 0, None,
                       np.where(n_cand == 1, "Tunggal", np.where(d2 - d1 >= gap_km, "Jelas", "Ambigu")))
    out = points.copy()
    out["facility_name"] = np.where(n_cand > 0, facilities["facility_name"].to_numpy()[order[:, 0]], None)
    out["facility_dist_km"] = np.where(n_cand > 0, d1, np.nan)
    out["facility_candidates"] = n_cand
    out["facility_match_quality"] = quality
    return out


# ----------------------------------------------------------------------
# ANGKA HASIL
# ----------------------------------------------------------------------

def record_numbers(source, values):
    """
    Simpan angka hasil ke outputs/numbers.json: nilai, tampilan, skrip sumber dan waktu.
    values: {kunci: (nilai, format)}, mis. {"filter.conf_pct_marginal": (2.359, "{:.2f}%")}.
    """
    path = config.NUMBERS_FILE
    path.parent.mkdir(parents=True, exist_ok=True)
    data = json.loads(path.read_text(encoding="utf-8")) if path.exists() else {}
    stamp = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    for key, (value, fmt) in values.items():
        if isinstance(value, (np.integer, np.floating)):
            value = value.item()
        display = re.sub(r"(?<!\w)-(?=\d)", "−", fmt.format(value))   # tanda minus tipografis
        display = re.sub(r"−(0(?:\.0+)?)(?![\d.])", r"\1", display)       # "−0.00" -> "0.00"
        data[key] = {"value": value, "display": display, "source": source, "updated": stamp}
    path.write_text(json.dumps(data, indent=2, ensure_ascii=False, sort_keys=True), encoding="utf-8")
