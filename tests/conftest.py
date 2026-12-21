"""Fixture pengujian integrasi MahkamahJanthoATK (memakai database MySQL uji terpisah)."""
from __future__ import annotations

import os
import re
from datetime import timedelta
from pathlib import Path

# WAJIB diatur sebelum paket app diimpor agar konfigurasi memakai database uji.
os.environ["DB_NAME"] = "mahkamah_atk_test"
os.environ.setdefault("SECRET_KEY", "kunci-uji-otomatis-yang-tidak-dipakai-di-produksi-0123456789")

import pymysql
import pytest
from werkzeug.security import generate_password_hash

from app import create_app
from app.db import make_connection, query_all, query_one
from app.utils import now_wib, parse_permissions, today_wib

BASE_DIR = Path(__file__).resolve().parent.parent
TEST_DB = "mahkamah_atk_test"
TEST_PASSWORD = "RahasiaUji#2026"
_APP = None


def db_one(sql: str, params=()):
    """query_one dengan konteks aplikasi sendiri agar pengujian meniru siklus request nyata."""
    with _APP.app_context():
        return query_one(sql, params)


def db_all(sql: str, params=()):
    with _APP.app_context():
        return query_all(sql, params)


def split_sql(script: str) -> list[str]:
    lines = [line for line in script.splitlines() if not line.strip().startswith("--")]
    return [stmt.strip() for stmt in "\n".join(lines).split(";") if stmt.strip()]


def run_sql_file(conn, path: Path) -> None:
    with conn.cursor() as cur:
        for stmt in split_sql(path.read_text(encoding="utf-8")):
            cur.execute(stmt)
    conn.commit()


def extract(html: str, name: str = "csrf_token") -> str:
    match = re.search(rf'name="{re.escape(name)}" value="([^"]+)"', html)
    if not match:
        raise AssertionError(f"Input {name} tidak ditemukan pada halaman.")
    return match.group(1)


def session_csrf(client) -> str:
    with client.session_transaction() as sess:
        token = sess.get("_csrf_token")
    if token:
        return token
    for path in ("/profil", "/login"):
        client.get(path, follow_redirects=False)
        with client.session_transaction() as sess:
            token = sess.get("_csrf_token")
        if token:
            return token
    raise AssertionError("Token CSRF tidak dapat dibuat untuk sesi ini.")


def login(client, username: str, password: str = TEST_PASSWORD):
    html = client.get("/login").get_data(as_text=True)
    return client.post(
        "/login",
        data={"csrf_token": extract(html), "username": username, "password": password},
        follow_redirects=False,
    )


def logout(client):
    return client.post("/logout", data={"csrf_token": session_csrf(client)}, follow_redirects=False)


def get_with_tokens(client, path: str):
    response = client.get(path)
    html = response.get_data(as_text=True)
    return response, html, extract(html, "csrf_token"), extract(html, "form_token")


def create_request_via_ui(client, seeded, lines: list[tuple[int, int]], purpose: str = "Keperluan pengujian"):
    """lines: daftar (item_key, jumlah). item_key adalah kunci pada seeded['items']."""
    _, html, csrf, form_token = get_with_tokens(client, "/permintaan/baru")
    data = {
        "csrf_token": csrf,
        "form_token": form_token,
        "applicant_name": "Pegawai Satu",
        "applicant_nip": "198501012010011001",
        "unit_id": str(seeded["units"]["Bagian Umum dan Keuangan"]),
        "request_date": today_wib().isoformat(),
        "purpose": purpose,
        "notes": "Catatan pengujian",
        "item_id": [str(seeded["items"][key]) for key, _ in lines],
        "quantity": [str(qty) for _, qty in lines],
    }
    return client.post("/permintaan/baru", data=data, follow_redirects=False)


def decide_via_ui(client_pejabat, request_id: int, decision: str = "Disetujui", note: str = "Disetujui untuk pengujian."):
    _, html, csrf, form_token = get_with_tokens(client_pejabat, f"/permintaan/{request_id}")
    return client_pejabat.post(
        f"/persetujuan/{request_id}/putuskan",
        data={
            "csrf_token": csrf, "form_token": form_token, "decision": decision, "note": note,
            "next": f"/permintaan/{request_id}",
        },
        follow_redirects=False,
    )


def process_via_ui(client_admin, request_id: int):
    token = session_csrf(client_admin)
    client_admin.get(f"/permintaan/{request_id}")
    token = session_csrf(client_admin)
    return client_admin.post(
        f"/permintaan/{request_id}/proses",
        data={"csrf_token": token},
        follow_redirects=False,
    )


def get_handover_token(client_admin, request_id: int):
    _, html, csrf, form_token = get_with_tokens(client_admin, f"/barang-keluar?request_id={request_id}")
    return csrf, form_token


def reset_and_seed(app) -> dict:
    conn = make_connection(TEST_DB)
    try:
        with conn.cursor() as cur:
            cur.execute("SET FOREIGN_KEY_CHECKS = 0")
            for table in [
                "activity_logs", "approvals", "stock_transactions", "request_details", "requests",
                "items", "categories", "users", "units", "roles", "settings",
            ]:
                cur.execute(f"TRUNCATE TABLE `{table}`")
            cur.execute("SET FOREIGN_KEY_CHECKS = 1")
        conn.commit()
        run_sql_file(conn, BASE_DIR / "database" / "seed.sql")

        with conn.cursor() as cur:
            cur.execute("SELECT id, code, permissions FROM roles")
            role_rows = cur.fetchall()
            roles = {row["code"]: int(row["id"]) for row in role_rows}
            role_perms = {row["code"]: sorted(parse_permissions(row["permissions"])) for row in role_rows}
            cur.execute("SELECT id, name FROM units")
            units = {row["name"]: int(row["id"]) for row in cur.fetchall()}
            cur.execute("SELECT id, name FROM categories")
            categories = {row["name"]: int(row["id"]) for row in cur.fetchall()}

            now = now_wib()
            password_hash = generate_password_hash(TEST_PASSWORD)
            user_records = [
                ("adminsistem", "Admin Sistem Uji", None, None, "admin_sistem"),
                ("perlengkapan", "Admin Perlengkapan Uji", "198703152012012002", "Kesekretariatan", "admin_perlengkapan"),
                ("pejabat", "Pejabat Uji", "197805102005011003", "Pimpinan", "pejabat"),
                ("pegawai", "Pegawai Satu", "198501012010011001", "Bagian Umum dan Keuangan", "pegawai"),
                ("pegawai2", "Pegawai Dua", "199001012015011004", "Kepaniteraan", "pegawai"),
            ]
            users: dict[str, int] = {}
            for username, full_name, nip, unit_name, role_code in user_records:
                cur.execute(
                    """INSERT INTO users (username, password_hash, full_name, nip, unit_id, role_id, is_active, created_at, updated_at)
                       VALUES (%s, %s, %s, %s, %s, %s, 1, %s, %s)""",
                    (username, password_hash, full_name, nip, units.get(unit_name), roles[role_code], now, now),
                )
                users[username] = int(cur.lastrowid)

            item_records = [
                ("KRT", "Kertas HVS A4 80 gsm Uji", "Kertas dan Buku", "Rim", 20, 5),
                ("PULPEN", "Pulpen Hitam Uji", "Alat Tulis", "Kotak", 10, 3),
                ("MAP", "Map Plastik Uji", "Perlengkapan Kantor", "Pak", 4, 2),
                ("HABIS", "Barang Habis Uji", "Alat Tulis", "Pcs", 0, 2),
                ("TINTA", "Tinta Printer Uji", "Perlengkapan Komputer", "Botol", 6, 2),
            ]
            items: dict[str, int] = {}
            trx_date = today_wib() - timedelta(days=5)
            for code, name, category_name, unit, stock, min_stock in item_records:
                cur.execute(
                    """INSERT INTO items (code, name, category_id, unit, stock, min_stock, description, is_active, created_at, updated_at)
                       VALUES (%s, %s, %s, %s, %s, %s, %s, 1, %s, %s)""",
                    (code, name, categories[category_name], unit, stock, min_stock, f"Deskripsi {name}", now, now),
                )
                item_id = int(cur.lastrowid)
                items[code] = item_id
                if stock > 0:
                    cur.execute(
                        """INSERT INTO stock_transactions
                           (trx_code, type, item_id, item_code, item_name, unit, quantity, stock_before, stock_after,
                            trx_date, trx_at, source, notes, officer_id, officer_name, created_at)
                           VALUES (%s, 'IN', %s, %s, %s, %s, %s, 0, %s, %s, %s, %s, %s, %s, %s, %s)""",
                        (
                            f"TRX-IN-{trx_date:%Y%m%d}-{item_id:05d}", item_id, code, name, unit, stock, stock,
                            trx_date, now, "Saldo awal pengujian", "Persediaan awal", users["perlengkapan"],
                            "Admin Perlengkapan Uji", now,
                        ),
                    )
        conn.commit()
    finally:
        conn.close()

    return {
        "users": users, "roles": roles, "role_perms": role_perms, "units": units,
        "categories": categories, "items": items,
    }


@pytest.fixture(scope="session")
def app():
    global _APP
    application = create_app({"TESTING": True})
    _APP = application
    with application.app_context():
        try:
            root = make_connection()
        except Exception as exc:  # pragma: no cover - tergantung lingkungan
            pytest.skip(f"Server MySQL untuk pengujian tidak tersedia: {exc}")
        try:
            with root.cursor() as cur:
                cur.execute(f"DROP DATABASE IF EXISTS `{TEST_DB}`")
                cur.execute(f"CREATE DATABASE `{TEST_DB}` CHARACTER SET utf8mb4 COLLATE utf8mb4_unicode_ci")
            root.commit()
        except Exception as exc:  # pragma: no cover
            pytest.skip(f"Tidak dapat membuat database uji: {exc}")
        finally:
            root.close()
        conn = make_connection(TEST_DB)
        try:
            run_sql_file(conn, BASE_DIR / "database" / "schema.sql")
        finally:
            conn.close()
    yield application


@pytest.fixture(autouse=True)
def seeded(app):
    with app.app_context():
        data = reset_and_seed(app)
    yield data
