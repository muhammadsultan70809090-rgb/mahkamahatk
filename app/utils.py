"""Utilitas umum: izin, format tanggal, token formulir, navigasi, dan log aktivitas."""
from __future__ import annotations

import json
import re
import secrets
from datetime import date, datetime
from typing import Any
from urllib.parse import urlparse
from zoneinfo import ZoneInfo

from flask import g, has_request_context, request, session, url_for

WIB = ZoneInfo("Asia/Jakarta")
BULAN_SINGKAT = ["Jan", "Feb", "Mar", "Apr", "Mei", "Jun", "Jul", "Agu", "Sep", "Okt", "Nov", "Des"]
BULAN_PANJANG = [
    "Januari", "Februari", "Maret", "April", "Mei", "Juni",
    "Juli", "Agustus", "September", "Oktober", "November", "Desember",
]
HARI_PANJANG = ["Senin", "Selasa", "Rabu", "Kamis", "Jumat", "Sabtu", "Minggu"]

# ---------------------------------------------------------------------------
# Daftar izin dan pengelompokannya untuk halaman hak akses
# ---------------------------------------------------------------------------
PERMISSION_GROUPS: list[tuple[str, list[tuple[str, str]]]] = [
    ("Portal Pegawai", [
        ("catalog.view", "Melihat katalog ATK"),
        ("request.create", "Mengajukan permintaan ATK"),
        ("request.view_own", "Melihat riwayat permintaan sendiri"),
    ]),
    ("Pengelolaan ATK", [
        ("items.manage", "Mengelola data barang"),
        ("categories.manage", "Mengelola kategori barang"),
        ("requests.view_all", "Melihat semua permintaan ATK"),
        ("requests.process", "Memproses penyiapan permintaan yang disetujui"),
    ]),
    ("Persetujuan", [
        ("approvals.view", "Melihat daftar dan riwayat persetujuan"),
        ("approvals.decide", "Menyetujui atau menolak permintaan"),
    ]),
    ("Stok dan Transaksi", [
        ("stock.manage", "Melihat manajemen stok"),
        ("stock.in", "Mencatat barang masuk"),
        ("stock.out", "Mencatat barang keluar / penyerahan"),
        ("stock.history", "Melihat riwayat transaksi"),
    ]),
    ("Laporan", [
        ("reports.view", "Melihat, mencetak, dan mengekspor laporan"),
    ]),
    ("Administrasi Sistem", [
        ("users.manage", "Mengelola akun pengguna"),
        ("roles.manage", "Mengatur hak akses"),
        ("units.manage", "Mengelola unit kerja"),
        ("settings.manage", "Mengelola pengaturan aplikasi"),
        ("logs.view", "Melihat log aktivitas"),
    ]),
]
PERMISSION_LABELS = {code: label for _, items in PERMISSION_GROUPS for code, label in items}
ALL_PERMISSIONS = list(PERMISSION_LABELS.keys())

ADMIN_DASHBOARD_PERMISSIONS = {
    "items.manage", "categories.manage", "requests.view_all", "requests.process",
    "stock.manage", "stock.in", "stock.out", "stock.history", "reports.view",
}
SYSTEM_DASHBOARD_PERMISSIONS = {
    "users.manage", "roles.manage", "units.manage", "settings.manage", "logs.view",
}
EMPLOYEE_PERMISSIONS = {"catalog.view", "request.create", "request.view_own"}
# Izin inti Administrator Sistem tidak boleh dicabut dari peran tersebut.
ROLE_CORE_PERMISSIONS = {
    "admin_sistem": {"users.manage", "roles.manage", "units.manage", "settings.manage", "logs.view"},
}

STATUS_LIST = ["Pending", "Disetujui", "Ditolak", "Diproses", "Selesai"]
STATUS_CLASS = {
    "Pending": "yellow",
    "Disetujui": "blue",
    "Ditolak": "red",
    "Diproses": "purple",
    "Selesai": "green",
}

DEFAULT_SETTINGS = {
    "app_name": "MahkamahJanthoATK",
    "app_tagline": "Sistem Informasi Permintaan dan Pengelolaan ATK",
    "institution_name": "Mahkamah Syar'iyah Jantho",
    "institution_address": "Jantho, Kabupaten Aceh Besar, Aceh",
    "institution_phone": "",
    "institution_email": "",
    "institution_website": "",
    "logo_path": "img/logo.png",
    "footer_text": "Dikelola oleh Mahkamah Syar'iyah Jantho",
}


# ---------------------------------------------------------------------------
# Waktu dan format
# ---------------------------------------------------------------------------
def now_wib() -> datetime:
    """Waktu sekarang zona WIB sebagai datetime naif (tanpa tzinfo)."""
    return datetime.now(WIB).replace(tzinfo=None, microsecond=0)


def today_wib() -> date:
    return now_wib().date()


def format_date(value: Any, with_time: bool = False) -> str:
    if value is None or value == "":
        return "-"
    if isinstance(value, str):
        text = value.strip()
        if not text:
            return "-"
        try:
            value = datetime.fromisoformat(text)
        except ValueError:
            return text
    if isinstance(value, datetime):
        hasil = f"{value.day:02d} {BULAN_SINGKAT[value.month - 1]} {value.year}"
        if with_time:
            hasil += f", {value.hour:02d}.{value.minute:02d}"
        return hasil
    if isinstance(value, date):
        return f"{value.day:02d} {BULAN_SINGKAT[value.month - 1]} {value.year}"
    return str(value)


def format_date_long(value: Any) -> str:
    if isinstance(value, datetime):
        value = value.date()
    if isinstance(value, date):
        return f"{HARI_PANJANG[value.weekday()]}, {value.day} {BULAN_PANJANG[value.month - 1]} {value.year}"
    return format_date(value)


def format_number(value: Any) -> str:
    try:
        return f"{int(value or 0):,}".replace(",", ".")
    except (TypeError, ValueError):
        return str(value or 0)


def parse_date(value: str | None) -> date | None:
    """Ubah string YYYY-MM-DD menjadi date. None bila kosong; ValueError bila salah."""
    if value is None:
        return None
    value = value.strip()
    if not value:
        return None
    return datetime.strptime(value, "%Y-%m-%d").date()


def to_int(value: Any) -> int | None:
    try:
        text = str(value).strip()
        if not re.fullmatch(r"-?\d+", text):
            return None
        return int(text)
    except (TypeError, ValueError):
        return None


def clean_text(value: Any, max_len: int | None = None) -> str:
    text = ("" if value is None else str(value)).strip()
    if max_len is not None:
        text = text[:max_len]
    return text


def is_safe_next(target: str | None) -> bool:
    """Cegah open redirect: hanya izinkan path relatif di situs yang sama."""
    if not target:
        return False
    if not target.startswith("/") or target.startswith("//") or "\\" in target:
        return False
    parsed = urlparse(target)
    return not parsed.scheme and not parsed.netloc


# ---------------------------------------------------------------------------
# Izin pengguna
# ---------------------------------------------------------------------------
def parse_permissions(raw: Any) -> list[str]:
    if raw is None:
        return []
    if isinstance(raw, list):
        return [str(x) for x in raw]
    try:
        data = json.loads(raw)
        return [str(x) for x in data] if isinstance(data, list) else []
    except (TypeError, ValueError):
        return []


def can(permission: str, user: dict | None = None) -> bool:
    user = user if user is not None else g.get("user")
    if not user:
        return False
    return permission in user.get("permissions", set())


def can_any(permissions: set[str], user: dict | None = None) -> bool:
    user = user if user is not None else g.get("user")
    if not user:
        return False
    return bool(user.get("permissions", set()) & set(permissions))


def home_endpoint(user: dict) -> str:
    """Tentukan halaman awal sesuai hak akses pengguna."""
    perms = user.get("permissions", set())
    if perms & SYSTEM_DASHBOARD_PERMISSIONS:
        return "system.dashboard"
    if perms & {"approvals.view", "approvals.decide"}:
        return "approvals.dashboard"
    if perms & ADMIN_DASHBOARD_PERMISSIONS:
        return "admin.dashboard"
    if perms & EMPLOYEE_PERMISSIONS:
        return "employee.dashboard"
    return "auth.profile"


def build_nav(user: dict | None) -> list[dict]:
    """Bangun menu sidebar sesuai izin. Backend tetap memeriksa izin di setiap route."""
    if not user:
        return []
    perms: set[str] = user.get("permissions", set())
    groups: list[dict] = []

    if perms & EMPLOYEE_PERMISSIONS:
        items = []
        if perms & EMPLOYEE_PERMISSIONS:
            items.append({"label": "Dashboard", "endpoint": "employee.dashboard", "icon": "home", "active": ["employee.dashboard"]})
        if "catalog.view" in perms:
            items.append({"label": "Katalog ATK", "endpoint": "employee.catalog", "icon": "box", "active": ["employee.catalog"]})
        if "request.create" in perms:
            items.append({"label": "Ajukan Permintaan", "endpoint": "employee.request_new", "icon": "plus-file", "active": ["employee.request_new"]})
        if "request.view_own" in perms:
            items.append({"label": "Riwayat Permintaan", "endpoint": "employee.request_history", "icon": "history", "active": ["employee.request_history"]})
        groups.append({"title": "Portal Pegawai", "items": items})

    if perms & ADMIN_DASHBOARD_PERMISSIONS:
        items = [{"label": "Dashboard", "endpoint": "admin.dashboard", "icon": "home", "active": ["admin.dashboard"]}]
        if "items.manage" in perms:
            items.append({"label": "Data Barang", "endpoint": "admin.items", "icon": "box", "active": ["admin.items"]})
        if "categories.manage" in perms:
            items.append({"label": "Kategori", "endpoint": "admin.categories", "icon": "layers", "active": ["admin.categories"]})
        if "requests.view_all" in perms:
            items.append({"label": "Permintaan ATK", "endpoint": "admin.requests_list", "icon": "clipboard", "active": ["admin.requests_list"]})
        if "stock.manage" in perms:
            items.append({"label": "Manajemen Stok", "endpoint": "stock.index", "icon": "stock", "active": ["stock.index"], "badge": "low_stock"})
        if "stock.in" in perms:
            items.append({"label": "Barang Masuk", "endpoint": "stock.stock_in", "icon": "arrow-down", "active": ["stock.stock_in"]})
        if "stock.out" in perms:
            items.append({"label": "Barang Keluar", "endpoint": "stock.stock_out", "icon": "arrow-up", "active": ["stock.stock_out"]})
        if "stock.history" in perms:
            items.append({"label": "Riwayat Transaksi", "endpoint": "stock.history", "icon": "repeat", "active": ["stock.history"]})
        if "reports.view" in perms:
            items.append({"label": "Laporan", "endpoint": "reports.index", "icon": "chart", "active": ["reports.index"]})
        groups.append({"title": "Admin Perlengkapan", "items": items})

    if "approvals.view" in perms:
        groups.append({"title": "Pejabat / Penyetuju", "items": [
            {"label": "Dashboard", "endpoint": "approvals.dashboard", "icon": "home", "active": ["approvals.dashboard"]},
            {"label": "Menunggu Persetujuan", "endpoint": "approvals.pending", "icon": "check-circle", "active": ["approvals.pending"], "badge": "pending"},
            {"label": "Riwayat Persetujuan", "endpoint": "approvals.history", "icon": "history", "active": ["approvals.history"]},
        ]})

    if perms & SYSTEM_DASHBOARD_PERMISSIONS:
        items = [{"label": "Dashboard", "endpoint": "system.dashboard", "icon": "home", "active": ["system.dashboard"]}]
        if "users.manage" in perms:
            items.append({"label": "Pengguna", "endpoint": "system.users", "icon": "users", "active": ["system.users"]})
        if "roles.manage" in perms:
            items.append({"label": "Hak Akses", "endpoint": "system.roles", "icon": "shield", "active": ["system.roles"]})
        if "units.manage" in perms:
            items.append({"label": "Unit Kerja", "endpoint": "system.units", "icon": "building", "active": ["system.units"]})
        if "settings.manage" in perms:
            items.append({"label": "Pengaturan Aplikasi", "endpoint": "system.settings_page", "icon": "settings", "active": ["system.settings_page"]})
        if "logs.view" in perms:
            items.append({"label": "Log Aktivitas", "endpoint": "system.logs", "icon": "list", "active": ["system.logs"]})
        groups.append({"title": "Administrator Sistem", "items": items})

    return groups


# ---------------------------------------------------------------------------
# Token formulir (mencegah kirim ganda) dan paginasi
# ---------------------------------------------------------------------------
def issue_form_token(key: str) -> str:
    """Buat token sekali pakai untuk formulir tertentu dan simpan di sesi."""
    token = secrets.token_urlsafe(24)
    all_tokens = dict(session.get("form_tokens", {}))
    tokens = list(all_tokens.get(key, []))[-9:]
    tokens.append(token)
    all_tokens[key] = tokens
    session["form_tokens"] = all_tokens
    return token


def consume_form_token(key: str, token: str | None) -> bool:
    """True bila token cocok dan belum pernah dipakai."""
    if not token:
        return False
    all_tokens = dict(session.get("form_tokens", {}))
    tokens = list(all_tokens.get(key, []))
    if token not in tokens:
        return False
    tokens.remove(token)
    all_tokens[key] = tokens
    session["form_tokens"] = all_tokens
    return True


def build_pagination(total: int, page: int, per_page: int, endpoint: str, args: dict | None = None) -> dict:
    pages = max(1, (total + per_page - 1) // per_page)
    page = min(max(1, page), pages)
    clean_args = {k: v for k, v in (args or {}).items() if v not in (None, "") and k != "page"}

    def url_for_page(p: int) -> str:
        return url_for(endpoint, page=p, **clean_args)

    nomor: list[int | None] = []
    if pages <= 7:
        nomor = list(range(1, pages + 1))
    else:
        candidates = sorted({1, 2, pages - 1, pages, page - 1, page, page + 1})
        prev = 0
        for n in candidates:
            if 1 <= n <= pages:
                if prev and n - prev > 1:
                    nomor.append(None)
                nomor.append(n)
                prev = n
    return {
        "total": total,
        "page": page,
        "pages": pages,
        "per_page": per_page,
        "start": (page - 1) * per_page + 1 if total else 0,
        "end": min(page * per_page, total),
        "prev_url": url_for_page(page - 1) if page > 1 else None,
        "next_url": url_for_page(page + 1) if page < pages else None,
        "links": [{"num": n, "url": url_for_page(n) if n else None, "current": n == page} for n in nomor],
    }


# ---------------------------------------------------------------------------
# Log aktivitas
# ---------------------------------------------------------------------------
def log_activity(
    cur,
    action: str,
    description: str,
    actor: dict | None = None,
    username: str | None = None,
    role_code: str | None = None,
) -> None:
    """Catat aktivitas memakai kursor transaksi yang sedang aktif."""
    actor = actor if actor is not None else g.get("user")
    user_id = actor.get("id") if actor else None
    username = actor.get("username") if actor else username
    role_code = actor.get("role_code") if actor else role_code
    ip = None
    if has_request_context():
        ip = request.remote_addr
    cur.execute(
        """INSERT INTO activity_logs (user_id, username, role_code, action, description, ip_address, created_at)
           VALUES (%s, %s, %s, %s, %s, %s, %s)""",
        (user_id, (username or "-")[:50], (role_code or "-")[:40], action[:80], (description or "")[:500], ip, now_wib()),
    )


def get_settings(force: bool = False) -> dict[str, str]:
    """Ambil pengaturan aplikasi dari database dan cache per request."""
    from .db import query_all  # impor lokal untuk menghindari ketergantungan melingkar

    if not force and "settings" in g:
        return g.settings
    values = dict(DEFAULT_SETTINGS)
    try:
        rows = query_all("SELECT setting_key, setting_value FROM settings")
        for row in rows:
            values[row["setting_key"]] = row["setting_value"] if row["setting_value"] is not None else ""
    except Exception:
        # Jika tabel belum dibuat, tampilan darurat tetap memakai nilai bawaan.
        pass
    g.settings = values
    return values
