"""Titik masuk WSGI untuk Vercel (serverless).

Vercel menjalankan berkas ini sebagai fungsi Python. Semua permintaan
diteruskan ke aplikasi Flask lewat aturan rewrite di vercel.json.
Untuk server LAN tetap gunakan run.py (Waitress).
"""
from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from app import create_app  # noqa: E402

app = create_app()
