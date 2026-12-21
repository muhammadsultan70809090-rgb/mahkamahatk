"""Modul pejabat/penyetuju: permintaan menunggu dan riwayat keputusan."""
from __future__ import annotations

from flask import Blueprint, flash, g, redirect, render_template, request, url_for

from ..db import query_all, query_one, scalar
from ..decorators import login_required, permission_required
from ..services import ServiceError, decide_request
from ..utils import (
    build_pagination,
    consume_form_token,
    is_safe_next,
    parse_date,
    to_int,
)
from .helpers import attach_request_summaries

bp = Blueprint("approvals", __name__)


@bp.get("/persetujuan")
@login_required
@permission_required("approvals.view", "approvals.decide")
def dashboard():
    stats = query_one(
        """SELECT
             (SELECT COUNT(*) FROM requests WHERE status = 'Pending') AS pending,
             (SELECT COUNT(*) FROM approvals WHERE decision = 'Disetujui') AS approved,
             (SELECT COUNT(*) FROM approvals WHERE decision = 'Ditolak') AS rejected,
             (SELECT COUNT(*) FROM approvals WHERE approver_id = %s) AS my_decisions
        """,
        (g.user["id"],),
    )
    pending = query_all(
        """SELECT r.id, r.code, r.applicant_name, r.unit_name, r.request_date, r.purpose, r.status, r.created_at,
                  (SELECT COUNT(*) FROM request_details rd JOIN items i ON i.id = rd.item_id
                   WHERE rd.request_id = r.id AND i.stock < rd.quantity) AS shortage_lines
           FROM requests r WHERE r.status = 'Pending'
           ORDER BY r.request_date ASC, r.id ASC LIMIT 5"""
    )
    attach_request_summaries(pending)
    my_recent = query_all(
        """SELECT a.request_id, a.decision, a.note, a.created_at, r.code, r.applicant_name, r.status AS request_status,
                  r.request_date, r.unit_name
           FROM approvals a JOIN requests r ON r.id = a.request_id
           WHERE a.approver_id = %s ORDER BY a.created_at DESC, a.id DESC LIMIT 5""",
        (g.user["id"],),
    )
    return render_template("approvals/dashboard.html", stats=stats, pending=pending, my_recent=my_recent)


@bp.get("/persetujuan/menunggu")
@login_required
@permission_required("approvals.view", "approvals.decide")
def pending():
    q = (request.args.get("q") or "").strip()[:100]
    page = max(1, to_int(request.args.get("page")) or 1)
    per_page = 10
    where = ["r.status = 'Pending'"]
    params: list = []
    if q:
        where.append("(r.code LIKE %s OR r.applicant_name LIKE %s OR r.unit_name LIKE %s OR r.purpose LIKE %s)")
        like = f"%{q}%"
        params.extend([like] * 4)
    where_sql = " AND ".join(where)
    total = int(scalar(f"SELECT COUNT(*) FROM requests r WHERE {where_sql}", params))
    rows = query_all(
        f"""SELECT r.id, r.code, r.applicant_name, r.applicant_nip, r.unit_name, r.request_date, r.purpose,
                   r.notes, r.status, r.created_at,
                   (SELECT COUNT(*) FROM request_details rd JOIN items i ON i.id = rd.item_id
                    WHERE rd.request_id = r.id AND i.stock < rd.quantity) AS shortage_lines
            FROM requests r WHERE {where_sql}
            ORDER BY r.request_date ASC, r.id ASC LIMIT %s OFFSET %s""",
        params + [per_page, (page - 1) * per_page],
    )
    attach_request_summaries(rows)
    pager = build_pagination(total, page, per_page, "approvals.pending", {"q": q})
    return render_template("approvals/pending.html", requests=rows, pager=pager, q=q, total_pending=total)


@bp.get("/persetujuan/riwayat")
@login_required
@permission_required("approvals.view", "approvals.decide")
def history():
    q = (request.args.get("q") or "").strip()[:100]
    decision = request.args.get("keputusan") or ""
    if decision not in ("Disetujui", "Ditolak"):
        decision = ""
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
        where.append("(r.code LIKE %s OR r.applicant_name LIKE %s OR a.approver_name LIKE %s OR a.note LIKE %s)")
        like = f"%{q}%"
        params.extend([like] * 4)
    if decision:
        where.append("a.decision = %s")
        params.append(decision)
    if dari:
        where.append("DATE(a.created_at) >= %s")
        params.append(dari)
    if sampai:
        where.append("DATE(a.created_at) <= %s")
        params.append(sampai)
    where_sql = " AND ".join(where)

    total = int(scalar(
        f"SELECT COUNT(*) FROM approvals a JOIN requests r ON r.id = a.request_id WHERE {where_sql}", params
    ))
    rows = query_all(
        f"""SELECT a.id, a.request_id, a.approver_name, a.decision, a.note, a.created_at,
                   r.code, r.applicant_name, r.unit_name, r.request_date, r.status AS request_status
            FROM approvals a JOIN requests r ON r.id = a.request_id
            WHERE {where_sql}
            ORDER BY a.created_at DESC, a.id DESC LIMIT %s OFFSET %s""",
        params + [per_page, (page - 1) * per_page],
    )
    attach_request_summaries(rows, key="request_id")
    pager = build_pagination(total, page, per_page, "approvals.history", {
        "q": q, "keputusan": decision, "dari": dari_raw, "sampai": sampai_raw,
    })
    return render_template(
        "approvals/history.html", approvals=rows, pager=pager, q=q, decision=decision,
        dari=dari_raw, sampai=sampai_raw,
    )


@bp.post("/persetujuan/<int:request_id>/putuskan")
@login_required
@permission_required("approvals.decide")
def decide(request_id: int):
    next_url = request.form.get("next", "")
    if not is_safe_next(next_url):
        next_url = url_for("admin.request_detail", request_id=request_id)

    if not consume_form_token(f"approval-{request_id}", request.form.get("form_token")):
        flash("Keputusan untuk permintaan ini sudah dikirim atau formulir kedaluwarsa. Periksa status terbaru.", "warning")
        return redirect(next_url)

    decision = request.form.get("decision", "")
    note = request.form.get("note", "")
    try:
        result = decide_request(request_id, g.user, decision, note)
    except ServiceError as exc:
        flash(str(exc), "error")
        return redirect(next_url)
    if result["status"] == "Disetujui":
        flash(f"Permintaan {result['code']} disetujui dan diteruskan ke admin perlengkapan untuk penyiapan barang.", "success")
    else:
        flash(f"Permintaan {result['code']} ditolak. Alasan penolakan telah dicatat.", "success")
    return redirect(next_url)
