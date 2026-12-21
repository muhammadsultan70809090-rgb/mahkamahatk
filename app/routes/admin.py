"""Dashboard admin perlengkapan: barang, kategori, dan seluruh permintaan."""
from __future__ import annotations

import re
from datetime import date
from uuid import uuid4

import pymysql
from flask import Blueprint, abort, flash, g, redirect, render_template, request, url_for

from ..db import query_all, query_one, scalar, transaction
from ..decorators import login_required, permission_required
from ..services import ServiceError, mark_processing
from ..utils import (
    ADMIN_DASHBOARD_PERMISSIONS,
    BULAN_SINGKAT,
    STATUS_LIST,
    build_pagination,
    can,
    clean_text,
    is_safe_next,
    issue_form_token,
    log_activity,
    now_wib,
    parse_date,
    to_int,
    today_wib,
)
from .helpers import attach_request_summaries, can_view_request, get_request_detail_bundle

bp = Blueprint("admin", __name__)

ITEM_CODE_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{1,29}$")


# ---------------------------------------------------------------------------
# Dashboard
# ---------------------------------------------------------------------------
def _last_months(count: int = 6) -> list[tuple[int, int]]:
    today = today_wib()
    year, month = today.year, today.month
    keys: list[tuple[int, int]] = []
    for _ in range(count):
        keys.append((year, month))
        month -= 1
        if month == 0:
            month = 12
            year -= 1
    return list(reversed(keys))


@bp.get("/admin")
@login_required
@permission_required(*ADMIN_DASHBOARD_PERMISSIONS)
def dashboard():
    stats = query_one(
        """SELECT
             (SELECT COUNT(*) FROM items) AS total_items,
             (SELECT COALESCE(SUM(stock), 0) FROM items) AS total_stock,
             (SELECT COUNT(*) FROM requests) AS total_requests,
             (SELECT COUNT(*) FROM requests WHERE status = 'Pending') AS pending,
             (SELECT COUNT(*) FROM requests WHERE status = 'Disetujui') AS approved,
             (SELECT COUNT(*) FROM requests WHERE status = 'Diproses') AS processing,
             (SELECT COUNT(*) FROM requests WHERE status = 'Selesai') AS done,
             (SELECT COUNT(*) FROM items WHERE is_active = 1 AND stock <= min_stock) AS low_stock
        """
    )
    low_items = query_all(
        """SELECT i.id, i.code, i.name, i.unit, i.stock, i.min_stock,
                  CASE WHEN i.stock = 0 THEN 'Habis' ELSE 'Menipis' END AS availability
           FROM items i WHERE i.is_active = 1 AND i.stock <= i.min_stock
           ORDER BY (i.stock = 0) DESC, i.stock ASC, i.name LIMIT 8"""
    )
    recent_requests = query_all(
        """SELECT r.id, r.code, r.applicant_name, r.unit_name, r.request_date, r.status, r.created_at
           FROM requests r ORDER BY r.created_at DESC, r.id DESC LIMIT 6"""
    )
    attach_request_summaries(recent_requests)
    recent_transactions = query_all(
        """SELECT trx_code, type, item_name, quantity, unit, trx_date, recipient, source, notes
           FROM stock_transactions ORDER BY trx_date DESC, id DESC LIMIT 6"""
    )

    months = _last_months(6)
    labels = [f"{BULAN_SINGKAT[m - 1]} {str(y)[-2:]}" for y, m in months]
    first_day = date(months[0][0], months[0][1], 1)

    req_rows = query_all(
        """SELECT DATE_FORMAT(request_date, '%%Y-%%m') AS ym, COUNT(*) AS total
           FROM requests WHERE request_date >= %s GROUP BY ym""",
        (first_day,),
    )
    req_map = {row["ym"]: int(row["total"]) for row in req_rows}
    request_series = [req_map.get(f"{y:04d}-{m:02d}", 0) for y, m in months]

    flow_rows = query_all(
        """SELECT DATE_FORMAT(trx_date, '%%Y-%%m') AS ym, type, COALESCE(SUM(quantity), 0) AS total
           FROM stock_transactions WHERE trx_date >= %s GROUP BY ym, type""",
        (first_day,),
    )
    flow_map: dict[tuple[str, str], int] = {}
    for row in flow_rows:
        flow_map[(row["ym"], row["type"])] = int(row["total"])
    in_series = [flow_map.get((f"{y:04d}-{m:02d}", "IN"), 0) for y, m in months]
    out_series = [flow_map.get((f"{y:04d}-{m:02d}", "OUT"), 0) for y, m in months]

    top_rows = query_all(
        """SELECT rd.item_name, COALESCE(SUM(rd.quantity), 0) AS total
           FROM request_details rd JOIN requests r ON r.id = rd.request_id
           WHERE r.status <> 'Ditolak'
           GROUP BY rd.item_name ORDER BY total DESC, rd.item_name ASC LIMIT 5"""
    )
    charts = {
        "months": {"labels": labels, "requests": request_series, "in": in_series, "out": out_series},
        "topItems": {
            "labels": [row["item_name"] for row in top_rows],
            "values": [int(row["total"]) for row in top_rows],
        },
    }
    return render_template(
        "admin/dashboard.html",
        stats=stats,
        low_items=low_items,
        recent_requests=recent_requests,
        recent_transactions=recent_transactions,
        charts=charts,
    )


# ---------------------------------------------------------------------------
# Manajemen barang
# ---------------------------------------------------------------------------
def _items_page_context(q: str, category_id: int | None, status_filter: str, error: str | None = None):
    where = ["1=1"]
    params: list = []
    if q:
        where.append("(i.code LIKE %s OR i.name LIKE %s OR i.description LIKE %s)")
        like = f"%{q}%"
        params.extend([like, like, like])
    if category_id:
        where.append("i.category_id = %s")
        params.append(category_id)
    if status_filter == "aman":
        where.append("i.is_active = 1 AND i.stock > i.min_stock")
    elif status_filter == "menipis":
        where.append("i.is_active = 1 AND i.stock > 0 AND i.stock <= i.min_stock")
    elif status_filter == "habis":
        where.append("i.is_active = 1 AND i.stock = 0")
    elif status_filter == "nonaktif":
        where.append("i.is_active = 0")
    items = query_all(
        f"""SELECT i.*, c.name AS category_name,
                   CASE WHEN i.is_active = 0 THEN 'Nonaktif'
                        WHEN i.stock = 0 THEN 'Habis'
                        WHEN i.stock <= i.min_stock THEN 'Menipis'
                        ELSE 'Tersedia' END AS availability
            FROM items i JOIN categories c ON c.id = i.category_id
            WHERE {' AND '.join(where)}
            ORDER BY i.is_active DESC, c.name, i.name""",
        params,
    )
    categories = query_all("SELECT id, name FROM categories ORDER BY name")
    summary = query_one(
        """SELECT COUNT(*) AS total,
                  COALESCE(SUM(is_active = 1 AND stock = 0), 0) AS out_of_stock,
                  COALESCE(SUM(is_active = 1 AND stock > 0 AND stock <= min_stock), 0) AS low,
                  COALESCE(SUM(stock), 0) AS total_stock
           FROM items"""
    )
    next_code = f"ATK-{int(scalar('SELECT COALESCE(MAX(id), 0) FROM items')) + 1:03d}"
    return {
        "items": items, "categories": categories, "q": q, "category_id": category_id,
        "status_filter": status_filter, "summary": summary, "next_code": next_code,
        "error": error,
    }


@bp.get("/barang")
@login_required
@permission_required("items.manage")
def items():
    q = (request.args.get("q") or "").strip()[:100]
    category_id = to_int(request.args.get("kategori"))
    status_filter = request.args.get("status") or "semua"
    if status_filter not in {"semua", "aman", "menipis", "habis", "nonaktif"}:
        status_filter = "semua"
    return render_template("admin/items.html", **_items_page_context(q, category_id, status_filter))


def _parse_item_form():
    data = {
        "code": clean_text(request.form.get("code"), 30).upper(),
        "name": clean_text(request.form.get("name"), 150),
        "category_id": to_int(request.form.get("category_id")),
        "unit": clean_text(request.form.get("unit"), 30),
        "min_stock": to_int(request.form.get("min_stock")),
        "description": clean_text(request.form.get("description"), 1000),
        "is_active": 1 if request.form.get("is_active") == "1" else 0,
    }
    errors = []
    if not ITEM_CODE_RE.fullmatch(data["code"]):
        errors.append("Kode barang 2-30 karakter; hanya huruf, angka, titik, garis bawah, atau strip.")
    if len(data["name"]) < 2:
        errors.append("Nama barang minimal 2 karakter.")
    if not data["category_id"]:
        errors.append("Kategori wajib dipilih.")
    if not data["unit"]:
        errors.append("Satuan wajib diisi.")
    if data["min_stock"] is None or data["min_stock"] < 0 or data["min_stock"] > 10_000_000:
        errors.append("Stok minimum harus berupa bilangan bulat 0 atau lebih.")
    return data, errors


@bp.post("/barang")
@login_required
@permission_required("items.manage")
def item_create():
    data, errors = _parse_item_form()
    initial_stock = to_int(request.form.get("stock"))
    if initial_stock is None or initial_stock < 0 or initial_stock > 10_000_000:
        errors.append("Stok awal harus berupa bilangan bulat 0 atau lebih.")
    if errors:
        for message in errors:
            flash(message, "error")
        return redirect(url_for("admin.items"))

    try:
        with transaction() as cur:
            cur.execute("SELECT id FROM categories WHERE id = %s", (data["category_id"],))
            if not cur.fetchone():
                raise ServiceError("Kategori yang dipilih tidak ditemukan.")
            cur.execute("SELECT id FROM items WHERE code = %s", (data["code"],))
            if cur.fetchone():
                raise ServiceError(f"Kode barang {data['code']} sudah digunakan.")
            now = now_wib()
            cur.execute(
                """INSERT INTO items (code, name, category_id, unit, stock, min_stock, description, is_active, created_at, updated_at)
                   VALUES (%s, %s, %s, %s, 0, %s, %s, %s, %s, %s)""",
                (data["code"], data["name"], data["category_id"], data["unit"], data["min_stock"],
                 data["description"] or None, data["is_active"], now, now),
            )
            item_id = cur.lastrowid
            if initial_stock > 0:
                temp_code = "TMP-" + uuid4().hex[:20]
                cur.execute(
                    """INSERT INTO stock_transactions
                       (trx_code, type, item_id, item_code, item_name, unit, quantity, stock_before, stock_after,
                        trx_date, trx_at, source, notes, officer_id, officer_name, created_at)
                       VALUES (%s, 'IN', %s, %s, %s, %s, %s, 0, %s, %s, %s, %s, %s, %s, %s, %s)""",
                    (temp_code, item_id, data["code"], data["name"], data["unit"], initial_stock, initial_stock,
                     today_wib(), now, "Saldo awal", "Stok awal saat barang dicatat.", g.user["id"], g.user["full_name"], now),
                )
                trx_id = cur.lastrowid
                trx_code = f"TRX-IN-{today_wib():%Y%m%d}-{trx_id:05d}"
                cur.execute("UPDATE stock_transactions SET trx_code = %s WHERE id = %s", (trx_code, trx_id))
                cur.execute("UPDATE items SET stock = %s WHERE id = %s", (initial_stock, item_id))
                log_activity(cur, "BARANG_MASUK", f"{trx_code}: saldo awal {data['name']} +{initial_stock} {data['unit']}.", actor=g.user)
            log_activity(cur, "BARANG_DITAMBAH", f"Barang {data['code']} - {data['name']} ditambahkan.", actor=g.user)
    except ServiceError as exc:
        flash(str(exc), "error")
        return redirect(url_for("admin.items"))
    except pymysql.err.IntegrityError:
        flash("Kode barang sudah digunakan. Gunakan kode lain.", "error")
        return redirect(url_for("admin.items"))

    flash(f"Barang {data['name']} berhasil ditambahkan.", "success")
    return redirect(url_for("admin.items"))


@bp.post("/barang/<int:item_id>/edit")
@login_required
@permission_required("items.manage")
def item_edit(item_id: int):
    data, errors = _parse_item_form()
    if errors:
        for message in errors:
            flash(message, "error")
        return redirect(url_for("admin.items"))
    try:
        with transaction() as cur:
            cur.execute("SELECT id, code, name FROM items WHERE id = %s FOR UPDATE", (item_id,))
            item = cur.fetchone()
            if not item:
                raise ServiceError("Barang tidak ditemukan.")
            cur.execute("SELECT id FROM categories WHERE id = %s", (data["category_id"],))
            if not cur.fetchone():
                raise ServiceError("Kategori yang dipilih tidak ditemukan.")
            cur.execute("SELECT id FROM items WHERE code = %s AND id <> %s", (data["code"], item_id))
            if cur.fetchone():
                raise ServiceError(f"Kode barang {data['code']} sudah digunakan oleh barang lain.")
            cur.execute(
                """UPDATE items SET code = %s, name = %s, category_id = %s, unit = %s, min_stock = %s,
                          description = %s, is_active = %s, updated_at = %s WHERE id = %s""",
                (data["code"], data["name"], data["category_id"], data["unit"], data["min_stock"],
                 data["description"] or None, data["is_active"], now_wib(), item_id),
            )
            log_activity(cur, "BARANG_DIUBAH", f"Barang {item['code']} - {item['name']} diperbarui menjadi {data['code']} - {data['name']}.", actor=g.user)
    except ServiceError as exc:
        flash(str(exc), "error")
        return redirect(url_for("admin.items"))
    except pymysql.err.IntegrityError:
        flash("Kode barang sudah digunakan. Gunakan kode lain.", "error")
        return redirect(url_for("admin.items"))
    flash(f"Data barang {data['name']} berhasil diperbarui. Perubahan stok dilakukan melalui transaksi.", "success")
    return redirect(url_for("admin.items"))


@bp.post("/barang/<int:item_id>/hapus")
@login_required
@permission_required("items.manage")
def item_delete(item_id: int):
    try:
        with transaction() as cur:
            cur.execute("SELECT id, code, name FROM items WHERE id = %s FOR UPDATE", (item_id,))
            item = cur.fetchone()
            if not item:
                raise ServiceError("Barang tidak ditemukan.")
            cur.execute(
                """SELECT (SELECT COUNT(*) FROM request_details WHERE item_id = %s)
                        + (SELECT COUNT(*) FROM stock_transactions WHERE item_id = %s) AS refs""",
                (item_id, item_id),
            )
            refs = int(cur.fetchone()["refs"])
            if refs > 0:
                raise ServiceError(
                    f"Barang {item['code']} - {item['name']} tidak dapat dihapus karena sudah tercatat pada permintaan atau transaksi stok. "
                    "Ubah statusnya menjadi Nonaktif agar tidak dapat diminta."
                )
            cur.execute("DELETE FROM items WHERE id = %s", (item_id,))
            log_activity(cur, "BARANG_DIHAPUS", f"Barang {item['code']} - {item['name']} dihapus (belum memiliki riwayat).", actor=g.user)
    except ServiceError as exc:
        flash(str(exc), "error")
        return redirect(url_for("admin.items"))
    except pymysql.err.IntegrityError:
        flash("Barang tidak dapat dihapus karena masih terhubung dengan data lain. Nonaktifkan barang tersebut.", "error")
        return redirect(url_for("admin.items"))
    flash(f"Barang {item['name']} berhasil dihapus.", "success")
    return redirect(url_for("admin.items"))


# ---------------------------------------------------------------------------
# Kategori
# ---------------------------------------------------------------------------
@bp.get("/kategori")
@login_required
@permission_required("categories.manage")
def categories():
    rows = query_all(
        """SELECT c.id, c.name, c.description, c.created_at,
                  COUNT(i.id) AS item_count,
                  COALESCE(SUM(i.is_active = 1), 0) AS active_count,
                  COALESCE(SUM(i.stock), 0) AS total_stock
           FROM categories c LEFT JOIN items i ON i.category_id = c.id
           GROUP BY c.id, c.name, c.description, c.created_at
           ORDER BY c.name"""
    )
    return render_template("admin/categories.html", categories=rows)


@bp.post("/kategori")
@login_required
@permission_required("categories.manage")
def category_create():
    name = clean_text(request.form.get("name"), 100)
    description = clean_text(request.form.get("description"), 255)
    if len(name) < 2:
        flash("Nama kategori minimal 2 karakter.", "error")
        return redirect(url_for("admin.categories"))
    if query_one("SELECT id FROM categories WHERE LOWER(name) = LOWER(%s)", (name,)):
        flash("Kategori dengan nama tersebut sudah ada.", "error")
        return redirect(url_for("admin.categories"))
    try:
        with transaction() as cur:
            cur.execute(
                "INSERT INTO categories (name, description, created_at, updated_at) VALUES (%s, %s, %s, %s)",
                (name, description or None, now_wib(), now_wib()),
            )
            log_activity(cur, "KATEGORI_DITAMBAH", f"Kategori {name} ditambahkan.", actor=g.user)
    except pymysql.err.IntegrityError:
        flash("Kategori dengan nama tersebut sudah ada.", "error")
        return redirect(url_for("admin.categories"))
    flash(f"Kategori {name} berhasil ditambahkan.", "success")
    return redirect(url_for("admin.categories"))


@bp.post("/kategori/<int:category_id>/edit")
@login_required
@permission_required("categories.manage")
def category_edit(category_id: int):
    name = clean_text(request.form.get("name"), 100)
    description = clean_text(request.form.get("description"), 255)
    if len(name) < 2:
        flash("Nama kategori minimal 2 karakter.", "error")
        return redirect(url_for("admin.categories"))
    try:
        with transaction() as cur:
            cur.execute("SELECT id, name FROM categories WHERE id = %s FOR UPDATE", (category_id,))
            cat = cur.fetchone()
            if not cat:
                raise ServiceError("Kategori tidak ditemukan.")
            cur.execute("SELECT id FROM categories WHERE LOWER(name) = LOWER(%s) AND id <> %s", (name, category_id))
            if cur.fetchone():
                raise ServiceError("Kategori dengan nama tersebut sudah ada.")
            cur.execute(
                "UPDATE categories SET name = %s, description = %s, updated_at = %s WHERE id = %s",
                (name, description or None, now_wib(), category_id),
            )
            log_activity(cur, "KATEGORI_DIUBAH", f"Kategori {cat['name']} diubah menjadi {name}.", actor=g.user)
    except ServiceError as exc:
        flash(str(exc), "error")
        return redirect(url_for("admin.categories"))
    except pymysql.err.IntegrityError:
        flash("Kategori dengan nama tersebut sudah ada.", "error")
        return redirect(url_for("admin.categories"))
    flash(f"Kategori {name} berhasil diperbarui.", "success")
    return redirect(url_for("admin.categories"))


@bp.post("/kategori/<int:category_id>/hapus")
@login_required
@permission_required("categories.manage")
def category_delete(category_id: int):
    try:
        with transaction() as cur:
            cur.execute("SELECT id, name FROM categories WHERE id = %s FOR UPDATE", (category_id,))
            cat = cur.fetchone()
            if not cat:
                raise ServiceError("Kategori tidak ditemukan.")
            cur.execute("SELECT COUNT(*) AS total FROM items WHERE category_id = %s", (category_id,))
            count = int(cur.fetchone()["total"])
            if count > 0:
                raise ServiceError(
                    f"Kategori {cat['name']} masih digunakan oleh {count} barang. Pindahkan barang ke kategori lain sebelum menghapus."
                )
            cur.execute("DELETE FROM categories WHERE id = %s", (category_id,))
            log_activity(cur, "KATEGORI_DIHAPUS", f"Kategori {cat['name']} dihapus.", actor=g.user)
    except ServiceError as exc:
        flash(str(exc), "error")
        return redirect(url_for("admin.categories"))
    except pymysql.err.IntegrityError:
        flash("Kategori masih digunakan oleh data barang.", "error")
        return redirect(url_for("admin.categories"))
    flash(f"Kategori {cat['name']} berhasil dihapus.", "success")
    return redirect(url_for("admin.categories"))


# ---------------------------------------------------------------------------
# Daftar dan detail permintaan
# ---------------------------------------------------------------------------
@bp.get("/permintaan")
@login_required
@permission_required("requests.view_all")
def requests_list():
    q = (request.args.get("q") or "").strip()[:100]
    status = request.args.get("status") or ""
    if status not in STATUS_LIST:
        status = ""
    dari_raw = (request.args.get("dari") or "").strip()
    sampai_raw = (request.args.get("sampai") or "").strip()
    try:
        dari = parse_date(dari_raw)
    except ValueError:
        dari = None
        flash("Format tanggal 'dari' tidak valid dan diabaikan.", "warning")
    try:
        sampai = parse_date(sampai_raw)
    except ValueError:
        sampai = None
        flash("Format tanggal 'sampai' tidak valid dan diabaikan.", "warning")
    page = max(1, to_int(request.args.get("page")) or 1)
    per_page = 12

    where = ["1=1"]
    params: list = []
    if q:
        where.append("(r.code LIKE %s OR r.applicant_name LIKE %s OR r.applicant_nip LIKE %s OR r.unit_name LIKE %s OR r.purpose LIKE %s)")
        like = f"%{q}%"
        params.extend([like] * 5)
    if status:
        where.append("r.status = %s")
        params.append(status)
    if dari:
        where.append("r.request_date >= %s")
        params.append(dari)
    if sampai:
        where.append("r.request_date <= %s")
        params.append(sampai)
    where_sql = " AND ".join(where)

    total = int(scalar(f"SELECT COUNT(*) FROM requests r WHERE {where_sql}", params))
    rows = query_all(
        f"""SELECT r.id, r.code, r.applicant_name, r.applicant_nip, r.unit_name, r.request_date,
                   r.purpose, r.status, r.approved_at, r.completed_at, r.created_at
            FROM requests r WHERE {where_sql}
            ORDER BY r.created_at DESC, r.id DESC LIMIT %s OFFSET %s""",
        params + [per_page, (page - 1) * per_page],
    )
    attach_request_summaries(rows)
    pager = build_pagination(total, page, per_page, "admin.requests_list", {
        "q": q, "status": status, "dari": dari_raw, "sampai": sampai_raw,
    })
    return render_template(
        "admin/requests.html", requests=rows, pager=pager, q=q, status=status,
        dari=dari_raw, sampai=sampai_raw,
    )


@bp.get("/permintaan/<int:request_id>")
@login_required
def request_detail(request_id: int):
    bundle = get_request_detail_bundle(request_id)
    req = bundle["req"]
    if not can_view_request(g.user, req):
        abort(403)
    approval_token = None
    if req["status"] == "Pending" and can("approvals.decide"):
        approval_token = issue_form_token(f"approval-{request_id}")
    return render_template(
        "requests/detail.html",
        req=req,
        details=bundle["details"],
        transactions=bundle["transactions"],
        approvals=bundle["approvals"],
        approval_token=approval_token,
        page_title=f"Detail Permintaan {req['code']}",
    )


@bp.post("/permintaan/<int:request_id>/proses")
@login_required
@permission_required("requests.process")
def request_process(request_id: int):
    next_url = request.form.get("next", "")
    if not is_safe_next(next_url):
        next_url = url_for("admin.request_detail", request_id=request_id)
    try:
        result = mark_processing(request_id, g.user)
        flash(f"Permintaan {result['code']} sekarang berstatus Diproses. Siapkan barang lalu catat penyerahan di menu Barang Keluar.", "success")
    except ServiceError as exc:
        flash(str(exc), "error")
    return redirect(next_url)
