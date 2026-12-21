"""Layanan inti: permintaan ATK, persetujuan, dan transaksi stok yang atomik."""
from __future__ import annotations

from datetime import date
from uuid import uuid4

from .db import transaction
from .utils import log_activity, now_wib, today_wib

MAX_LINES = 30
MAX_QTY = 1_000_000


class ServiceError(Exception):
    """Kesalahan aturan bisnis yang aman ditampilkan kepada pengguna."""


# ---------------------------------------------------------------------------
# Permintaan ATK
# ---------------------------------------------------------------------------
def create_request(actor: dict, data: dict) -> dict:
    """Buat permintaan multi-barang berstatus Pending tanpa mengurangi stok."""
    applicant_name = (data.get("applicant_name") or "").strip()
    applicant_nip = (data.get("applicant_nip") or "").strip()
    purpose = (data.get("purpose") or "").strip()
    notes = (data.get("notes") or "").strip()
    request_date: date = data["request_date"]
    unit_id = data.get("unit_id")
    lines = data.get("lines") or []

    if not applicant_name or len(applicant_name) > 100:
        raise ServiceError("Nama pegawai wajib diisi (maksimal 100 karakter).")
    if len(applicant_nip) > 30:
        raise ServiceError("NIP maksimal 30 karakter.")
    if not isinstance(unit_id, int):
        raise ServiceError("Pilih unit kerja yang valid.")
    if not purpose or len(purpose) > 500:
        raise ServiceError("Keperluan wajib diisi (maksimal 500 karakter).")
    if len(notes) > 500:
        raise ServiceError("Keterangan tambahan maksimal 500 karakter.")
    if not lines:
        raise ServiceError("Tambahkan minimal satu barang yang diminta.")
    if len(lines) > MAX_LINES:
        raise ServiceError(f"Maksimal {MAX_LINES} jenis barang dalam satu permintaan.")

    cleaned: list[tuple[int, int]] = []
    seen: set[int] = set()
    for line in lines:
        item_id = line.get("item_id")
        qty = line.get("quantity")
        if not isinstance(item_id, int) or not isinstance(qty, int):
            raise ServiceError("Barang dan jumlah permintaan harus berupa angka yang valid.")
        if qty < 1 or qty > MAX_QTY:
            raise ServiceError("Jumlah permintaan minimal 1 dan harus berupa bilangan bulat.")
        if item_id in seen:
            raise ServiceError("Barang yang sama tidak boleh dipilih lebih dari sekali dalam satu permintaan.")
        seen.add(item_id)
        cleaned.append((item_id, qty))

    placeholders = ",".join(["%s"] * len(cleaned))
    with transaction() as cur:
        cur.execute("SELECT id, name FROM units WHERE id = %s", (unit_id,))
        unit = cur.fetchone()
        if not unit:
            raise ServiceError("Unit kerja yang dipilih tidak ditemukan.")

        cur.execute(
            f"""SELECT id, code, name, unit, stock, min_stock, is_active
                FROM items WHERE id IN ({placeholders}) FOR UPDATE""",
            [item_id for item_id, _ in cleaned],
        )
        items = {row["id"]: row for row in cur.fetchall()}
        if len(items) != len(cleaned):
            raise ServiceError("Salah satu barang yang dipilih tidak ditemukan.")

        for item_id, qty in cleaned:
            item = items[item_id]
            if not item["is_active"]:
                raise ServiceError(f"Barang {item['name']} sedang tidak aktif dan tidak dapat diminta.")
            if item["stock"] <= 0:
                raise ServiceError(f"Stok {item['name']} habis. Barang ini tidak dapat diminta.")
            if qty > item["stock"]:
                raise ServiceError(
                    f"Jumlah {item['name']} yang diminta ({qty} {item['unit']}) melebihi stok tersedia ({item['stock']} {item['unit']})."
                )

        temp_code = "TMP-" + uuid4().hex[:20]
        cur.execute(
            """INSERT INTO requests
               (code, applicant_id, applicant_name, applicant_nip, unit_id, unit_name, request_date,
                purpose, notes, status, created_at, updated_at)
               VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, 'Pending', %s, %s)""",
            (
                temp_code, actor["id"], applicant_name, applicant_nip or None, unit_id, unit["name"],
                request_date, purpose, notes or None, now_wib(), now_wib(),
            ),
        )
        request_id = cur.lastrowid
        code = f"REQ-{request_date:%Y%m%d}-{request_id:04d}"
        cur.execute("UPDATE requests SET code = %s WHERE id = %s", (code, request_id))

        for item_id, qty in cleaned:
            item = items[item_id]
            cur.execute(
                """INSERT INTO request_details
                   (request_id, item_id, item_code, item_name, unit, quantity, created_at)
                   VALUES (%s, %s, %s, %s, %s, %s, %s)""",
                (request_id, item_id, item["code"], item["name"], item["unit"], qty, now_wib()),
            )

        log_activity(
            cur, "PERMINTAAN_DIBUAT",
            f"Permintaan {code} dibuat dengan {len(cleaned)} jenis barang.",
            actor=actor,
        )
    return {"id": request_id, "code": code}


def decide_request(request_id: int, actor: dict, decision: str, note: str) -> dict:
    """Setujui atau tolak permintaan Pending. Tidak mengubah stok."""
    decision = (decision or "").strip()
    note = (note or "").strip()
    if decision not in ("Disetujui", "Ditolak"):
        raise ServiceError("Keputusan tidak valid.")
    if len(note) > 500:
        raise ServiceError("Catatan keputusan maksimal 500 karakter.")
    if decision == "Ditolak" and not note:
        raise ServiceError("Alasan penolakan wajib diisi.")

    with transaction() as cur:
        cur.execute("SELECT id, code, status FROM requests WHERE id = %s FOR UPDATE", (request_id,))
        req = cur.fetchone()
        if not req:
            raise ServiceError("Permintaan tidak ditemukan.")
        if req["status"] != "Pending":
            raise ServiceError(f"Permintaan {req['code']} sudah diputuskan sebelumnya (status: {req['status']}).")

        now = now_wib()
        cur.execute(
            """INSERT INTO approvals (request_id, approver_id, approver_name, decision, note, created_at)
               VALUES (%s, %s, %s, %s, %s, %s)""",
            (request_id, actor["id"], actor["full_name"], decision, note or None, now),
        )
        cur.execute(
            """UPDATE requests
               SET status = %s, decision_note = %s, approved_at = %s, updated_at = %s
               WHERE id = %s""",
            (decision, note or None, now, now, request_id),
        )
        log_activity(cur, "PERSETUJUAN", f"Permintaan {req['code']} {decision.lower()} oleh {actor['full_name']}.", actor=actor)
        if note:
            log_activity(cur, "CATATAN_PERSETUJUAN", f"Catatan untuk {req['code']}: {note}", actor=actor)
    return {"id": request_id, "code": req["code"], "status": decision}


def mark_processing(request_id: int, actor: dict) -> dict:
    """Ubah permintaan Disetujui menjadi Diproses (barang sedang disiapkan)."""
    with transaction() as cur:
        cur.execute("SELECT id, code, status FROM requests WHERE id = %s FOR UPDATE", (request_id,))
        req = cur.fetchone()
        if not req:
            raise ServiceError("Permintaan tidak ditemukan.")
        if req["status"] == "Diproses":
            raise ServiceError(f"Permintaan {req['code']} sudah dalam proses penyiapan.")
        if req["status"] != "Disetujui":
            raise ServiceError("Hanya permintaan berstatus Disetujui yang dapat diproses.")
        now = now_wib()
        cur.execute(
            "UPDATE requests SET status = 'Diproses', processed_at = %s, updated_at = %s WHERE id = %s",
            (now, now, request_id),
        )
        log_activity(cur, "PERMINTAAN_DIPROSES", f"Permintaan {req['code']} mulai disiapkan.", actor=actor)
    return {"id": request_id, "code": req["code"]}


# ---------------------------------------------------------------------------
# Stok dan transaksi
# ---------------------------------------------------------------------------
def record_stock_in(actor: dict, item_id: int, qty: int, trx_date: date, source: str, notes: str = "") -> dict:
    """Catat barang masuk dan tambah stok secara atomik."""
    source = (source or "").strip()
    notes = (notes or "").strip()
    if not isinstance(item_id, int):
        raise ServiceError("Barang yang dipilih tidak valid.")
    if not isinstance(qty, int) or qty < 1 or qty > MAX_QTY:
        raise ServiceError("Jumlah barang masuk minimal 1 dan harus berupa bilangan bulat.")
    if trx_date > today_wib():
        raise ServiceError("Tanggal barang masuk tidak boleh melebihi hari ini.")
    if not source or len(source) > 150:
        raise ServiceError("Sumber barang wajib diisi (maksimal 150 karakter).")
    if len(notes) > 500:
        raise ServiceError("Keterangan maksimal 500 karakter.")

    with transaction() as cur:
        cur.execute(
            "SELECT id, code, name, unit, stock, is_active FROM items WHERE id = %s FOR UPDATE",
            (item_id,),
        )
        item = cur.fetchone()
        if not item:
            raise ServiceError("Barang tidak ditemukan.")
        if not item["is_active"]:
            raise ServiceError("Barang nonaktif tidak dapat dicatat barang masuknya. Aktifkan barang terlebih dahulu.")
        before = int(item["stock"])
        after = before + qty
        now = now_wib()
        temp_code = "TMP-" + uuid4().hex[:20]
        cur.execute(
            """INSERT INTO stock_transactions
               (trx_code, type, item_id, item_code, item_name, unit, quantity, stock_before, stock_after,
                trx_date, trx_at, source, notes, officer_id, officer_name, created_at)
               VALUES (%s, 'IN', %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)""",
            (
                temp_code, item_id, item["code"], item["name"], item["unit"], qty, before, after,
                trx_date, now, source, notes or None, actor["id"], actor["full_name"], now,
            ),
        )
        trx_id = cur.lastrowid
        code = f"TRX-IN-{trx_date:%Y%m%d}-{trx_id:05d}"
        cur.execute("UPDATE stock_transactions SET trx_code = %s WHERE id = %s", (code, trx_id))
        cur.execute(
            "UPDATE items SET stock = %s, updated_at = %s WHERE id = %s",
            (after, now, item_id),
        )
        log_activity(
            cur, "BARANG_MASUK",
            f"{code}: {item['name']} +{qty} {item['unit']} dari {source} (stok {before} menjadi {after}).",
            actor=actor,
        )
    return {"id": trx_id, "code": code, "item_name": item["name"], "after": after}


def handover_request(request_id: int, actor: dict, recipient: str, unit_id: int, trx_date: date, notes: str = "") -> dict:
    """Serahkan barang untuk permintaan Diproses, kurangi stok, dan selesaikan permintaan.

    Semua perubahan terjadi dalam satu transaksi database. Bila satu barang saja
    stoknya tidak cukup, seluruh perubahan dibatalkan (tidak ada stok negatif).
    """
    recipient = (recipient or "").strip()
    notes = (notes or "").strip()
    if not recipient or len(recipient) > 100:
        raise ServiceError("Nama penerima wajib diisi (maksimal 100 karakter).")
    if not isinstance(unit_id, int):
        raise ServiceError("Unit kerja penerima tidak valid.")
    if trx_date > today_wib():
        raise ServiceError("Tanggal penyerahan tidak boleh melebihi hari ini.")
    if len(notes) > 500:
        raise ServiceError("Keterangan maksimal 500 karakter.")

    with transaction() as cur:
        cur.execute("SELECT id, code, status FROM requests WHERE id = %s FOR UPDATE", (request_id,))
        req = cur.fetchone()
        if not req:
            raise ServiceError("Permintaan tidak ditemukan.")
        if req["status"] == "Selesai":
            raise ServiceError(f"Permintaan {req['code']} sudah diserahkan sebelumnya.")
        if req["status"] != "Diproses":
            raise ServiceError("Permintaan harus berstatus Diproses sebelum barang diserahkan.")
        cur.execute("SELECT id, name FROM units WHERE id = %s", (unit_id,))
        unit = cur.fetchone()
        if not unit:
            raise ServiceError("Unit kerja penerima tidak ditemukan.")

        cur.execute(
            """SELECT rd.id AS detail_id, rd.item_id, rd.item_name, rd.unit, rd.quantity,
                      i.stock, i.is_active
               FROM request_details rd
               JOIN items i ON i.id = rd.item_id
               WHERE rd.request_id = %s
               ORDER BY rd.id
               FOR UPDATE""",
            (request_id,),
        )
        details = list(cur.fetchall())
        if not details:
            raise ServiceError("Permintaan tidak memiliki detail barang.")

        shortages = [
            f"{row['item_name']} (diminta {row['quantity']} {row['unit']}, tersedia {row['stock']} {row['unit']})"
            for row in details if int(row["stock"]) < int(row["quantity"])
        ]
        if shortages:
            raise ServiceError(
                "Stok tidak mencukupi untuk penyerahan: " + "; ".join(shortages) + ". Tambah stok terlebih dahulu."
            )

        now = now_wib()
        codes: list[str] = []
        for row in details:
            qty = int(row["quantity"])
            before = int(row["stock"])
            after = before - qty
            temp_code = "TMP-" + uuid4().hex[:20]
            cur.execute(
                """INSERT INTO stock_transactions
                   (trx_code, type, item_id, item_code, item_name, unit, quantity, stock_before, stock_after,
                    trx_date, trx_at, notes, request_id, request_code, recipient, unit_id, unit_name,
                    officer_id, officer_name, created_at)
                   SELECT %s, 'OUT', i.id, i.code, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s
                   FROM items i WHERE i.id = %s""",
                (
                    temp_code, row["item_name"], row["unit"], qty, before, after,
                    trx_date, now, notes or None, request_id, req["code"], recipient, unit_id, unit["name"],
                    actor["id"], actor["full_name"], now, row["item_id"],
                ),
            )
            trx_id = cur.lastrowid
            code = f"TRX-OUT-{trx_date:%Y%m%d}-{trx_id:05d}"
            cur.execute("UPDATE stock_transactions SET trx_code = %s WHERE id = %s", (code, trx_id))
            cur.execute("UPDATE items SET stock = %s, updated_at = %s WHERE id = %s", (after, now, row["item_id"]))
            codes.append(code)
            log_activity(
                cur, "BARANG_KELUAR",
                f"{code}: {row['item_name']} -{qty} {row['unit']} untuk {recipient} ({req['code']}), stok {before} menjadi {after}.",
                actor=actor,
            )

        cur.execute(
            """UPDATE requests
               SET status = 'Selesai', completed_at = %s, updated_at = %s
               WHERE id = %s""",
            (now, now, request_id),
        )
        log_activity(cur, "PENYERAHAN", f"Permintaan {req['code']} diselesaikan dan diserahkan kepada {recipient}.", actor=actor)
    return {"id": request_id, "code": req["code"], "trx_codes": codes}
