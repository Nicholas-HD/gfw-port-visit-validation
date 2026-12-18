"""Tambahkan folder scripts/ ke sys.path supaya modul pipeline bisa diimpor oleh tes."""

import sys
from pathlib import Path

PAPER_DIR = Path(__file__).resolve().parents[1]
SCRIPTS = PAPER_DIR / "scripts"
if str(SCRIPTS) not in sys.path:
    sys.path.insert(0, str(SCRIPTS))
