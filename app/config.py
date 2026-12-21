"""Konfigurasi aplikasi MahkamahJanthoATK."""
from __future__ import annotations

import os
import secrets
from datetime import timedelta
from pathlib import Path

from dotenv import load_dotenv

BASE_DIR = Path(__file__).resolve().parent.parent
load_dotenv(BASE_DIR / ".env")


def _secret_key() -> str:
    """Ambil SECRET_KEY dari lingkungan, atau buat berkas kunci lokal yang persisten."""
    env_key = os.getenv("SECRET_KEY", "").strip()
    if env_key:
        return env_key
    instance_dir = BASE_DIR / "instance"
    key_file = instance_dir / "secret.key"
    try:
        instance_dir.mkdir(parents=True, exist_ok=True)
        if key_file.exists():
            value = key_file.read_text(encoding="utf-8").strip()
            if value:
                return value
        value = secrets.token_urlsafe(64)
        key_file.write_text(value, encoding="utf-8")
        try:
            os.chmod(key_file, 0o600)
        except OSError:
            pass
        return value
    except OSError:
        # Sistem berkas hanya-baca (mis. Vercel). Kunci sementara ini membuat
        # sesi hilang saat fungsi dimulai ulang. Isi SECRET_KEY di environment.
        return secrets.token_urlsafe(64)


class Config:
    SECRET_KEY = _secret_key()
    DB_HOST = os.getenv("DB_HOST", "127.0.0.1")
    DB_PORT = int(os.getenv("DB_PORT", "3306"))
    DB_USER = os.getenv("DB_USER", "root")
    DB_PASSWORD = os.getenv("DB_PASSWORD", "")
    DB_NAME = os.getenv("DB_NAME", "mahkamah_atk")
    # Isi 1 bila server MySQL mewajibkan TLS (mis. penyedia database terkelola).
    DB_SSL = os.getenv("DB_SSL", "0") == "1"
    # Opsional: path sertifikat CA server database untuk verifikasi penuh.
    DB_SSL_CA = os.getenv("DB_SSL_CA", "")

    HOST = os.getenv("HOST", "0.0.0.0")
    PORT = int(os.getenv("PORT", "5000"))
    SESSION_COOKIE_HTTPONLY = True
    SESSION_COOKIE_SAMESITE = "Lax"
    SESSION_COOKIE_SECURE = os.getenv("SESSION_COOKIE_SECURE", "0") == "1"
    PERMANENT_SESSION_LIFETIME = timedelta(hours=8)
    MAX_CONTENT_LENGTH = 2 * 1024 * 1024  # 2 MB

    UPLOAD_FOLDER = BASE_DIR / "static" / "uploads"
    DEFAULT_LOGO = "img/logo.png"
    TESTING = False
