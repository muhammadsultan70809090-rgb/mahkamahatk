"""Pengujian integrasi alur utama MahkamahJanthoATK.

Menjalankan: pytest -q
Membutuhkan server MySQL/MariaDB yang dikonfigurasi di .env (database uji dibuat otomatis).
"""
from __future__ import annotations

import io
from datetime import timedelta

import pytest
from openpyxl import Workbook, load_workbook
from PIL import Image
from werkzeug.security import check_password_hash

from app.utils import today_wib

from conftest import (
    TEST_PASSWORD,
    db_all as query_all,
    db_one as query_one,
    create_request_via_ui,
    decide_via_ui,
    extract,
    get_handover_token,
    get_with_tokens,
    login,
    logout,
    process_via_ui,
    session_csrf,
)


def _request_count(code: str, **filters) -> int:
    where = " AND ".join(f"{k} = %s" for k in filters)
    sql = f"SELECT COUNT(*) AS n FROM {code}" + (f" WHERE {where}" if where else "")
    return int(query_one(sql, tuple(filters.values()))["n"])


def _stock(item_key: str, seeded) -> int:
    row = query_one("SELECT stock FROM items WHERE id = %s", (seeded["items"][item_key],))
    return int(row["stock"])


# ---------------------------------------------------------------------------
# Autentikasi, sesi, dan hak akses
# ---------------------------------------------------------------------------
def test_login_logout_role_redirect_and_access_control(app, seeded):
    anon = app.test_client()
    assert anon.get("/pegawai").status_code == 302
    assert anon.get("/pegawai").headers["Location"].startswith("/login")

    # Tanpa token CSRF, POST ditolak.
    assert anon.post("/login", data={"username": "pegawai", "password": TEST_PASSWORD}).status_code == 400

    html = anon.get("/login").get_data(as_text=True)
    csrf = extract(html)
    failed = anon.post("/login", data={"csrf_token": csrf, "username": "pegawai", "password": "salah-sekali"}, follow_redirects=False)
    assert failed.status_code == 200
    assert "Username atau password tidak sesuai." in failed.get_data(as_text=True)

    # Login sesuai peran diarahkan ke halaman masing-masing.
    expected_homes = {
        "pegawai": "/pegawai",
        "perlengkapan": "/admin",
        "pejabat": "/persetujuan",
        "adminsistem": "/sistem",
    }
    for username, home in expected_homes.items():
        client = app.test_client()
        response = login(client, username)
        assert response.status_code == 302
        assert response.headers["Location"] == home
        cookie = response.headers.get("Set-Cookie", "")
        assert "HttpOnly" in cookie
        assert "SameSite=Lax" in cookie

    # Pemisahan akses backend: bukan sekadar menyembunyikan menu.
    pegawai = app.test_client()
    login(pegawai, "pegawai")
    assert pegawai.get("/permintaan").status_code == 403
    assert pegawai.get("/admin").status_code == 403
    assert pegawai.get("/barang").status_code == 403
    assert pegawai.get("/laporan").status_code == 403
    assert pegawai.get("/pengguna").status_code == 403

    perlengkapan = app.test_client()
    login(perlengkapan, "perlengkapan")
    assert perlengkapan.get("/admin").status_code == 200
    assert perlengkapan.get("/persetujuan").status_code == 403
    assert perlengkapan.get("/pengguna").status_code == 403
    # Admin perlengkapan tidak otomatis boleh memutuskan permintaan.
    assert perlengkapan.post(f"/persetujuan/{1}/putuskan", data={"csrf_token": session_csrf(perlengkapan)}).status_code == 403

    pejabat = app.test_client()
    login(pejabat, "pejabat")
    assert pejabat.get("/persetujuan").status_code == 200
    assert pejabat.get("/barang").status_code == 403
    assert pejabat.get("/stok").status_code == 403
    assert pejabat.get("/laporan").status_code == 403

    admin = app.test_client()
    login(admin, "adminsistem")
    assert admin.get("/sistem").status_code == 200
    assert admin.get("/pengguna").status_code == 200
    assert admin.get("/admin").status_code == 403
    assert admin.get("/barang").status_code == 403

    # Logout menghapus sesi.
    response = logout(pejabat)
    assert response.status_code == 302
    assert response.headers["Location"] == "/login"
    assert pejabat.get("/persetujuan").status_code == 302


def test_registration_creates_hashed_pegawai_account(app, seeded):
    client = app.test_client()
    html = client.get("/register").get_data(as_text=True)
    csrf = extract(html)
    password = "PegawaiBaru#2026"
    response = client.post(
        "/register",
        data={
            "csrf_token": csrf, "full_name": "Pegawai Baru Uji", "username": "pegawai.baru",
            "nip": "199901012020011001", "unit_id": str(seeded["units"]["Kepaniteraan"]),
            "password": password, "confirm_password": password,
        },
        follow_redirects=False,
    )
    assert response.status_code == 302
    assert "/login?" in response.headers["Location"]

    row = query_one(
        """SELECT u.*, r.code AS role_code FROM users u JOIN roles r ON r.id = u.role_id
           WHERE u.username = 'pegawai.baru'"""
    )
    assert row is not None
    assert row["role_code"] == "pegawai"
    assert row["password_hash"] != password
    assert row["password_hash"].startswith(("scrypt:", "pbkdf2:"))
    assert check_password_hash(row["password_hash"], password)

    # Password lemah ditolak.
    other = app.test_client()
    html = other.get("/register").get_data(as_text=True)
    csrf = extract(html)
    bad = other.post(
        "/register",
        data={
            "csrf_token": csrf, "full_name": "Pengguna Lain", "username": "pengguna.lain",
            "unit_id": "", "password": "123", "confirm_password": "123",
        },
    )
    assert bad.status_code == 200
    assert "Password minimal 8 karakter." in bad.get_data(as_text=True)
    assert _request_count("users", username="pengguna.lain") == 0

    # Username ganda ditolak.
    html = other.get("/register").get_data(as_text=True)
    csrf = extract(html)
    duplicate = other.post(
        "/register",
        data={
            "csrf_token": csrf, "full_name": "Duplikat", "username": "pegawai.baru",
            "unit_id": "", "password": password, "confirm_password": password,
        },
    )
    assert duplicate.status_code == 200
    assert "Username sudah digunakan" in duplicate.get_data(as_text=True)
    assert _request_count("users", username="pegawai.baru") == 1

    # Akun baru dapat login sebagai pegawai.
    fresh = app.test_client()
    assert login(fresh, "pegawai.baru", password).headers["Location"] == "/pegawai"


# ---------------------------------------------------------------------------
# Alur inti: pengajuan -> persetujuan -> penyiapan -> penyerahan
# ---------------------------------------------------------------------------
def test_full_request_workflow_and_stock_conservation(app, seeded):
    pegawai = app.test_client()
    login(pegawai, "pegawai")
    krt_before, pulpen_before = _stock("KRT", seeded), _stock("PULPEN", seeded)
    out_before = _request_count("stock_transactions", type="OUT")

    # 1) Pengajuan multi-barang.
    created = create_request_via_ui(pegawai, seeded, [("KRT", 2), ("PULPEN", 1)], "Kebutuhan rapat koordinasi")
    assert created.status_code == 302
    request_id = int(created.headers["Location"].rstrip("/").split("/")[-1])
    req = query_one("SELECT * FROM requests WHERE id = %s", (request_id,))
    assert req["status"] == "Pending"
    assert req["code"].startswith("REQ-")
    assert _request_count("request_details", request_id=request_id) == 2
    # Persetujuan belum ada; stok belum berubah.
    assert _stock("KRT", seeded) == krt_before
    assert _stock("PULPEN", seeded) == pulpen_before

    # Pengajuan ganda dengan token yang sama ditolak.
    _, html, csrf, form_token = get_with_tokens(pegawai, "/permintaan/baru")
    # Token lama sudah terpakai; kirim ulang payload lama tidak menambah permintaan.
    replay = pegawai.post(
        "/permintaan/baru",
        data={
            "csrf_token": csrf, "form_token": form_token, "applicant_name": "Pegawai Satu",
            "unit_id": str(seeded["units"]["Bagian Umum dan Keuangan"]),
            "request_date": today_wib().isoformat(), "purpose": "Duplikat",
            "item_id": [str(seeded["items"]["KRT"])], "quantity": ["1"],
        },
        follow_redirects=False,
    )
    assert replay.status_code == 302  # ini adalah pengajuan baru yang sah dengan token baru
    assert _request_count("requests") == 2
    # Kirim sekali lagi token yang sama -> harus ditolak.
    replay2 = pegawai.post(
        "/permintaan/baru",
        data={
            "csrf_token": csrf, "form_token": form_token, "applicant_name": "Pegawai Satu",
            "unit_id": str(seeded["units"]["Bagian Umum dan Keuangan"]),
            "request_date": today_wib().isoformat(), "purpose": "Duplikat kedua",
            "item_id": [str(seeded["items"]["KRT"])], "quantity": ["1"],
        },
        follow_redirects=False,
    )
    assert replay2.status_code == 302
    assert replay2.headers["Location"].endswith("/permintaan/baru")
    assert _request_count("requests") == 2

    # 2) Isolasi data: pegawai lain tidak dapat melihat permintaan ini.
    lain = app.test_client()
    login(lain, "pegawai2")
    assert lain.get(f"/permintaan/{request_id}").status_code == 403
    assert req["code"] not in lain.get("/permintaan/saya").get_data(as_text=True)

    # 3) Persetujuan hanya oleh pejabat berizin.
    perlengkapan = app.test_client()
    login(perlengkapan, "perlengkapan")
    assert perlengkapan.post(f"/persetujuan/{request_id}/putuskan", data={"csrf_token": session_csrf(perlengkapan)}).status_code == 403
    assert query_one("SELECT status FROM requests WHERE id = %s", (request_id,))["status"] == "Pending"

    pejabat = app.test_client()
    login(pejabat, "pejabat")
    # Penolakan wajib beralasan.
    rejected_empty = decide_via_ui(pejabat, request_id, "Ditolak", "   ")
    assert rejected_empty.status_code == 302
    assert query_one("SELECT status FROM requests WHERE id = %s", (request_id,))["status"] == "Pending"
    assert _request_count("approvals", request_id=request_id) == 0

    approved = decide_via_ui(pejabat, request_id, "Disetujui", "Disetujui untuk kegiatan rapat.")
    assert approved.status_code == 302
    assert query_one("SELECT status FROM requests WHERE id = %s", (request_id,))["status"] == "Disetujui"
    approval = query_one("SELECT * FROM approvals WHERE request_id = %s", (request_id,))
    assert approval["decision"] == "Disetujui"
    assert approval["approver_id"] == seeded["users"]["pejabat"]
    assert approval["note"] == "Disetujui untuk kegiatan rapat."
    # Persetujuan tidak mengurangi stok.
    assert _stock("KRT", seeded) == krt_before
    assert _stock("PULPEN", seeded) == pulpen_before
    assert _request_count("stock_transactions", type="OUT") == out_before
    # Permintaan yang sudah diputus tidak lagi menampilkan formulir keputusan.
    detail_after = pejabat.get(f"/permintaan/{request_id}").get_data(as_text=True)
    assert 'name="form_token"' not in detail_after
    assert _request_count("approvals", request_id=request_id) == 1
    assert query_one("SELECT status FROM requests WHERE id = %s", (request_id,))["status"] == "Disetujui"

    # 4) Penyiapan barang oleh admin perlengkapan.
    processed = process_via_ui(perlengkapan, request_id)
    assert processed.status_code == 302
    assert query_one("SELECT status FROM requests WHERE id = %s", (request_id,))["status"] == "Diproses"
    # Belum boleh diserahkan sebelum Diproses -> jika status masih Disetujui, service menolak.
    assert _stock("KRT", seeded) == krt_before

    # 5) Penyerahan: stok berkurang otomatis, status Selesai, transaksi tercatat.
    csrf, form_token = get_handover_token(perlengkapan, request_id)
    handover = perlengkapan.post(
        f"/barang-keluar/{request_id}/serahkan",
        data={
            "csrf_token": csrf, "form_token": form_token, "recipient": "Pegawai Satu",
            "unit_id": str(seeded["units"]["Bagian Umum dan Keuangan"]),
            "trx_date": today_wib().isoformat(), "notes": "Diserahkan di gudang ATK.",
        },
        follow_redirects=False,
    )
    assert handover.status_code == 302
    final = query_one("SELECT * FROM requests WHERE id = %s", (request_id,))
    assert final["status"] == "Selesai"
    assert final["completed_at"] is not None
    assert _stock("KRT", seeded) == krt_before - 2
    assert _stock("PULPEN", seeded) == pulpen_before - 1
    outs = query_all("SELECT * FROM stock_transactions WHERE request_id = %s AND type = 'OUT' ORDER BY id", (request_id,))
    assert len(outs) == 2
    assert {row["item_id"] for row in outs} == {seeded["items"]["KRT"], seeded["items"]["PULPEN"]}
    for row in outs:
        assert row["trx_code"].startswith("TRX-OUT-")
        assert row["recipient"] == "Pegawai Satu"
        assert row["officer_id"] == seeded["users"]["perlengkapan"]
        assert row["stock_before"] - row["quantity"] == row["stock_after"]
        assert row["stock_after"] >= 0
    assert _request_count("stock_transactions", type="OUT") == out_before + 2

    # 6) Kirim ulang penyerahan (token sama maupun baru) tidak mengurangi stok lagi.
    replay_handover = perlengkapan.post(
        f"/barang-keluar/{request_id}/serahkan",
        data={
            "csrf_token": csrf, "form_token": form_token, "recipient": "Pegawai Satu",
            "unit_id": str(seeded["units"]["Bagian Umum dan Keuangan"]),
            "trx_date": today_wib().isoformat(),
        },
        follow_redirects=False,
    )
    assert replay_handover.status_code == 302
    assert _stock("KRT", seeded) == krt_before - 2
    assert _stock("PULPEN", seeded) == pulpen_before - 1
    assert _stock("KRT", seeded) >= 0


def test_request_rejected_has_reason_and_never_reduces_stock(app, seeded):
    pegawai = app.test_client()
    login(pegawai, "pegawai")
    created = create_request_via_ui(pegawai, seeded, [("TINTA", 1)], "Keperluan cetak")
    request_id = int(created.headers["Location"].rstrip("/").split("/")[-1])
    pejabat = app.test_client()
    login(pejabat, "pejabat")
    response = decide_via_ui(pejabat, request_id, "Ditolak", "Stok masih cukup di bagian umum.")
    assert response.status_code == 302
    req = query_one("SELECT * FROM requests WHERE id = %s", (request_id,))
    assert req["status"] == "Ditolak"
    assert req["decision_note"] == "Stok masih cukup di bagian umum."
    assert _stock("TINTA", seeded) == 6
    assert _request_count("stock_transactions", request_id=request_id) == 0
    # Permintaan ditolak tidak dapat diproses menjadi Diproses.
    perlengkapan = app.test_client()
    login(perlengkapan, "perlengkapan")
    process_via_ui(perlengkapan, request_id)
    assert query_one("SELECT status FROM requests WHERE id = %s", (request_id,))["status"] == "Ditolak"


def test_handover_is_atomic_when_stock_becomes_insufficient(app, seeded):
    pegawai = app.test_client()
    login(pegawai, "pegawai")
    pejabat = app.test_client()
    login(pejabat, "pejabat")
    admin = app.test_client()
    login(admin, "perlengkapan")

    # Dua permintaan untuk barang MAP (stok awal 4): A minta 4, B minta 2.
    req_a = create_request_via_ui(pegawai, seeded, [("MAP", 4)], "Kebutuhan A")
    id_a = int(req_a.headers["Location"].rstrip("/").split("/")[-1])
    req_b = create_request_via_ui(pegawai, seeded, [("MAP", 2)], "Kebutuhan B")
    id_b = int(req_b.headers["Location"].rstrip("/").split("/")[-1])
    assert id_a != id_b  # sistem mencegah penggabungan diam-diam

    for rid in (id_a, id_b):
        decide_via_ui(pejabat, rid, "Disetujui", "Disetujui.")
        process_via_ui(admin, rid)
        assert query_one("SELECT status FROM requests WHERE id = %s", (rid,))["status"] == "Diproses"

    # Buka formulir penyerahan B saat stok masih cukup, lalu serahkan A lebih dulu.
    csrf_b, token_b = get_handover_token(admin, id_b)
    csrf_a, token_a = get_handover_token(admin, id_a)
    unit_id = str(seeded["units"]["Bagian Umum dan Keuangan"])
    ok_a = admin.post(
        f"/barang-keluar/{id_a}/serahkan",
        data={"csrf_token": csrf_a, "form_token": token_a, "recipient": "Pegawai Satu", "unit_id": unit_id, "trx_date": today_wib().isoformat()},
        follow_redirects=False,
    )
    assert ok_a.status_code == 302
    assert _stock("MAP", seeded) == 0
    assert query_one("SELECT status FROM requests WHERE id = %s", (id_a,))["status"] == "Selesai"

    # Penyerahan B sekarang harus gagal total: stok tetap 0, status tetap Diproses, tanpa transaksi OUT B.
    out_before = _request_count("stock_transactions", type="OUT")
    fail_b = admin.post(
        f"/barang-keluar/{id_b}/serahkan",
        data={"csrf_token": csrf_b, "form_token": token_b, "recipient": "Pegawai Satu", "unit_id": unit_id, "trx_date": today_wib().isoformat()},
        follow_redirects=True,
    )
    assert fail_b.status_code == 200
    assert "Stok tidak mencukupi" in fail_b.get_data(as_text=True)
    assert _stock("MAP", seeded) == 0
    assert query_one("SELECT status FROM requests WHERE id = %s", (id_b,))["status"] == "Diproses"
    assert _request_count("stock_transactions", type="OUT") == out_before
    assert _request_count("stock_transactions", request_id=id_b) == 0

    # Tambah stok, lalu penyerahan B berhasil.
    token = session_csrf(admin)
    admin.get("/barang-masuk")
    token = session_csrf(admin)
    _, html, csrf_in, form_token = get_with_tokens(admin, "/barang-masuk")
    add = admin.post(
        "/barang-masuk",
        data={
            "csrf_token": csrf_in, "form_token": form_token, "item_id": str(seeded["items"]["MAP"]),
            "quantity": "3", "trx_date": today_wib().isoformat(), "source": "Pembelian pengujian", "notes": "",
        },
        follow_redirects=False,
    )
    assert add.status_code == 302
    assert _stock("MAP", seeded) == 3
    csrf_b2, token_b2 = get_handover_token(admin, id_b)
    ok_b = admin.post(
        f"/barang-keluar/{id_b}/serahkan",
        data={"csrf_token": csrf_b2, "form_token": token_b2, "recipient": "Pegawai Satu", "unit_id": unit_id, "trx_date": today_wib().isoformat()},
        follow_redirects=False,
    )
    assert ok_b.status_code == 302
    assert _stock("MAP", seeded) == 1
    assert query_one("SELECT status FROM requests WHERE id = %s", (id_b,))["status"] == "Selesai"


# ---------------------------------------------------------------------------
# Stok, barang, kategori
# ---------------------------------------------------------------------------
def test_stock_in_updates_stock_and_rejects_duplicate_or_invalid(app, seeded):
    admin = app.test_client()
    login(admin, "perlengkapan")
    before = _stock("PULPEN", seeded)
    in_before = _request_count("stock_transactions", type="IN")

    _, html, csrf, form_token = get_with_tokens(admin, "/barang-masuk")
    payload = {
        "csrf_token": csrf, "form_token": form_token, "item_id": str(seeded["items"]["PULPEN"]),
        "quantity": "5", "trx_date": today_wib().isoformat(), "source": "Pengadaan triwulan IV", "notes": "Nomor dokumen 001",
    }
    response = admin.post("/barang-masuk", data=payload, follow_redirects=False)
    assert response.status_code == 302
    assert _stock("PULPEN", seeded) == before + 5
    trx = query_one("SELECT * FROM stock_transactions WHERE type = 'IN' ORDER BY id DESC LIMIT 1")
    assert trx["trx_code"].startswith("TRX-IN-")
    assert int(trx["stock_before"]) == before and int(trx["stock_after"]) == before + 5
    assert trx["source"] == "Pengadaan triwulan IV"
    assert trx["officer_id"] == seeded["users"]["perlengkapan"]
    assert _request_count("stock_transactions", type="IN") == in_before + 1

    # Kirim ulang token yang sama -> diabaikan.
    replay = admin.post("/barang-masuk", data=payload, follow_redirects=False)
    assert replay.status_code == 302
    assert _stock("PULPEN", seeded) == before + 5
    assert _request_count("stock_transactions", type="IN") == in_before + 1

    # Jumlah 0 / negatif dan tanggal masa depan ditolak.
    _, html, csrf, form_token = get_with_tokens(admin, "/barang-masuk")
    invalid = admin.post(
        "/barang-masuk",
        data={
            "csrf_token": csrf, "form_token": form_token, "item_id": str(seeded["items"]["PULPEN"]),
            "quantity": "0", "trx_date": today_wib().isoformat(), "source": "Salah",
        },
        follow_redirects=True,
    )
    assert "minimal 1" in invalid.get_data(as_text=True)
    assert _stock("PULPEN", seeded) == before + 5

    _, html, csrf, form_token = get_with_tokens(admin, "/barang-masuk")
    future = admin.post(
        "/barang-masuk",
        data={
            "csrf_token": csrf, "form_token": form_token, "item_id": str(seeded["items"]["PULPEN"]),
            "quantity": "2", "trx_date": (today_wib() + timedelta(days=2)).isoformat(), "source": "Salah tanggal",
        },
        follow_redirects=False,
    )
    assert future.status_code == 302
    assert _stock("PULPEN", seeded) == before + 5


def test_item_and_category_crud_with_validation(app, seeded):
    admin = app.test_client()
    login(admin, "perlengkapan")
    csrf = session_csrf(admin)

    # Tambah barang dengan stok awal -> tercatat sebagai transaksi barang masuk.
    add = admin.post(
        "/barang",
        data={
            "csrf_token": csrf, "code": "NEW-001", "name": "Barang Baru Uji", "category_id": str(seeded["categories"]["Alat Tulis"]),
            "unit": "Pcs", "min_stock": "2", "stock": "7", "description": "Barang baru untuk pengujian", "is_active": "1",
        },
        follow_redirects=False,
    )
    assert add.status_code == 302
    item = query_one("SELECT * FROM items WHERE code = 'NEW-001'")
    assert item is not None and int(item["stock"]) == 7 and int(item["min_stock"]) == 2
    opening = query_one("SELECT * FROM stock_transactions WHERE item_id = %s AND type = 'IN'", (item["id"],))
    assert opening is not None and int(opening["quantity"]) == 7 and opening["source"] == "Saldo awal"

    # Kode ganda ditolak.
    admin.get("/barang")
    csrf = session_csrf(admin)
    duplicate = admin.post(
        "/barang",
        data={
            "csrf_token": csrf, "code": "NEW-001", "name": "Duplikat", "category_id": str(seeded["categories"]["Alat Tulis"]),
            "unit": "Pcs", "min_stock": "1", "stock": "1", "description": "", "is_active": "1",
        },
        follow_redirects=True,
    )
    assert "sudah digunakan" in duplicate.get_data(as_text=True)

    # Edit tidak boleh mengubah stok langsung.
    admin.get("/barang")
    csrf = session_csrf(admin)
    edit = admin.post(
        f"/barang/{item['id']}/edit",
        data={
            "csrf_token": csrf, "code": "NEW-001", "name": "Barang Baru Diubah", "category_id": str(seeded["categories"]["Alat Tulis"]),
            "unit": "Pcs", "min_stock": "3", "stock": "999", "description": "Diubah", "is_active": "1",
        },
        follow_redirects=False,
    )
    assert edit.status_code == 302
    updated = query_one("SELECT * FROM items WHERE id = %s", (item["id"],))
    assert updated["name"] == "Barang Baru Diubah"
    assert int(updated["stock"]) == 7
    assert int(updated["min_stock"]) == 3

    # Barang yang sudah memiliki riwayat transaksi (termasuk saldo awal) tidak boleh dihapus.
    admin.get("/barang")
    csrf = session_csrf(admin)
    blocked = admin.post(f"/barang/{item['id']}/hapus", data={"csrf_token": csrf}, follow_redirects=True)
    assert "tidak dapat dihapus" in blocked.get_data(as_text=True)
    assert query_one("SELECT id FROM items WHERE id = %s", (item["id"],)) is not None

    admin.get("/barang")
    csrf = session_csrf(admin)
    blocked_krt = admin.post(f"/barang/{seeded['items']['KRT']}/hapus", data={"csrf_token": csrf}, follow_redirects=True)
    assert "tidak dapat dihapus" in blocked_krt.get_data(as_text=True)
    assert query_one("SELECT id FROM items WHERE id = %s", (seeded["items"]["KRT"],)) is not None

    # Barang baru tanpa riwayat (stok 0) boleh dihapus.
    admin.get("/barang")
    csrf = session_csrf(admin)
    admin.post(
        "/barang",
        data={
            "csrf_token": csrf, "code": "NEW-002", "name": "Barang Tanpa Riwayat", "category_id": str(seeded["categories"]["Alat Tulis"]),
            "unit": "Pcs", "min_stock": "1", "stock": "0", "description": "", "is_active": "1",
        },
        follow_redirects=False,
    )
    disposable = query_one("SELECT id FROM items WHERE code = 'NEW-002'")
    assert disposable is not None
    admin.get("/barang")
    csrf = session_csrf(admin)
    delete = admin.post(f"/barang/{disposable['id']}/hapus", data={"csrf_token": csrf}, follow_redirects=False)
    assert delete.status_code == 302
    assert query_one("SELECT id FROM items WHERE id = %s", (disposable["id"],)) is None

    # Kategori: tambah, edit, hapus yang kosong; kategori terpakai tidak dapat dihapus.
    admin.get("/kategori")
    csrf = session_csrf(admin)
    admin.post("/kategori", data={"csrf_token": csrf, "name": "Kategori Uji", "description": "Sementara"}, follow_redirects=False)
    cat = query_one("SELECT * FROM categories WHERE name = 'Kategori Uji'")
    assert cat is not None
    admin.get("/kategori")
    csrf = session_csrf(admin)
    admin.post(f"/kategori/{cat['id']}/edit", data={"csrf_token": csrf, "name": "Kategori Uji Diubah", "description": "Ubah"}, follow_redirects=False)
    assert query_one("SELECT name FROM categories WHERE id = %s", (cat["id"],))["name"] == "Kategori Uji Diubah"
    admin.get("/kategori")
    csrf = session_csrf(admin)
    admin.post(f"/kategori/{cat['id']}/hapus", data={"csrf_token": csrf}, follow_redirects=False)
    assert query_one("SELECT id FROM categories WHERE id = %s", (cat["id"],)) is None

    admin.get("/kategori")
    csrf = session_csrf(admin)
    in_use = admin.post(f"/kategori/{seeded['categories']['Alat Tulis']}/hapus", data={"csrf_token": csrf}, follow_redirects=True)
    assert "masih digunakan" in in_use.get_data(as_text=True)
    assert query_one("SELECT id FROM categories WHERE id = %s", (seeded["categories"]["Alat Tulis"],)) is not None


def test_catalog_and_request_form_block_out_of_stock_items(app, seeded):
    pegawai = app.test_client()
    login(pegawai, "pegawai")
    catalog = pegawai.get("/katalog?status=habis").get_data(as_text=True)
    assert "Barang Habis Uji" in catalog
    assert "Habis" in catalog

    # Barang habis tidak muncul sebagai pilihan pada formulir permintaan.
    _, html, csrf, form_token = get_with_tokens(pegawai, "/permintaan/baru")
    assert f'value="{seeded["items"]["HABIS"]}" data-stock' not in html
    assert "Barang Habis Uji (Pcs)" in html  # tetap diinformasikan sebagai stok habis

    # Memaksa POST barang habis ditolak di backend.
    response = pegawai.post(
        "/permintaan/baru",
        data={
            "csrf_token": csrf, "form_token": form_token, "applicant_name": "Pegawai Satu",
            "unit_id": str(seeded["units"]["Bagian Umum dan Keuangan"]),
            "request_date": today_wib().isoformat(), "purpose": "Coba barang habis",
            "item_id": [str(seeded["items"]["HABIS"])], "quantity": ["1"],
        },
        follow_redirects=False,
    )
    assert response.status_code == 400
    assert "habis" in response.get_data(as_text=True).lower()
    assert _request_count("requests") == 0

    # Jumlah melebihi stok juga ditolak di backend.
    _, html, csrf, form_token = get_with_tokens(pegawai, "/permintaan/baru")
    over = pegawai.post(
        "/permintaan/baru",
        data={
            "csrf_token": csrf, "form_token": form_token, "applicant_name": "Pegawai Satu",
            "unit_id": str(seeded["units"]["Bagian Umum dan Keuangan"]),
            "request_date": today_wib().isoformat(), "purpose": "Coba melebihi stok",
            "item_id": [str(seeded["items"]["MAP"])], "quantity": ["99"],
        },
        follow_redirects=False,
    )
    assert over.status_code == 400
    assert "melebihi stok" in over.get_data(as_text=True).lower()
    assert _request_count("requests") == 0


# ---------------------------------------------------------------------------
# Laporan, hak akses, pengaturan
# ---------------------------------------------------------------------------
def test_reports_and_exports_pdf_excel(app, seeded):
    admin = app.test_client()
    login(admin, "perlengkapan")
    kinds = ["stok", "masuk", "keluar", "permintaan", "disetujui", "ditolak", "penggunaan"]
    for kind in kinds:
        page = admin.get(f"/laporan?jenis={kind}&dari=2026-01-01&sampai=2026-12-31")
        assert page.status_code == 200, kind
        assert "Laporan" in page.get_data(as_text=True)

        pdf = admin.get(f"/laporan/pdf?jenis={kind}&dari=2026-01-01&sampai=2026-12-31")
        assert pdf.status_code == 200
        assert pdf.mimetype == "application/pdf"
        assert pdf.data.startswith(b"%PDF-")
        assert len(pdf.data) > 20_000

        excel = admin.get(f"/laporan/excel?jenis={kind}&dari=2026-01-01&sampai=2026-12-31")
        assert excel.status_code == 200
        assert excel.data.startswith(b"PK")
        workbook = load_workbook(io.BytesIO(excel.data))
        assert len(workbook.sheetnames) == 2
        assert workbook.sheetnames[1] == "Ringkasan"
        assert workbook.active.max_row >= 6

    # Filter pencarian laporan tetap berjalan.
    filtered = admin.get("/laporan?jenis=permintaan&kategori=%s&unit=%s&barang=%s" % (
        seeded["categories"]["Alat Tulis"], seeded["units"]["Bagian Umum dan Keuangan"], seeded["items"]["PULPEN"],
    ))
    assert filtered.status_code == 200

    # Pejabat tanpa izin laporan tidak dapat mengunduh.
    pejabat = app.test_client()
    login(pejabat, "pejabat")
    assert pejabat.get("/laporan").status_code == 403
    assert pejabat.get("/laporan/pdf?jenis=stok").status_code == 403
    assert pejabat.get("/laporan/excel?jenis=stok").status_code == 403


def test_role_permissions_can_be_changed_and_are_enforced(app, seeded):
    # Siapkan satu permintaan Pending.
    pegawai = app.test_client()
    login(pegawai, "pegawai")
    created = create_request_via_ui(pegawai, seeded, [("KRT", 1)], "Uji hak akses")
    request_id = int(created.headers["Location"].rstrip("/").split("/")[-1])

    admin = app.test_client()
    login(admin, "adminsistem")
    role_id = seeded["roles"]["admin_perlengkapan"]
    base_perms = seeded["role_perms"]["admin_perlengkapan"]

    admin.get("/hak-akses")
    csrf = session_csrf(admin)
    grant = admin.post(
        f"/hak-akses/{role_id}",
        data={"csrf_token": csrf, "permissions": base_perms + ["approvals.view", "approvals.decide"]},
        follow_redirects=False,
    )
    assert grant.status_code == 302
    assert "approvals.decide" in query_one("SELECT permissions FROM roles WHERE id = %s", (role_id,))["permissions"]

    # Setelah diberi izin oleh administrator sistem, admin perlengkapan dapat memutuskan.
    perlengkapan = app.test_client()
    assert login(perlengkapan, "perlengkapan").headers["Location"] in ("/admin", "/persetujuan")
    assert perlengkapan.get("/persetujuan").status_code == 200
    decision = decide_via_ui(perlengkapan, request_id, "Disetujui", "Diberi kewenangan sementara.")
    assert decision.status_code == 302
    assert query_one("SELECT status FROM requests WHERE id = %s", (request_id,))["status"] == "Disetujui"
    assert query_one("SELECT approver_id FROM approvals WHERE request_id = %s", (request_id,))["approver_id"] == seeded["users"]["perlengkapan"]

    # Izin inti administrator sistem tidak dapat dicabut.
    admin.get("/hak-akses")
    csrf = session_csrf(admin)
    core = seeded["role_perms"]["admin_sistem"]
    without_core = [p for p in core if p != "roles.manage"]
    admin.post(
        f"/hak-akses/{seeded['roles']['admin_sistem']}",
        data={"csrf_token": csrf, "permissions": without_core},
        follow_redirects=False,
    )
    still = query_one("SELECT permissions FROM roles WHERE id = %s", (seeded["roles"]["admin_sistem"],))["permissions"]
    assert "roles.manage" in still


def test_settings_logo_and_user_management(app, seeded):
    admin = app.test_client()
    login(admin, "adminsistem")

    # Ubah identitas aplikasi.
    admin.get("/pengaturan")
    csrf = session_csrf(admin)
    response = admin.post(
        "/pengaturan",
        data={
            "csrf_token": csrf, "action": "general", "app_name": "MahkamahJanthoATK Uji",
            "app_tagline": "Tagline uji", "institution_name": "Mahkamah Syar'iyah Jantho",
            "institution_address": "Jantho, Aceh Besar", "institution_phone": "0651-000000",
            "institution_email": "info@contoh.go.id", "institution_website": "",
            "footer_text": "Footer uji",
        },
        follow_redirects=False,
    )
    assert response.status_code == 302
    assert query_one("SELECT setting_value FROM settings WHERE setting_key = 'app_name'")["setting_value"] == "MahkamahJanthoATK Uji"
    assert "MahkamahJanthoATK Uji" in app.test_client().get("/login").get_data(as_text=True)

    # Unggah logo valid, lalu kembalikan ke logo resmi bawaan.
    buffer = io.BytesIO()
    Image.new("RGBA", (80, 100), (7, 93, 55, 255)).save(buffer, format="PNG")
    buffer.seek(0)
    admin.get("/pengaturan")
    csrf = session_csrf(admin)
    upload = admin.post(
        "/pengaturan",
        data={"csrf_token": csrf, "action": "logo", "logo": (buffer, "logo-uji.png")},
        content_type="multipart/form-data",
        follow_redirects=False,
    )
    assert upload.status_code == 302
    logo_path = query_one("SELECT setting_value FROM settings WHERE setting_key = 'logo_path'")["setting_value"]
    assert logo_path.startswith("uploads/logo_")
    uploaded_file = app.static_folder + "/" + logo_path
    assert __import__("os").path.exists(uploaded_file)

    # Berkas bukan gambar ditolak.
    admin.get("/pengaturan")
    csrf = session_csrf(admin)
    bad_upload = admin.post(
        "/pengaturan",
        data={"csrf_token": csrf, "action": "logo", "logo": (io.BytesIO(b"bukan gambar"), "palsu.png")},
        content_type="multipart/form-data",
        follow_redirects=True,
    )
    assert "harus berupa gambar" in bad_upload.get_data(as_text=True)
    assert query_one("SELECT setting_value FROM settings WHERE setting_key = 'logo_path'")["setting_value"] == logo_path

    admin.get("/pengaturan")
    csrf = session_csrf(admin)
    reset = admin.post("/pengaturan", data={"csrf_token": csrf, "action": "logo_reset"}, follow_redirects=False)
    assert reset.status_code == 302
    assert query_one("SELECT setting_value FROM settings WHERE setting_key = 'logo_path'")["setting_value"] == "img/logo.png"
    assert not __import__("os").path.exists(uploaded_file)

    # Tambah pengguna baru dengan peran Pegawai.
    admin.get("/pengguna")
    csrf = session_csrf(admin)
    created = admin.post(
        "/pengguna",
        data={
            "csrf_token": csrf, "username": "pegawai.tambahan", "full_name": "Pegawai Tambahan",
            "nip": "200001012020011001", "unit_id": str(seeded["units"]["Kepaniteraan"]),
            "role_id": str(seeded["roles"]["pegawai"]), "password": "PenggunaBaru#2026", "is_active": "1",
        },
        follow_redirects=False,
    )
    assert created.status_code == 302
    new_user = query_one("SELECT * FROM users WHERE username = 'pegawai.tambahan'")
    assert new_user is not None and new_user["is_active"] == 1
    new_client = app.test_client()
    assert login(new_client, "pegawai.tambahan", "PenggunaBaru#2026").headers["Location"] == "/pegawai"

    # Nonaktifkan akun baru -> tidak dapat login.
    admin.get("/pengguna")
    csrf = session_csrf(admin)
    admin.post(
        f"/pengguna/{new_user['id']}/edit",
        data={
            "csrf_token": csrf, "username": "pegawai.tambahan", "full_name": "Pegawai Tambahan",
            "nip": "200001012020011001", "unit_id": str(seeded["units"]["Kepaniteraan"]),
            "role_id": str(seeded["roles"]["pegawai"]), "password": "",
        },
        follow_redirects=False,
    )
    assert int(query_one("SELECT is_active FROM users WHERE id = %s", (new_user["id"],))["is_active"]) == 0
    blocked = app.test_client()
    failed = login(blocked, "pegawai.tambahan", "PenggunaBaru#2026")
    assert failed.status_code == 200
    assert "Username atau password tidak sesuai." in failed.get_data(as_text=True)

    # Admin tidak dapat menonaktifkan atau menurunkan peran akun sendiri.
    admin.get("/pengguna")
    csrf = session_csrf(admin)
    admin.post(
        f"/pengguna/{seeded['users']['adminsistem']}/edit",
        data={
            "csrf_token": csrf, "username": "adminsistem", "full_name": "Admin Sistem Uji", "nip": "",
            "unit_id": "", "role_id": str(seeded["roles"]["pegawai"]), "is_active": "1",
        },
        follow_redirects=False,
    )
    own = query_one("SELECT role_id, is_active FROM users WHERE id = %s", (seeded["users"]["adminsistem"],))
    assert int(own["role_id"]) == seeded["roles"]["admin_sistem"] and int(own["is_active"]) == 1

    # Akun tanpa riwayat dapat dihapus; akun dengan riwayat tidak.
    admin.get("/pengguna")
    csrf = session_csrf(admin)
    admin.post(f"/pengguna/{new_user['id']}/hapus", data={"csrf_token": csrf}, follow_redirects=False)
    assert query_one("SELECT id FROM users WHERE id = %s", (new_user["id"],)) is None

    admin.get("/pengguna")
    csrf = session_csrf(admin)
    blocked_delete = admin.post(f"/pengguna/{seeded['users']['perlengkapan']}/hapus", data={"csrf_token": csrf}, follow_redirects=True)
    assert "Nonaktifkan akun" in blocked_delete.get_data(as_text=True)
    assert query_one("SELECT id FROM users WHERE id = %s", (seeded["users"]["perlengkapan"],)) is not None


def test_admin_pages_render_and_activity_logs_recorded(app, seeded):
    admin = app.test_client()
    login(admin, "adminsistem")
    for path in ["/sistem", "/pengguna", "/hak-akses", "/unit-kerja", "/pengaturan", "/log-aktivitas", "/profil"]:
        assert admin.get(path).status_code == 200, path
    logs = admin.get("/log-aktivitas?aksi=LOGIN").get_data(as_text=True)
    assert "LOGIN" in logs or "Login" in logs
    assert "adminsistem" in logs
