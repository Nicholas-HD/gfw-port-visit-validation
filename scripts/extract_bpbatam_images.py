"""
Ambil gambar tabel dari PDF BP Batam yang tabelnya tidak berupa teks (mis. edisi 2026), untuk
ditranskripsi (dengan bantuan AI) ke data/external/bpbatam/transcribed_calls.csv.

Hanya memakai pustaka standar + Pillow (tidak perlu poppler pdfimages). Gambar berfilter
DCTDecode disimpan apa adanya (JPEG); FlateDecode RGB/Gray 8-bit dibangun ulang dengan Pillow.
Gambar kecil (logo, ikon) dan mask (SMask) dilewati.

Keluaran: data/processed/bpbatam_images/<pdf>_obj<nomor>.<png|jpg> + index.csv
Pemakaian (dari folder induk scripts/):  python scripts/extract_bpbatam_images.py [nama_pdf ...]
"""

import re
import sys
import zlib

import pandas as pd
from PIL import Image

import config

OUT_DIR = config.PROCESSED_DIR / "bpbatam_images"
OBJ = re.compile(rb"(\d+) 0 obj\s*<<(.*?)>>\s*stream\r?\n", re.S)


def value(d, key):
    m = re.search(rb"/" + key + rb"\s*(\d+)", d)
    return int(m.group(1)) if m else None


def stream_length(d, data):
    """/Length bisa langsung (/Length 123) atau referensi tak langsung (/Length 45 0 R)."""
    m = re.search(rb"/Length\s+(\d+)(\s+0\s+R)?", d)
    if not m:
        return None
    if not m.group(2):
        return int(m.group(1))
    ref = re.search(rb"(?<!\d)" + m.group(1) + rb"\s+0\s+obj\s*(\d+)\s*endobj", data)
    return int(ref.group(1)) if ref else None


def extract(pdf_path, min_w=600, min_h=120):
    data = pdf_path.read_bytes()
    smask_ids = {int(x) for x in re.findall(rb"/SMask\s+(\d+)\s+0\s+R", data)}
    rows = []
    for m in OBJ.finditer(data):
        obj_id, d = int(m.group(1)), m.group(2)
        if b"/Image" not in d or obj_id in smask_ids:
            continue
        w, h, length = value(d, rb"Width"), value(d, rb"Height"), stream_length(d, data)
        if not w or not h or w < min_w or h < min_h or not length:
            continue
        stream = data[m.end(): m.end() + length]
        name = f"{pdf_path.stem}_obj{obj_id}"
        try:
            if b"DCTDecode" in d:
                if b"FlateDecode" in d:
                    stream = zlib.decompress(stream)
                path = OUT_DIR / f"{name}.jpg"
                path.write_bytes(stream)
                Image.open(path).verify()
            elif b"FlateDecode" in d:
                raw = zlib.decompress(stream)
                mode = "RGB" if len(raw) >= w * h * 3 else "L"
                img = Image.frombytes(mode, (w, h), raw[: w * h * (3 if mode == "RGB" else 1)])
                path = OUT_DIR / f"{name}.png"
                img.save(path)
            else:
                continue
        except Exception as exc:   # gambar dengan filter/warna yang tidak didukung dilewati
            for ext in (".jpg", ".png"):
                (OUT_DIR / f"{name}{ext}").unlink(missing_ok=True)
            print(f"    lewati obj{obj_id} ({type(exc).__name__})")
            continue
        rows.append({"pdf": pdf_path.name, "obj": obj_id, "width": w, "height": h, "file": path.name})
    return rows


def main():
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    names = sys.argv[1:] or [p.name for p in sorted(config.BPBATAM_PDF_DIR.glob("*.pdf"))]
    rows = []
    for name in names:
        r = extract(config.BPBATAM_PDF_DIR / name)
        rows += r
        print(f"  {name:38s} {len(r)} gambar tabel")
    pd.DataFrame(rows).to_csv(OUT_DIR / "index.csv", index=False)


if __name__ == "__main__":
    main()
