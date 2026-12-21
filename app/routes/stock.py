"""Manajemen stok, barang masuk, barang keluar (penyerahan), dan riwayat transaksi."""
from __future__ import annotations

from flask import Blueprint, flash, g, redirect, render_template, request, url_for

from ..db import query_all, query_one, scalar
from ..decorators import login_required, permission_required
from ..services import ServiceError, handover_request, record_stock_in
from ..utils import (
    build_pagination,
    can,
    consume_form_token,
    issue_form_token,
    parse_date,
    to_int,
    today_wib,
)
from .helpers import attach_request_summaries

bp = Blueprint("stock", __name__)


@bp.get("/stok")
@login_required
@permission_required("stock.manage")
def index():
    items = query_all(
        """SELECT i.id, i.code, i.name, i.unit, i.stock, i.min_stock, i.is_active, i.updated_at,
                  c.name AS category_name,
                  CASE WHEN i.is_active = 0 THEN 'Nonaktif'
                       WHEN i.stock = 0 THEN 'Habis'
                       WHEN i.stock <= i.min_stock THEN 'Menipis'
                       ELSE 'Tersedia' END AS availability
           FROM items i JOIN categories c ON c.id = i.category_id
           ORDER BY i.is_active DESC,
                    CASE WHEN i.is_active = 1 AND i.stock = 0 THEN 0
                         WHEN i.is_active = 1 AND i.stock <= i.min_stock THEN 1
                         ELSE 2 END,
                    i.name"""
    )
    summary = query_one(
        """SELECT COUNT(*) AS total_items,
                  COALESCE(SUM(is_active = 1), 0) AS active_items,
                  COALESCE(SUM(stock), 0) AS total_stock,
                  COALESCE(SUM(is_active = 1 AND stock = 0), 0) AS out_of_stock,
                  COALESCE(SUM(is_active = 1 AND stock > 0 AND stock <= min_stock), 0) AS low_stock
           FROM items"""
    )
    return render_template("stock/index.html", items=items, summary=summary)


def _stock_in_context(selected_item_id: int | None = None, error: str | None = None):
    items = query_all(
        """SELECT id, code, name, unit, stock, min_stock FROM items WHERE is_active = 1 ORDER BY name"""
    )
    recent = query_all(
        """SELECT trx_code, item_name, quantity, unit, trx_date, source, officer_name, stock_after
           FROM stock_transactions WHERE type = 'IN' ORDER BY trx_date DESC, id DESC LIMIT 8"""
    )
    return {
        "items": items,
        "recent": recent,
        "selected_item_id": selected_item_id,
        "form_token": issue_form_token("stock-in"),
        "max_date": today_wib().isoformat(),
        "error": error,
    }


@bp.route("/barang-masuk", methods=["GET", "POST"])
@login_required
@permission_required("stock.in")
def stock_in():
    if request.method == "GET":
        requested_item = to_int(request.args.get("item_id"))
        valid_ids = {int(row["id"]) for row in query_all("SELECT id FROM items WHERE is_active = 1")}
        return render_template("stock/in.html", **_stock_in_context(requested_item if requested_item in valid_ids else None))

    if not consume_form_token("stock-in", request.form.get("form_token")):
        flash("Formulir barang masuk ini sudah pernah dikirim atau sesi telah berakhir. Periksa riwayat transaksi.", "warning")
        return redirect(url_for("stock.stock_in"))

    item_id = to_int(request.form.get("item_id"))
    qty = to_int(request.form.get("quantity"))
    try:
        trx_date = parse_date(request.form.get("trx_date"))
    except ValueError:
        trx_date = None
    source = request.form.get("source") or ""
    notes = request.form.get("notes") or ""

    if trx_date is None:
        flash("Tanggal barang masuk tidak valid.", "error")
        return redirect(url_for("stock.stock_in"))
    if item_id is None or qty is None:
        flash("Pilih barang dan isi jumlah yang valid.", "error")
        return redirect(url_for("stock.stock_in"))

    try:
        result = record_stock_in(g.user, item_id, qty, trx_date, source, notes)
    except ServiceError as exc:
        flash(str(exc), "error")
        return redirect(url_for("stock.stock_in"))
    flash(
        f"Barang masuk {result['code']} tersimpan: {result['item_name']} +{qty}. Stok sekarang {result['after']}.",
        "success",
    )
    return redirect(url_for("stock.stock_in"))


def _ready_requests():
    rows = query_all(
        """SELECT r.id, r.code, r.applicant_name, r.unit_id, r.unit_name, r.request_date, r.purpose,
                  r.status, r.approved_at, r.processed_at,
                  (SELECT COUNT(*) FROM request_details rd JOIN items i ON i.id = rd.item_id
                   WHERE rd.request_id = r.id AND i.stock < rd.quantity) AS shortage_lines
           FROM requests r WHERE r.status IN ('Disetujui', 'Diproses')
           ORDER BY (r.status = 'Diproses') DESC, r.request_date ASC, r.id ASC"""
    )
    attach_request_summaries(rows)
    return rows


def _stock_out_context(selected_id: int | None, error: str | None = None):
    ready = _ready_requests()
    selected = next((row for row in ready if row["id"] == selected_id), None)
    selected_details: list[dict] = []
    handover_token = None
    if selected and selected["status"] == "Diproses":
        selected_details = query_all(
            """SELECT rd.*, i.stock, i.min_stock,
                      CASE WHEN i.stock >= rd.quantity THEN 1 ELSE 0 END AS stock_enough
               FROM request_details rd JOIN items i ON i.id = rd.item_id
               WHERE rd.request_id = %s ORDER BY rd.id""",
            (selected["id"],),
        )
        handover_token = issue_form_token(f"handover-{selected['id']}")
    elif selected and selected["status"] == "Disetujui":
        selected_details = query_all(
            """SELECT rd.*, i.stock, i.min_stock,
                      CASE WHEN i.stock >= rd.quantity THEN 1 ELSE 0 END AS stock_enough
               FROM request_details rd JOIN items i ON i.id = rd.item_id
               WHERE rd.request_id = %s ORDER BY rd.id""",
            (selected["id"],),
        )
    units = query_all("SELECT id, name FROM units ORDER BY name")
    latest_out = query_all(
        """SELECT trx_code, item_name, quantity, unit, trx_date, recipient, unit_name, request_code, officer_name
           FROM stock_transactions WHERE type = 'OUT' ORDER BY trx_date DESC, id DESC LIMIT 8"""
    )
    return {
        "ready": ready,
        "ready_count": len(ready),
        "selected": selected,
        "selected_details": selected_details,
        "units": units,
        "latest_out": latest_out,
        "handover_token": handover_token,
        "max_date": today_wib().isoformat(),
        "error": error,
    }


@bp.get("/barang-keluar")
@login_required
@permission_required("stock.out")
def stock_out():
    selected_id = to_int(request.args.get("request_id"))
    return render_template("stock/out.html", **_stock_out_context(selected_id))


@bp.post("/barang-keluar/<int:request_id>/serahkan")
@login_required
@permission_required("stock.out")
def handover(request_id: int):
    back = url_for("stock.stock_out", request_id=request_id)
    if not consume_form_token(f"handover-{request_id}", request.form.get("form_token")):
        flash("Formulir penyerahan ini sudah pernah dikirim atau sesi telah berakhir. Periksa status permintaan.", "warning")
        return redirect(back)

    recipient = request.form.get("recipient") or ""
    unit_id = to_int(request.form.get("unit_id"))
    notes = request.form.get("notes") or ""
    try:
        trx_date = parse_date(request.form.get("trx_date"))
    except ValueError:
        trx_date = None
    if trx_date is None:
        flash("Tanggal penyerahan tidak valid.", "error")
        return redirect(back)
    if unit_id is None:
        flash("Pilih unit kerja penerima.", "error")
        return redirect(back)

    try:
        result = handover_request(request_id, g.user, recipient, unit_id, trx_date, notes)
    except ServiceError as exc:
        flash(str(exc), "error")
        return redirect(back)
    flash(
        f"Permintaan {result['code']} selesai. Barang telah diserahkan dan stok berkurang otomatis "
        f"(transaksi: {', '.join(result['trx_codes'])}).",
        "success",
    )
    return redirect(url_for("admin.request_detail", request_id=request_id))


@bp.get("/transaksi")
@login_required
@permission_required("stock.history")
def history():
    q = (request.args.get("q") or "").strip()[:100]
    trx_type = request.args.get("jenis") or ""
    if trx_type not in ("IN", "OUT"):
        trx_type = ""
    item_id = to_int(request.args.get("barang"))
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
    per_page = 20

    where = ["1=1"]
    params: list = []
    if q:
        where.append("(t.trx_code LIKE %s OR t.item_name LIKE %s OR t.recipient LIKE %s OR t.officer_name LIKE %s OR t.request_code LIKE %s OR t.source LIKE %s OR t.unit_name LIKE %s)")
        like = f"%{q}%"
        params.extend([like] * 7)
    if trx_type:
        where.append("t.type = %s")
        params.append(trx_type)
    if dari:
        where.append("t.trx_date >= %s")
        params.append(dari)
    if sampai:
        where.append("t.trx_date <= %s")
        params.append(sampai)
    if item_id:
        where.append("t.item_id = %s")
        params.append(item_id)
    where_sql = " AND ".join(where)

    total = int(scalar(f"SELECT COUNT(*) FROM stock_transactions t WHERE {where_sql}", params))
    rows = query_all(
        f"""SELECT t.* FROM stock_transactions t WHERE {where_sql}
            ORDER BY t.trx_date DESC, t.id DESC LIMIT %s OFFSET %s""",
        params + [per_page, (page - 1) * per_page],
    )
    items = query_all("SELECT id, code, name FROM items ORDER BY name")
    pager = build_pagination(total, page, per_page, "stock.history", {
        "q": q, "jenis": trx_type, "barang": item_id or "", "dari": dari_raw, "sampai": sampai_raw,
    })
    return render_template(
        "stock/history.html", transactions=rows, items=items, pager=pager, q=q,
        trx_type=trx_type, item_id=item_id, dari=dari_raw, sampai=sampai_raw,
    )
