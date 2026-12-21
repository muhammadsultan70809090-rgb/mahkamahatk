"""Halaman laporan dan ekspor PDF/Excel."""
from __future__ import annotations

from flask import Blueprint, flash, g, render_template, request, send_file

from ..db import query_all
from ..decorators import login_required, permission_required
from ..report_service import (
    REPORT_TYPES,
    build_excel,
    build_pdf,
    get_report,
    parse_report_filters,
)
from ..utils import get_settings, today_wib

bp = Blueprint("reports", __name__)


def _filter_dropdowns():
    categories = query_all("SELECT id, name FROM categories ORDER BY name")
    items = query_all("SELECT id, code, name FROM items ORDER BY name")
    units = query_all("SELECT id, name FROM units ORDER BY name")
    return categories, items, units


def _export_args(filters: dict) -> dict:
    args = {
        "jenis": filters["kind"],
        "dari": filters["dari"].isoformat() if filters.get("dari") else "",
        "sampai": filters["sampai"].isoformat() if filters.get("sampai") else "",
        "kategori": filters.get("kategori") or "",
        "barang": filters.get("barang") or "",
        "unit": filters.get("unit") or "",
    }
    return {k: v for k, v in args.items() if v not in ("", None)}


@bp.get("/laporan")
@login_required
@permission_required("reports.view")
def index():
    raw = request.args
    filters, errors = parse_report_filters(raw)
    for message in errors:
        flash(message, "warning")
    report = get_report(filters)
    categories, items, units = _filter_dropdowns()
    selected = {
        "jenis": filters["kind"],
        "dari": filters["dari"].isoformat() if filters.get("dari") else "",
        "sampai": filters["sampai"].isoformat() if filters.get("sampai") else "",
        "kategori": filters.get("kategori") or "",
        "barang": filters.get("barang") or "",
        "unit": filters.get("unit") or "",
    }
    return render_template(
        "reports/index.html",
        report=report,
        report_types=REPORT_TYPES,
        selected=selected,
        categories=categories,
        items=items,
        units=units,
        export_args=_export_args(filters),
        max_date=today_wib().isoformat(),
    )


@bp.get("/laporan/pdf")
@login_required
@permission_required("reports.view")
def export_pdf():
    filters, errors = parse_report_filters(request.args)
    if errors:
        for message in errors:
            flash(message, "warning")
    report = get_report(filters)
    settings = get_settings()
    buffer = build_pdf(report, settings, g.user["full_name"])
    filename = f"laporan-{filters['kind']}-{today_wib():%Y%m%d}.pdf"
    return send_file(buffer, mimetype="application/pdf", as_attachment=True, download_name=filename)


@bp.get("/laporan/excel")
@login_required
@permission_required("reports.view")
def export_excel():
    filters, errors = parse_report_filters(request.args)
    if errors:
        for message in errors:
            flash(message, "warning")
    report = get_report(filters)
    settings = get_settings()
    buffer = build_excel(report, settings, g.user["full_name"])
    filename = f"laporan-{filters['kind']}-{today_wib():%Y%m%d}.xlsx"
    return send_file(
        buffer,
        mimetype="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        as_attachment=True,
        download_name=filename,
    )
