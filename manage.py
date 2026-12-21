#!/usr/bin/env python3
"""Perintah pengelolaan database MahkamahJanthoATK.

Contoh:
    python manage.py init-db
    python manage.py seed-demo
"""
from __future__ import annotations

import argparse
import getpass
import os
import re
import secrets
import string
import sys
from datetime import timedelta
from pathlib import Path

from werkzeug.security import generate_password_hash

from app import create_app
from app import services
from app.config import BASE_DIR
from app.db import make_connection, query_one, scalar, transaction
from app.utils import issue_form_token, log_activity, now_wib, parse_permissions, today_wib

DEMO_ITEMS = [
    ("ATK-001", "Kertas HVS A4 80 gsm", "Kertas dan Buku", "Rim", 35, 10, "Kertas HVS ukuran A4, berat 80 gsm, isi 500 lembar per rim."),
    ("ATK-002", "Pulpen Hitam", "Alat Tulis", "Kotak", 18, 5, "Pulpen tinta hitam, isi 12 buah per kotak."),
    ("ATK-003", "Map Plastik", "Perlengkapan Kantor", "Pak", 12, 4, "Map plastik bening dengan pengikat, isi 12 lembar per pak."),
    ("ATK-004", "Spidol Permanen", "Alat Tulis", "Kotak", 3, 5, "Spidol permanen ujung bulat, isi 12 buah per kotak."),
    ("ATK-005", "Tinta Printer Hitam", "Perlengkapan Komputer", "Botol", 8, 3, "Tinta printer hitam untuk kebutuhan cetak dokumen."),
    ("ATK-006", "Kertas F4 70 gsm", "Kertas dan Buku", "Rim", 0, 8, "Kertas F4 70 gsm, isi 500 lembar per rim."),
    ("ATK-007", "Stapler Sedang", "Peralatan Administrasi", "Buah", 6, 2, "Stapler ukuran sedang untuk kebutuhan arsip."),
    ("ATK-008", "Ordner Folio", "Perlengkapan Kantor", "Buah", 15, 5, "Ordner folio dengan lapisan plastik dan daun penjepit."),
    ("ATK-009", "Isi Staples", "Alat Tulis", "Kotak", 10, 4, "Isi staples ukuran standar, isi 20 kotak kecil per kotak."),
    ("ATK-010", "Amplop Coklat", "Kebutuhan Kantor Lainnya", "Pak", 2, 3, "Amplop coklat ukuran folio, isi 50 lembar per pak."),
    ("ATK-011", "Flashdisk 32 GB", "Perlengkapan Komputer", "Buah", 5, 2, "Flashdisk USB 3.0 berkapasitas 32 GB."),
    ("ATK-012", "Buku Agenda", "Kertas dan Buku", "Buah", 9, 3, "Buku agenda kerja ukuran folio."),
]


def split_sql(script: str) -> list[str]:
    """Pisahkan berkas SQL sederhana menjadi pernyataan per ';'."""
    cleaned_lines = []
    for line in script.splitlines():
        if line.strip().startswith("--"):
            continue
        cleaned_lines.append(line)
    text = "\n".join(cleaned_lines)
    return [stmt.strip() for stmt in text.split(";") if stmt.strip()]


def run_sql_file(conn, path: Path) -> None:
    sql = path.read_text(encoding="utf-8")
    with conn.cursor() as cur:
        for stmt in split_sql(sql):
            cur.execute(stmt)
    conn.commit()


def random_password(length: int = 16) -> str:
    alphabet = string.ascii_letters + string.digits
    while True:
        value = "".join(secrets.choice(alphabet) for _ in range(length))
        if any(c.islower() for c in value) and any(c.isupper() for c in value) and any(c.isdigit() for c in value):
            return value


def _load_actor(username: str) -> dict:
    row = query_one(
        """SELECT u.id, u.username, u.full_name, u.unit_id, r.code AS role_code, r.permissions
           FROM users u JOIN roles r ON r.id = u.role_id WHERE u.username = %s""",
        (username,),
    )
    if not row:
        raise SystemExit(f"Akun {username} tidak ditemukan.")
    return {
        "id": row["id"],
        "username": row["username"],
        "full_name": row["full_name"],
        "unit_id": row["unit_id"],
        "role_code": row["role_code"],
        "permissions": set(parse_permissions(row["permissions"])),
    }


def cmd_init_db(_args) -> None:
    app = create_app()
    with app.app_context():
        cfg = app.config
        db_name = cfg["DB_NAME"]
        if not re.fullmatch(r"[A-Za-z0-9_]+", db_name):
            raise SystemExit("Nama database hanya boleh berisi huruf, angka, dan garis bawah.")

        root = make_connection()
        try:
            with root.cursor() as cur:
                cur.execute(
                    f"CREATE DATABASE IF NOT EXISTS `{db_name}` CHARACTER SET utf8mb4 COLLATE utf8mb4_unicode_ci"
                )
            root.commit()
        except Exception as exc:
            raise SystemExit(
                "Gagal membuat database. Periksa DB_HOST, DB_USER, DB_PASSWORD, dan hak akses pengguna MySQL.\n"
                f"Detail: {exc}"
            ) from exc
        finally:
            root.close()

        conn = make_connection(db_name)
        try:
            run_sql_file(conn, BASE_DIR / "database" / "schema.sql")
            run_sql_file(conn, BASE_DIR / "database" / "seed.sql")
        finally:
            conn.close()

        print(f"Skema dan data awal diterapkan pada database '{db_name}'.")

        if scalar("SELECT COUNT(*) FROM users") > 0:
            print("Akun pengguna sudah ada. Administrator pertama tidak dibuat ulang.")
            return

        username = os.getenv("ADMIN_USERNAME", "admin").strip().lower() or "admin"
        if not re.fullmatch(r"[a-z0-9._-]{4,30}", username):
            raise SystemExit("ADMIN_USERNAME minimal 4 karakter dan hanya boleh berisi huruf kecil, angka, titik, garis bawah, atau strip.")

        password = os.getenv("ADMIN_PASSWORD", "")
        generated = False
        if not password:
            if sys.stdin.isatty():
                password = getpass.getpass("Password administrator sistem (minimal 8 karakter): ")
                confirm = getpass.getpass("Ulangi password: ")
                if password != confirm:
                    raise SystemExit("Konfirmasi password tidak sama.")
            else:
                password = random_password()
                generated = True
        if len(password) < 8:
            raise SystemExit("Password administrator minimal 8 karakter.")

        role = query_one("SELECT id FROM roles WHERE code = 'admin_sistem'")
        if not role:
            raise SystemExit("Peran admin_sistem tidak ditemukan. Periksa database/seed.sql.")
        now = now_wib()
        conn = make_connection(db_name)
        try:
            with conn.cursor() as cur:
                cur.execute(
                    """INSERT INTO users (username, password_hash, full_name, unit_id, role_id, is_active, created_at, updated_at)
                       VALUES (%s, %s, %s, NULL, %s, 1, %s, %s)""",
                    (username, generate_password_hash(password), "Administrator Sistem", role["id"], now, now),
                )
                user_id = cur.lastrowid
                log_activity(
                    cur, "INISIALISASI",
                    "Administrator sistem pertama dibuat melalui init-db.",
                    actor={"id": user_id, "username": username, "role_code": "admin_sistem"},
                )
            conn.commit()
        finally:
            conn.close()
        print("Administrator sistem pertama berhasil dibuat.")
        print(f"  Username : {username}")
        if generated:
            print(f"  Password : {password}")
            print("  Catatan  : Password acak ini hanya ditampilkan sekali. Simpan di tempat aman dan segera ganti.")
        else:
            print("  Password : (sesuai ADMIN_PASSWORD / yang Anda masukkan)")


def cmd_seed_demo(_args) -> None:
    app = create_app()
    with app.app_context():
        if scalar("SELECT COUNT(*) FROM roles") < 4 or scalar("SELECT COUNT(*) FROM categories") < 1:
            raise SystemExit("Database belum diinisialisasi. Jalankan 'python manage.py init-db' terlebih dahulu.")

        shared_password = os.getenv("DEMO_PASSWORD", "")
        if shared_password and len(shared_password) < 8:
            raise SystemExit("DEMO_PASSWORD minimal 8 karakter.")

        demo_users = [
            ("pegawai", "Pegawai Demo", "198501012010011001", "pegawai", "Bagian Umum dan Keuangan"),
            ("adminperlengkapan", "Admin Perlengkapan Demo", "198703152012012002", "admin_perlengkapan", "Kesekretariatan"),
            ("pejabat", "Pejabat Penyetuju Demo", "197805102005011003", "pejabat", "Pimpinan"),
        ]
        credentials: list[tuple[str, str, str, bool]] = []
        now = now_wib()
        with transaction() as cur:
            for username, full_name, nip, role_code, unit_name in demo_users:
                cur.execute("SELECT id FROM users WHERE username = %s", (username,))
                if cur.fetchone():
                    credentials.append((username, full_name, "(sudah ada, password tidak diubah)", False))
                    continue
                cur.execute("SELECT id FROM roles WHERE code = %s", (role_code,))
                role = cur.fetchone()
                cur.execute("SELECT id FROM units WHERE name = %s", (unit_name,))
                unit = cur.fetchone()
                if not role:
                    raise SystemExit(f"Peran {role_code} tidak ditemukan.")
                password = shared_password or random_password()
                cur.execute(
                    """INSERT INTO users (username, password_hash, full_name, nip, unit_id, role_id, is_active, created_at, updated_at)
                       VALUES (%s, %s, %s, %s, %s, %s, 1, %s, %s)""",
                    (username, generate_password_hash(password), full_name, nip, unit["id"] if unit else None, role["id"], now, now),
                )
                log_activity(
                    cur, "AKUN_CONTOH",
                    f"Akun contoh {username} dibuat melalui seed-demo.",
                    actor={"id": cur.lastrowid, "username": username, "role_code": role_code},
                )
                credentials.append((username, full_name, password, True))

        # Data barang contoh hanya dibuat bila tabel barang masih kosong.
        if scalar("SELECT COUNT(*) FROM items") == 0:
            admin_actor = _load_actor("adminperlengkapan")
            if "stock.in" not in admin_actor["permissions"]:
                admin_actor = _load_actor("admin")
            with transaction() as cur:
                for code, name, category_name, unit, _stock, min_stock, description in DEMO_ITEMS:
                    cur.execute("SELECT id FROM categories WHERE name = %s", (category_name,))
                    category = cur.fetchone()
                    if not category:
                        raise SystemExit(f"Kategori {category_name} tidak ditemukan.")
                    cur.execute(
                        """INSERT INTO items (code, name, category_id, unit, stock, min_stock, description, is_active, created_at, updated_at)
                           VALUES (%s, %s, %s, %s, 0, %s, %s, 1, %s, %s)""",
                        (code, name, category["id"], unit, min_stock, description, now, now),
                    )
            opening_date = today_wib() - timedelta(days=14)
            for code, name, _category, unit, stock, _min_stock, _description in DEMO_ITEMS:
                if stock <= 0:
                    continue
                item = query_one("SELECT id FROM items WHERE code = %s", (code,))
                services.record_stock_in(
                    admin_actor, item["id"], stock, opening_date,
                    "Saldo awal data contoh", f"Persediaan awal untuk {name}.",
                )
            print(f"{len(DEMO_ITEMS)} barang contoh dibuat beserta saldo awal.")
        else:
            print("Data barang sudah ada. Data barang contoh tidak ditambahkan.")

        # Permintaan contoh hanya dibuat bila tabel permintaan masih kosong.
        if scalar("SELECT COUNT(*) FROM requests") == 0:
            employee = _load_actor("pegawai")
            admin = _load_actor("adminperlengkapan")
            pejabat = _load_actor("pejabat")
            today = today_wib()

            def item_id(code: str) -> int:
                return query_one("SELECT id FROM items WHERE code = %s", (code,))["id"]

            unit_id = employee["unit_id"] or query_one("SELECT id FROM units ORDER BY id LIMIT 1")["id"]

            # 1) Permintaan selesai (pengajuan -> disetujui -> diproses -> diserahkan).
            req_done = services.create_request(employee, {
                "applicant_name": employee["full_name"], "applicant_nip": "198501012010011001",
                "unit_id": unit_id, "request_date": today - timedelta(days=4),
                "purpose": "Kebutuhan administrasi persidangan dan pelayanan masyarakat.",
                "notes": "Mohon disiapkan untuk kegiatan pelayanan minggu ini.",
                "lines": [{"item_id": item_id("ATK-001"), "quantity": 2}, {"item_id": item_id("ATK-002"), "quantity": 1}],
            })
            services.decide_request(req_done["id"], pejabat, "Disetujui", "Disetujui untuk kebutuhan operasional kantor.")
            services.mark_processing(req_done["id"], admin)
            services.handover_request(req_done["id"], admin, employee["full_name"], unit_id, today - timedelta(days=3), "Diserahkan di gudang ATK.")

            # 2) Permintaan disetujui dan menunggu penyiapan oleh admin perlengkapan.
            req_approved = services.create_request(employee, {
                "applicant_name": employee["full_name"], "applicant_nip": "198501012010011001",
                "unit_id": unit_id, "request_date": today - timedelta(days=1),
                "purpose": "Perlengkapan arsip berkas perkara.",
                "notes": "",
                "lines": [{"item_id": item_id("ATK-003"), "quantity": 2}, {"item_id": item_id("ATK-008"), "quantity": 3}],
            })
            services.decide_request(req_approved["id"], pejabat, "Disetujui", "Silakan diproses oleh perlengkapan.")

            # 3) Permintaan ditolak dengan alasan.
            req_rejected = services.create_request(employee, {
                "applicant_name": employee["full_name"], "applicant_nip": "198501012010011001",
                "unit_id": unit_id, "request_date": today - timedelta(days=1),
                "purpose": "Cadangan amplop untuk kegiatan sosialisasi.",
                "notes": "",
                "lines": [{"item_id": item_id("ATK-010"), "quantity": 2}],
            })
            services.decide_request(
                req_rejected["id"], pejabat, "Ditolak",
                "Stok amplop sedang menipis dan masih tersedia di bagian umum. Ajukan kembali setelah stok bertambah.",
            )

            # 4) Permintaan Pending yang menunggu keputusan pejabat.
            services.create_request(employee, {
                "applicant_name": employee["full_name"], "applicant_nip": "198501012010011001",
                "unit_id": unit_id, "request_date": today,
                "purpose": "Kebutuhan alat tulis rapat koordinasi bulanan.",
                "notes": "Prioritas untuk rapat pekan depan.",
                "lines": [{"item_id": item_id("ATK-001"), "quantity": 1}, {"item_id": item_id("ATK-009"), "quantity": 2}],
            })
            print("4 permintaan contoh dibuat dengan status Selesai, Disetujui, Ditolak, dan Pending.")
        else:
            print("Data permintaan sudah ada. Permintaan contoh tidak ditambahkan.")

        print("\nAkun contoh (khusus pelatihan/pengembangan, bukan autentikasi produksi):")
        for username, full_name, password, created in credentials:
            print(f"  - {username} / {password}  ({full_name})")
        if any(c[3] for c in credentials):
            print("  Simpan kata sandi di tempat aman. Ganti atau nonaktifkan akun contoh sebelum digunakan di produksi.")


def main() -> None:
    parser = argparse.ArgumentParser(description="Pengelolaan database MahkamahJanthoATK")
    sub = parser.add_subparsers(dest="command", required=True)
    sub.add_parser("init-db", help="Buat database, tabel, data awal, dan administrator sistem pertama.")
    sub.add_parser("seed-demo", help="Tambahkan akun, barang, dan permintaan contoh (opsional, bukan untuk produksi).")
    args = parser.parse_args()
    if args.command == "init-db":
        cmd_init_db(args)
    elif args.command == "seed-demo":
        cmd_seed_demo(args)


if __name__ == "__main__":
    main()
