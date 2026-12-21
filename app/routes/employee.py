"""Halaman pegawai: dashboard, katalog, ajukan permintaan, dan riwayat sendiri."""
from __future__ import annotations

from datetime import timedelta

from flask import Blueprint, flash, g, redirect, render_template, request, url_for

from ..db import query_all, query_one, scalar
from ..decorators import login_required, permission_required
from ..services import ServiceError, create_request
from ..utils import (
    EMPLOYEE_PERMISSIONS,
    build_pagination,
    consume_form_token,
    issue_form_token,
    parse_date,
    to_int,
    today_wib,
)
from .helpers import attach_request_summaries

bp = Blueprint("employee", __name__)


@bp.get("/pegawai")
@login_required
@permission_required(*EMPLOYEE_PERMISSIONS)
def dashboard():
    user = g.user
    stats = query_one(
        """SELECT COUNT(*) AS total,
                  COALESCE(SUM(status = 'Pending'), 0) AS pending,
                  COALESCE(SUM(status IN ('Disetujui', 'Diproses', 'Selesai')), 0) AS disetujui,
                  COALESCE(SUM(status = 'Selesai'), 0) AS selesai
           FROM requests WHERE applicant_id = %s""",
        (user["id"],),
    )
    recent = query_all(
        """SELECT id, code, request_date, purpose, status, created_at
           FROM requests WHERE applicant_id = %s ORDER BY created_at DESC, id DESC LIMIT 5""",
        (user["id"],),
    )
    attach_request_summaries(recent)
    available_items = query_all(
        """SELECT i.id, i.code, i.name, i.unit, i.stock, i.min_stock, i.category_id,
                  c.name AS category_name,
                  CASE WHEN i.stock = 0 THEN 'Habis'
                       WHEN i.stock <= i.min_stock THEN 'Menipis'
                       ELSE 'Tersedia' END AS availability
           FROM items i JOIN categories c ON c.id = i.category_id
           WHERE i.is_active = 1 AND i.stock > 0
           ORDER BY i.name LIMIT 6"""
    )
    available_total = int(scalar("SELECT COUNT(*) FROM items WHERE is_active = 1 AND stock > 0"))
    low_items = query_all(
        """SELECT i.name, i.stock, i.unit, i.min_stock FROM items i
           WHERE i.is_active = 1 AND i.stock <= i.min_stock ORDER BY i.stock ASC, i.name LIMIT 4"""
    )
    return render_template(
        "employee/dashboard.html",
        stats=stats,
        recent=recent,
        available_items=available_items,
        available_total=available_total,
        low_items=low_items,
    )


@bp.get("/katalog")
@login_required
@permission_required("catalog.view")
def catalog():
    q = (request.args.get("q") or "").strip()[:100]
    category_id = to_int(request.args.get("kategori"))
    status_filter = request.args.get("status") or "semua"
    if status_filter not in {"semua", "tersedia", "menipis", "habis"}:
        status_filter = "semua"

    sql = [
        """SELECT i.id, i.code, i.name, i.category_id, i.unit, i.stock, i.min_stock, i.description,
                  i.is_active, i.updated_at, c.name AS category_name,
                  CASE WHEN i.stock = 0 THEN 'Habis'
                       WHEN i.stock <= i.min_stock THEN 'Menipis'
                       ELSE 'Tersedia' END AS availability
           FROM items i JOIN categories c ON c.id = i.category_id
           WHERE i.is_active = 1"""
    ]
    params: list = []
    if q:
        sql.append("AND (i.code LIKE %s OR i.name LIKE %s OR c.name LIKE %s OR i.description LIKE %s)")
        like = f"%{q}%"
        params.extend([like, like, like, like])
    if category_id:
        sql.append("AND i.category_id = %s")
        params.append(category_id)
    if status_filter == "tersedia":
        sql.append("AND i.stock > i.min_stock")
    elif status_filter == "menipis":
        sql.append("AND i.stock > 0 AND i.stock <= i.min_stock")
    elif status_filter == "habis":
        sql.append("AND i.stock = 0")
    sql.append("ORDER BY c.name, i.name")
    items = query_all(" ".join(sql), params)

    categories = query_all(
        """SELECT c.id, c.name, COUNT(i.id) AS item_count
           FROM categories c LEFT JOIN items i ON i.category_id = c.id AND i.is_active = 1
           GROUP BY c.id, c.name ORDER BY c.name"""
    )
    total_available = int(scalar("SELECT COUNT(*) FROM items WHERE is_active = 1"))
    return render_template(
        "employee/catalog.html",
        items=items,
        categories=categories,
        q=q,
        category_id=category_id,
        status_filter=status_filter,
        total_available=total_available,
    )


def _request_form_items():
    return query_all(
        """SELECT i.id, i.code, i.name, i.unit, i.stock, i.min_stock, c.name AS category_name
           FROM items i JOIN categories c ON c.id = i.category_id
           WHERE i.is_active = 1 AND i.stock > 0
           ORDER BY i.name"""
    )


def _request_form_units():
    return query_all("SELECT id, name FROM units ORDER BY name")


def _request_form_context(form: dict, form_lines: list[dict], error: str | None = None):
    items = _request_form_items()
    available_ids = {item["id"] for item in items}
    unavailable = query_all(
        """SELECT code, name, unit FROM items WHERE is_active = 1 AND stock <= 0 ORDER BY name"""
    )
    if not form_lines:
        default_item = next((i for i in items if i["stock"] > i["min_stock"]), items[0] if items else None)
        form_lines = [{"item_id": default_item["id"] if default_item else "", "quantity": 1}]
    return {
        "items": items,
        "available_ids": available_ids,
        "unavailable": unavailable,
        "units": _request_form_units(),
        "form": form,
        "form_lines": form_lines,
        "form_token": issue_form_token("request-new"),
        "error": error,
        "min_date": (today_wib() - timedelta(days=365)).isoformat(),
        "max_date": today_wib().isoformat(),
    }


def _default_request_form() -> dict:
    user = g.user
    return {
        "applicant_name": user["full_name"],
        "applicant_nip": user["nip"] or "",
        "unit_id": user["unit_id"],
        "request_date": today_wib().isoformat(),
        "purpose": "",
        "notes": "",
    }


@bp.route("/permintaan/baru", methods=["GET", "POST"])
@login_required
@permission_required("request.create")
def request_new():
    if request.method == "GET":
        return render_template("employee/request_form.html", **_request_form_context(_default_request_form(), []))

    # Token sekali pakai: kiriman ganda (klik dua kali / muat ulang) ditolak.
    if not consume_form_token("request-new", request.form.get("form_token")):
        flash("Formulir ini sudah pernah dikirim atau sesi telah berakhir. Periksa riwayat permintaan Anda.", "warning")
        return redirect(url_for("employee.request_new"))

    form = {
        "applicant_name": request.form.get("applicant_name") or "",
        "applicant_nip": request.form.get("applicant_nip") or "",
        "unit_id": request.form.get("unit_id") or "",
        "request_date": request.form.get("request_date") or "",
        "purpose": request.form.get("purpose") or "",
        "notes": request.form.get("notes") or "",
    }
    raw_item_ids = request.form.getlist("item_id")
    raw_qtys = request.form.getlist("quantity")
    form_lines = [{"item_id": a, "quantity": b} for a, b in zip(raw_item_ids, raw_qtys)]

    def fail(message: str):
        flash(message, "error")
        return render_template("employee/request_form.html", **_request_form_context(form, form_lines, error=message)), 400

    unit_id = to_int(form["unit_id"])
    try:
        req_date = parse_date(form["request_date"])
    except ValueError:
        req_date = None
    if req_date is None:
        return fail("Tanggal permintaan tidak valid.")
    if req_date > today_wib():
        return fail("Tanggal permintaan tidak boleh melebihi hari ini.")
    if req_date < today_wib() - timedelta(days=365):
        return fail("Tanggal permintaan tidak boleh lebih dari satu tahun yang lalu.")
    if not raw_item_ids or len(raw_item_ids) != len(raw_qtys):
        return fail("Tambahkan minimal satu barang yang diminta.")

    lines: list[dict] = []
    for raw_id, raw_qty in zip(raw_item_ids, raw_qtys):
        item_id = to_int(raw_id)
        qty = to_int(raw_qty)
        if item_id is None or qty is None:
            return fail("Pilih barang dan isi jumlah yang valid.")
        lines.append({"item_id": item_id, "quantity": qty})

    try:
        result = create_request(g.user, {
            "applicant_name": form["applicant_name"],
            "applicant_nip": form["applicant_nip"],
            "unit_id": unit_id,
            "request_date": req_date,
            "purpose": form["purpose"],
            "notes": form["notes"],
            "lines": lines,
        })
    except ServiceError as exc:
        return fail(str(exc))

    flash(f"Permintaan {result['code']} berhasil dikirim dan menunggu persetujuan.", "success")
    return redirect(url_for("admin.request_detail", request_id=result["id"]))


@bp.get("/permintaan/saya")
@login_required
@permission_required("request.view_own")
def request_history():
    user = g.user
    status = request.args.get("status") or ""
    if status not in ("Pending", "Disetujui", "Ditolak", "Diproses", "Selesai"):
        status = ""
    q = (request.args.get("q") or "").strip()[:100]
    page = max(1, to_int(request.args.get("page")) or 1)
    per_page = 10

    where = ["r.applicant_id = %s"]
    params: list = [user["id"]]
    if status:
        where.append("r.status = %s")
        params.append(status)
    if q:
        where.append("(r.code LIKE %s OR r.purpose LIKE %s OR EXISTS (SELECT 1 FROM request_details rd WHERE rd.request_id = r.id AND rd.item_name LIKE %s))")
        like = f"%{q}%"
        params.extend([like, like, like])
    where_sql = " AND ".join(where)

    total = int(scalar(f"SELECT COUNT(*) FROM requests r WHERE {where_sql}", params))
    rows = query_all(
        f"""SELECT r.id, r.code, r.request_date, r.purpose, r.notes, r.status, r.decision_note,
                   r.completed_at, r.created_at
            FROM requests r WHERE {where_sql}
            ORDER BY r.created_at DESC, r.id DESC LIMIT %s OFFSET %s""",
        params + [per_page, (page - 1) * per_page],
    )
    attach_request_summaries(rows)
    pager = build_pagination(total, page, per_page, "employee.request_history", {"status": status, "q": q})
    return render_template("employee/requests.html", requests=rows, pager=pager, status=status, q=q)
