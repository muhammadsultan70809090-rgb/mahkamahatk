"""Titik masuk aplikasi MahkamahJanthoATK.

- Pengembangan : python run.py            (Waitress, default port 5000)
- Produksi LAN : python run.py            (Waitress, atur HOST/PORT di .env)
"""
from __future__ import annotations

import os

from app import create_app

app = create_app()

if __name__ == "__main__":
    host = os.getenv("HOST", "0.0.0.0")
    port = int(os.getenv("PORT", "5000"))
    if os.getenv("FLASK_DEBUG") == "1":
        app.run(host=host, port=port, debug=True)
    else:
        from waitress import serve

        print(f"MahkamahJanthoATK berjalan di http://{host}:{port} (Waitress)")
        serve(app, host=host, port=port, threads=8)
