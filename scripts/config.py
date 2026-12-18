"""
Konfigurasi bersama: lokasi data, jendela studi, aturan pembersihan, grid sensitivitas, dan pemetaan
jenis kapal.

Semua skrip mengimpor modul ini supaya setiap keputusan metodologis tertulis di satu tempat.
"""

import os
from itertools import product
from pathlib import Path

# ----------------------------------------------------------------------
# LOKASI
# ----------------------------------------------------------------------

PAPER_DIR = Path(__file__).resolve().parents[1]      # folder yang berisi scripts/, data/ dan outputs/
PROJECT_DIR = PAPER_DIR.parents[1]

# Data mentah GFW dibaca di tempatnya (tidak disalin, ±345 MB); pembekuan lewat manifest SHA-256 di data/raw/gfw/.
# Bawaan: folder "DATA MENTAH" dua tingkat di atas PAPER_DIR (susunan folder penulis). Di komputer lain, arahkan
# PAPER_A_RAW_ROOT ke folder unduhan GFW (README, langkah 2).
RAW_ROOT = Path(os.environ.get("PAPER_A_RAW_ROOT", PROJECT_DIR / "DATA MENTAH"))
GFW_RAW_DIR = RAW_ROOT / "output"                     # <YYYY>/<MM>/port_visits.csv
GFW_VESSEL_FILE = RAW_ROOT / "dim_vessel.csv"
DATA_DIR = PAPER_DIR / "data"


def _first_existing(*paths):
    """Berkas pertama yang ada; bila tidak ada satu pun, yang pertama (pesan galat menyebut lokasi utama)."""
    return next((p for p in paths if p.exists()), paths[0])


# Fasilitas dan hari libur dibaca dari RAW_ROOT bila ada (susunan folder penulis), selain itu dari salinannya di
# data/external/ (hari libur: hanya baris Singapura, satu-satunya negara yang dipakai, HOLIDAY_COUNTRY).
FACILITY_FILE = _first_existing(RAW_ROOT / "port_location_coordinate" / "port_facility_reference.csv",
                                DATA_DIR / "external" / "reference" / "port_facility_reference.csv")
HOLIDAY_FILE = _first_existing(RAW_ROOT / "tanggal_libur_nasional" / "dim_date_holiday.csv",  # SG: data.gov.sg/MOM
                               DATA_DIR / "external" / "holidays" / "sg_public_holidays.csv")

GFW_MANIFEST_DIR = DATA_DIR / "raw" / "gfw"
MPA_DIR = DATA_DIR / "external" / "mpa"
BPBATAM_PDF_DIR = DATA_DIR / "external" / "bpbatam" / "pdf"
PROCESSED_DIR = DATA_DIR / "processed"
OUTPUT_DIR = PAPER_DIR / "outputs"
FIG_DIR = OUTPUT_DIR / "figures"
TABLE_DIR = OUTPUT_DIR / "tables"
NUMBERS_FILE = OUTPUT_DIR / "numbers.json"
MANUSCRIPT_DIR = PAPER_DIR / "manuskrip"            # sumber naskah; tidak termasuk di repositori publik

MPA_FILES = {
    "total": MPA_DIR / "mpa_vessel_arrivals_total_monthly.csv",
    "by_type": MPA_DIR / "mpa_vessel_arrivals_by_type_monthly.csv",
    "tanker": MPA_DIR / "mpa_tanker_arrivals_monthly.csv",
}

# ----------------------------------------------------------------------
# DATASET GFW (untuk catatan replikasi)
# ----------------------------------------------------------------------

GFW_EVENTS_DATASET = "public-global-port-visits-events:latest"   # alias saat unduh (22-23 Agu 2026) = versi 4
GFW_VESSEL_DATASET = "public-global-vessel-identity:v4.0"        # 81.175 baris v4.0 + 6 baris :latest
POLYGON = {"lon_min": 103.55, "lon_max": 104.20, "lat_min": 0.85, "lat_max": 1.50}

# ----------------------------------------------------------------------
# JENDELA STUDI DAN WAKTU
# ----------------------------------------------------------------------

# Berkas 2026-08 hanya memuat event yang mulai s.d. 19 Agu 2026 (diunduh 22-23 Agu) dan angka MPA Agustus 2026
# masih sementara, jadi semua analisis memakai Jan 2021 - Jul 2026 (67 bulan).
STUDY_FIRST_MONTH = "2021-01"
STUDY_LAST_MONTH = "2026-07"
LOCAL_TZ = "Asia/Singapore"   # SGT = UTC+8 tanpa DST; bulan dihitung dari waktu mulai event

# Pemulihan layanan feri lintas batas. VTL (Sea) Batam/Bintan-Tanah Merah mulai
# 25 Feb 2022 dengan kuota 350 penumpang/minggu per terminal (MPA, 16 Feb 2022); feri regional
# HarbourFront ke Batam dan Karimun dibuka lagi 15 Jun 2022 (Singapore Cruise Centre, 9 Jun 2022;
# Mothership, 16 Jun 2022: sebelumnya feri ke Batam hanya beroperasi dari Tanah Merah).
# Periode setelah pemulihan dimulai pada bulan penuh pertama sesudahnya; Jan 2023 = uji sensitivitas
# (akhir masa naik kedatangan penumpang MPA).
RECOVERY_BREAK_MONTH = "2022-07"
RECOVERY_SENSITIVITY_MONTH = "2023-01"
HOLIDAY_COUNTRY = "Singapore"

# Dekomposisi shift-share rasio GFW/MPA antara dua periode 12 bulan.
DECOMPOSITION = {
    "full": {"a": ("2021-01", "2021-12"), "b": ("2025-08", "2026-07")},
    "post": {"a": ("2022-07", "2023-06"), "b": ("2025-08", "2026-07")},
}

# ----------------------------------------------------------------------
# CAKUPAN WILAYAH
# ----------------------------------------------------------------------

SGP_PREFIX = "sgp-"   # subset Singapura: port id awal berawalan sgp-

# Event lintas negara (port id awal dan akhir di negara berbeda, ±21% event mentah) dihitung di negara awal;
# varian "exclude" (dikeluarkan) dan "any" (awal atau akhir di Singapura) ada di build_gfw_monthly.py.

# ----------------------------------------------------------------------
# PENCOCOKAN FASILITAS
# ----------------------------------------------------------------------

FACILITY_RADIUS_KM = 4.0
FACILITY_AMBIGUOUS_GAP_KM = 0.5   # selisih kandidat 1 dan 2 < 0,5 km -> 'Ambigu'

# ----------------------------------------------------------------------
# VALIDASI TERMINAL BATAM (RQ1 sekunder)
# ----------------------------------------------------------------------

# Kelompok terminal BP Batam (kunci dari extract_bpbatam_tables.TERMINAL_RULES) yang dibandingkan
# dengan event GFW di titik dermaga yang cocok ke fasilitas referensi. Kapal penumpang dibandingkan
# dengan terminal penumpang, kapal non-penumpang dengan terminal barang. Terminal tanpa fasilitas
# referensi yang jelas tidak dipakai: Nongsa (koordinat referensi meragukan), Teluk Senimba,
# Gold Coast, Tritunas, Magcobar, Bintang 99, Rempang Galang, dan Wilayah Kerja Perairan.
# Sejak edisi Jan-Jun 2026, Terminal Peti Kemas Batu Ampar dipisah dari Terminal Umum Batu Ampar,
# jadi keduanya digabung supaya definisi kelompok sama di semua edisi.
BPBATAM_GROUPS = {
    "Batam Centre": {"table": "passenger_calls", "keys": ["batam_centre_intl"],
                     "facility": "Batam Centre", "ships": "passenger"},
    "Harbour Bay": {"table": "passenger_calls", "keys": ["harbour_bay"],
                    "facility": "Harbour Bay", "ships": "passenger"},
    "Sekupang ferry": {"table": "passenger_calls", "keys": ["sekupang_intl", "sekupang_dom"],
                       "facility": "Sekupang", "ships": "passenger"},
    "Telaga Punggur": {"table": "passenger_calls", "keys": ["telaga_punggur"],
                       "facility": "Telaga Punggur", "ships": "passenger"},
    "Batu Ampar": {"table": "cargo_calls", "keys": ["batu_ampar_umum", "tpk_batu_ampar", "kim_batu_ampar"],
                   "facility": "Batu Ampar", "ships": "non_passenger"},
    "Kabil": {"table": "cargo_calls", "keys": ["curah_cair_kabil", "citra_nusa_kabil", "kim_kabil"],
              "facility": "Kabil (Citranusa) Port", "ships": "non_passenger"},
    "Sekupang cargo": {"table": "cargo_calls",
                       "keys": ["sekupang_umum", "roro_sekupang", "kim_sekupang_1_6", "kim_sekupang_2",
                                "kim_sekupang_3_5"],
                       "facility": "Sekupang", "ships": "non_passenger"},
}
# Kelompok di atas hanya dipakai sebagai diagnostik atribusi terminal: atribusi per terminal mereproduksi call
# resmi hanya di Batam Centre (port id idn-idn-189). Penyebabnya tidak diselidiki; dugaannya klasifikasi atDock pada
# sel anchorage dan pengelompokan sel yang berdekatan. intermediateAnchorage = port stop pertama (atau gap pertama),
# sama dengan startAnchorage pada 98% event. Perbandingan utama karena itu memakai port id.
# Port id dipilih dari batas Wilayah Kerja Perairan BP Batam, bukan dari nama port GFW (penamaan GFW algoritmik):
# idn-batam, idn-idn-189 (titik dermaga 0,35 km dari fasilitas Batam Centre), idn-idn-430 (1,197; 104,097) dan
# idn-barelang (Rempang-Galang). Tidak dipakai: idn-pulausambu (area labuh/terminal minyak Pulau Sambu),
# idn-nipahanchorage (1,143; 103,575, dekat Tuas) dan idn-tanjunguban (titik median 4,2 km dari Kabil).
BATAM_DOCK_PORT_IDS = ["idn-batam", "idn-idn-189", "idn-idn-430", "idn-barelang"]   # Pulau Batam + Rempang-Galang
BPBATAM_COMPARISONS = {
    "Batam Centre terminal": {"table": "passenger_calls", "keys": ["batam_centre_intl"],
                              "gfw_port_ids": ["idn-idn-189"], "ships": "passenger"},
    "Batam passenger terminals (all)": {"table": "passenger_calls", "keys": None,
                                        "gfw_port_ids": BATAM_DOCK_PORT_IDS, "ships": "passenger"},
    "Batam cargo terminals (all)": {"table": "cargo_calls", "keys": None,
                                    "gfw_port_ids": BATAM_DOCK_PORT_IDS, "ships": "non_passenger"},
}
# Triangulasi feri lintas batas: terminal feri internasional dengan atribusi GFW yang jelas.
FERRY_COMPARISON = "Batam Centre terminal"

# ----------------------------------------------------------------------
# ATURAN PEMBERSIHAN DAN GRID SENSITIVITAS (RQ2)
# ----------------------------------------------------------------------

CONFIDENCE_LEVELS = (2, 3, 4)                  # confidence >= level; data hanya berisi 2, 3, 4
MAX_DURATION_LEVELS = (168, 336, 720, None)    # jam; None = tanpa batas; disaring, bukan di-clipping
DOCK_SCOPES = ("all", "any_dock")              # any_dock: atDock awal ATAU akhir bernilai True
OVERLAP_RULES = ("keep", "drop")

# Pada level vessel_id tidak ada satu pun event yang tumpang-tindih, jadi aturan tumpang-tindih diterapkan pada
# level MMSI (vessel_ssvid).
OVERLAP_KEY = "vessel_ssvid"

# Urutan penerapan: confidence -> durasi -> lingkup dermaga -> tumpang-tindih.
# Baseline (confidence >= 3, <= 720 jam) diambil dari aturan pipeline data warehouse penulis yang sudah ada sebelum
# analisis ini; confidence = 4 dilaporkan sebagai varian (Table III artikel).
BASELINE = {"min_confidence": 3, "max_duration_h": 720, "dock_scope": "all", "overlap": "drop"}
CONF4_VARIANT = {"min_confidence": 4, "max_duration_h": 720, "dock_scope": "all", "overlap": "drop"}


def grid():
    """Daftar 48 konfigurasi (3 x 4 x 2 x 2); baseline ditandai is_baseline=True."""
    configs = []
    levels = product(CONFIDENCE_LEVELS, MAX_DURATION_LEVELS, DOCK_SCOPES, OVERLAP_RULES)
    for i, (conf, dur, scope, overlap) in enumerate(levels, start=1):
        cfg = {"config_id": f"C{i:02d}", "min_confidence": conf, "max_duration_h": dur,
               "dock_scope": scope, "overlap": overlap}
        cfg["is_baseline"] = all(cfg[k] == v for k, v in BASELINE.items())
        configs.append(cfg)
    return configs


# ----------------------------------------------------------------------
# KATEGORI KUNJUNGAN
# ----------------------------------------------------------------------

VISIT_CATEGORY = {   # (atDock awal, atDock akhir) -> kategori, sama dengan ETL data warehouse yang sudah ada
    (False, False): "Anchorage Only",
    (False, True): "Anchorage to Berth",
    (True, False): "Berth to Anchorage",
    (True, True): "Berth Only",
}

# RQ2 memakai ukuran kualitas data, bukan KPI operasional: volume event, kesesuaian dengan MPA, dan distribusi
# durasi event (median, P90, porsi > 720 jam).
LONG_DURATION_H = 720

# ----------------------------------------------------------------------
# JENIS KAPAL: GFW shiptype -> kelompok pembanding MPA
# ----------------------------------------------------------------------

# GFW tidak punya kategori TANKER; jenis yang ada di data: CARGO, PASSENGER, OTHER, FISHING, CARRIER, GEAR,
# BUNKER, SEISMIC_VESSEL, DISCREPANCY. Berbeda dari pengelompokan di data warehouse penulis, BUNKER dan CARRIER
# dimasukkan ke Cargo.
SHIPTYPE_GROUP = {
    "CARGO": "Cargo",
    "BUNKER": "Cargo",
    "CARRIER": "Cargo",
    "PASSENGER": "Passenger",
    "OTHER": "Other",
    "FISHING": "Other",
    "SEISMIC_VESSEL": "Other",
    "DISCREPANCY": "Other",
    "GEAR": "Excluded",          # pelampung alat tangkap ber-AIS, bukan kapal
}
UNKNOWN_GROUP = "Unknown"         # vessel_id tanpa baris identitas atau shiptype kosong

# Ejaan kategori sudah dicocokkan dengan data by_type yang diunduh 15 Okt 2026 (8 kategori).
MPA_TYPE_GROUP = {
    "Container": "Cargo",
    "Freighter": "Cargo",
    "Bulk Carrier": "Cargo",
    "Tanker": "Cargo",
    "Passenger": "Passenger",
    "Barges": "Other",
    "Tug": "Other",
    "Miscellaneous": "Other",
}

GT_THRESHOLD = 75

# ----------------------------------------------------------------------
# STATISTIK DAN SAMPEL
# ----------------------------------------------------------------------

SEED = 20261015
BOOTSTRAP_N = 2000
BOOTSTRAP_BLOCK_MONTHS = 6     # moving-block bootstrap untuk CI korelasi deret bulanan
YOY_BOOTSTRAP_BLOCK_MONTHS = 12   # selisih 12 bulan saling tumpang tindih -> blok sepanjang tumpang tindihnya
N_VISUAL_CHECK = 30            # lintasan confidence 2 untuk cek visual di peta GFW

# ----------------------------------------------------------------------
# ANALISIS PENDUKUNG
# ----------------------------------------------------------------------

# Kelengkapan unduhan GFW (integrity_checks.py, tanpa internet): pengunduh yang membuat snapshot meminta event per hari
# UTC dan mengikuti paginasi (nextOffset, total); limit awal 10.000.000, diturunkan sampai 5.000 bila server menolak.
# Hari dengan jumlah event sangat rendah ditandai dengan robust z terhadap median bergulir.
GFW_DOWNLOAD_PAGE_LIMITS = (5_000, 10_000_000)
LOW_DAY_WINDOW_DAYS = 29
LOW_DAY_Z = -3.5               # ambang yang sama dengan penanda lonjakan RQ3, arah ke bawah

# Reklasifikasi (cargo_gap.py): kapal OTHER bertonase besar diduga kapal niaga yang salah kelas (artefak
# vessel-class mismatch, Table VI artikel).
RECLASS_SHIPTYPE = "OTHER"
RECLASS_MIN_GT = 5000

# Batas atas korelasi perubahan karena derau binomial (noise_ceiling.py; jumlah tarikan = BOOTSTRAP_N).
NOISE_CEILING_DRAWS = 2000

# Validasi holdout aturan pembersihan (holdout_validation.py); kedua jendela setelah pemulihan feri.
HOLDOUT = {"train": ("2022-07", "2024-12"), "test": ("2025-01", "2026-07")}

# Cek versi dataset snapshot Agustus 2026 (check_gfw_version.py; GFW merilis versi 5 pada 21 Okt 2026). Unduhan
# kecil dengan versi eksplisit ke folder baru, terpisah dari GFW_RAW_DIR yang dibekukan.
# Hari: satu hari biasa, hari tersibuk (2023-10-05) dan satu hari dalam penurunan April 2026.
GFW_VERSION_CHECK_DIR = RAW_ROOT / "output_v5"
GFW_VERSION_CHECK_DAYS = ("2021-06-15", "2023-10-05", "2026-04-24")
GFW_VERSION_CHECK_DATASETS = {          # versi -> subfolder di GFW_VERSION_CHECK_DIR ("" = akar folder)
    "v5.0": "",
    # Release notes API GFW (21 Okt 2026): ":latest" berpindah dari versi 4 ke versi 5; dataset v4 tetap tersedia
    # dengan identifier ":v4.0" (":v4" memberi HTTP 404 pada 4 Nov 2026). Versi 4 dirilis 26 Feb 2026, jadi
    # unduhan 22-23 Agu 2026 dengan ":latest" = versi 4. Port visit v4 dihitung dengan metode v3.1.
    "v4.0": "pembanding_v4.0",
    "v3.1": "pembanding_v3.1",       # DEPRECATED sejak 21 Okt 2026
    "v3.0": "pembanding_v3.0",       # DEPRECATED; lokasi kunjungan = rata-rata lokasi port event
}
