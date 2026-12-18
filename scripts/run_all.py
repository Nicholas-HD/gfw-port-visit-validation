"""
Jalankan seluruh analisis secara berurutan dari keadaan bersih.

  1. freeze_gfw_dataset.py          manifest SHA-256 + angka data.n_files, data.n_events_raw, ...
  2. extract_bpbatam_tables.py      seri bulanan BP Batam (teks PDF + transkripsi)
  3. build_gfw_monthly.py           profil data, dampak filter (Table II), harmonisasi, seri bulanan GFW
  4. validate_external.py           RQ1
  5. sensitivity_grid.py            RQ2
  6. artifact_diagnostics.py        RQ3
  7. integrity_checks.py            kelengkapan unduhan GFW (tanpa internet), cek data BP Batam
  8. compare_bpbatam_reentry.py     selisih entri ulang tabel BP Batam (dilewati bila entri ulang belum ada)
  9. cargo_gap.py                   diagnostik gap kargo, reklasifikasi OTHER >= 5.000 GT
 10. noise_ceiling.py               batas atas r perubahan karena derau binomial
 11. holdout_validation.py          validasi holdout aturan pembersihan
 12. make_figures.py                gambar (padanan nomor gambar artikel: lihat make_figures.py)
 13. freeze_gfw_dataset.py --verify memastikan data mentah tidak berubah selama analisis

check_gfw_version.py tidak termasuk: skrip itu mengunduh data dengan token GFW dan dijalankan terpisah.

outputs/numbers.json dihapus di awal supaya tidak ada angka basi dari run sebelumnya.
Pemakaian (dari folder induk scripts/):  python scripts/run_all.py
"""

import subprocess
import sys
import time

import config

STEPS = [
    ["freeze_gfw_dataset.py"],
    ["extract_bpbatam_tables.py"],
    ["build_gfw_monthly.py"],
    ["validate_external.py"],
    ["sensitivity_grid.py"],
    ["artifact_diagnostics.py"],
    ["integrity_checks.py"],
    ["compare_bpbatam_reentry.py"],
    ["cargo_gap.py"],
    ["noise_ceiling.py"],
    ["holdout_validation.py"],
    ["make_figures.py"],
    ["freeze_gfw_dataset.py", "--verify"],
]


def main():
    config.NUMBERS_FILE.unlink(missing_ok=True)
    scripts = config.PAPER_DIR / "scripts"
    for step in STEPS:
        t = time.time()
        print(f"\n=== {' '.join(step)} ===", flush=True)
        result = subprocess.run([sys.executable, str(scripts / step[0]), *step[1:]], cwd=config.PAPER_DIR,
                                capture_output=True, text=True, encoding="utf-8", errors="replace")
        tail = [ln for ln in result.stdout.splitlines() if ln.strip()][-4:]
        print("\n".join(tail))
        if result.returncode != 0:
            print(result.stderr[-3000:])
            sys.exit(f"Gagal di {step[0]} (kode {result.returncode})")
        print(f"--- selesai dalam {time.time() - t:.0f} detik")


if __name__ == "__main__":
    main()
