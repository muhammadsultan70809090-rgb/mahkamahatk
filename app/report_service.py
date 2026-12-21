"""Pembuatan data laporan, ekspor PDF (ReportLab), dan ekspor Excel (openpyxl)."""
from __future__ import annotations

from datetime import date, datetime
from io import BytesIO
from pathlib import Path
from xml.sax.saxutils import escape as xml_escape

from flask import current_app
from openpyxl import Workbook
from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
from openpyxl.utils import get_column_letter
from reportlab.lib import colors
from reportlab.lib.pagesizes import A4, landscape
from reportlab.lib.styles import ParagraphStyle
from reportlab.lib.units import cm
from reportlab.platypus import Image, Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle

from .db import query_all, query_one
from .utils import format_date, format_number, now_wib

REPORT_TYPES: dict[str, str] = {
    "stok": "Laporan Stok Barang",
    "masuk": "Laporan Barang Masuk",
    "keluar": "Laporan Barang Keluar",
    "permintaan": "Laporan Permintaan Pegawai",
    "disetujui": "Laporan Permintaan Disetujui",
    "ditolak": "Laporan Permintaan Ditolak",
    "penggunaan": "Laporan Penggunaan ATK per Periode",
}

GREEN = colors.HexColor("#075d37")
GREEN_LIGHT = colors.HexColor("#e9f4ee")
GOLD = colors.HexColor("#d9bd36")
INK = colors.HexColor("#20332a")
MUTED = colors.HexColor("#718078")
LINE = colors.HexColor("#d9e4dc")


def _int(value, default=None):
    try:
        text = str(value).strip()
        if not text:
            return default
        return int(text)
    except (TypeError, ValueError):
        return default


def _parse_date_arg(value: str | None) -> date | None:
    text = (value or "").strip()
    if not text:
        return None
    return datetime.strptime(text, "%Y-%m-%d").date()


def parse_report_filters(args) -> tuple[dict, list[str]]:
    errors: list[str] = []
    kind = (args.get("jenis") or "stok").strip()
    if kind not in REPORT_TYPES:
        kind = "stok"
    try:
        dari = _parse_date_arg(args.get("dari"))
    except ValueError:
        dari = None
        errors.append("Format tanggal 'dari' tidak valid.")
    try:
        sampai = _parse_date_arg(args.get("sampai"))
    except ValueError:
        sampai = None
        errors.append("Format tanggal 'sampai' tidak valid.")
    if dari and sampai and dari > sampai:
        errors.append("Tanggal 'dari' tidak boleh melebihi tanggal 'sampai'.")
    filters = {
        "kind": kind,
        "dari": dari,
        "sampai": sampai,
        "kategori": _int(args.get("kategori")),
        "barang": _int(args.get("barang")),
        "unit": _int(args.get("unit")),
    }
    return filters, errors


def _filter_description(kind: str, filters: dict) -> list[dict[str, str]]:
    items: list[dict[str, str]] = []
    if filters.get("dari") or filters.get("sampai"):
        items.append({
            "label": "Periode",
            "value": f"{format_date(filters.get('dari')) if filters.get('dari') else 'Awal'} s.d. "
                     f"{format_date(filters.get('sampai')) if filters.get('sampai') else 'Sekarang'}",
        })
    else:
        items.append({"label": "Periode", "value": "Seluruh data"})
    if filters.get("kategori"):
        row = query_one("SELECT name FROM categories WHERE id = %s", (filters["kategori"],))
        items.append({"label": "Kategori", "value": row["name"] if row else "(tidak ditemukan)"})
    if filters.get("barang"):
        row = query_one("SELECT code, name FROM items WHERE id = %s", (filters["barang"],))
        items.append({"label": "Barang", "value": f"{row['code']} - {row['name']}" if row else "(tidak ditemukan)"})
    if filters.get("unit") and kind in ("keluar", "permintaan", "disetujui", "ditolak", "penggunaan"):
        row = query_one("SELECT name FROM units WHERE id = %s", (filters["unit"],))
        items.append({"label": "Unit Kerja", "value": row["name"] if row else "(tidak ditemukan)"})
    return items


# ---------------------------------------------------------------------------
# Data laporan
# ---------------------------------------------------------------------------
def get_report(filters: dict) -> dict:
    kind = filters["kind"]
    dari, sampai = filters.get("dari"), filters.get("sampai")
    category_id, item_id, unit_id = filters.get("kategori"), filters.get("barang"), filters.get("unit")
    sql_filters: list[str] = []
    params: list = []

    def add_date(column: str):
        if dari:
            sql_filters.append(f"{column} >= %s")
            params.append(dari)
        if sampai:
            sql_filters.append(f"{column} <= %s")
            params.append(sampai)

    title = REPORT_TYPES[kind]
    columns: list[dict] = []
    rows: list[dict] = []
    summary: list[dict] = []
    note = ""

    if kind == "stok":
        where = ["1=1"]
        p: list = []
        if category_id:
            where.append("i.category_id = %s")
            p.append(category_id)
        if item_id:
            where.append("i.id = %s")
            p.append(item_id)
        raw = query_all(
            f"""SELECT i.code, i.name, c.name AS category_name, i.unit, i.stock, i.min_stock, i.is_active
                FROM items i JOIN categories c ON c.id = i.category_id
                WHERE {' AND '.join(where)} ORDER BY c.name, i.name""",
            p,
        )
        columns = [
            {"key": "code", "label": "Kode", "type": "text", "width": 1.1},
            {"key": "name", "label": "Nama Barang", "type": "text", "width": 2.6},
            {"key": "category_name", "label": "Kategori", "type": "text", "width": 1.8},
            {"key": "unit", "label": "Satuan", "type": "text", "width": 0.8},
            {"key": "stock", "label": "Stok", "type": "int", "width": 0.7},
            {"key": "min_stock", "label": "Stok Min.", "type": "int", "width": 0.8},
            {"key": "status", "label": "Status", "type": "text", "width": 1.0},
        ]
        for r in raw:
            status = "Nonaktif" if not r["is_active"] else ("Habis" if r["stock"] == 0 else ("Menipis" if r["stock"] <= r["min_stock"] else "Tersedia"))
            rows.append({
                "code": r["code"], "name": r["name"], "category_name": r["category_name"], "unit": r["unit"],
                "stock": int(r["stock"]), "min_stock": int(r["min_stock"]), "status": status,
            })
        summary = [
            {"label": "Jenis Barang", "value": format_number(len(rows))},
            {"label": "Total Stok", "value": format_number(sum(int(r["stock"]) for r in rows))},
            {"label": "Stok Menipis", "value": format_number(sum(1 for r in rows if r["status"] == "Menipis"))},
            {"label": "Stok Habis", "value": format_number(sum(1 for r in rows if r["status"] == "Habis"))},
        ]
        note = "Tanggal dan unit kerja tidak membatasi laporan stok."

    elif kind in ("masuk", "keluar"):
        where = ["t.type = %s"]
        p: list = ["IN" if kind == "masuk" else "OUT"]
        if category_id:
            where.append("i.category_id = %s")
            p.append(category_id)
        if item_id:
            where.append("t.item_id = %s")
            p.append(item_id)
        if kind == "keluar" and unit_id:
            where.append("t.unit_id = %s")
            p.append(unit_id)
        date_clause: list[str] = []
        dp: list = []
        if dari:
            date_clause.append("t.trx_date >= %s")
            dp.append(dari)
        if sampai:
            date_clause.append("t.trx_date <= %s")
            dp.append(sampai)
        where.extend(date_clause)
        raw = query_all(
            f"""SELECT t.*, c.name AS category_name
                FROM stock_transactions t
                JOIN items i ON i.id = t.item_id
                JOIN categories c ON c.id = i.category_id
                WHERE {' AND '.join(where)}
                ORDER BY t.trx_date ASC, t.id ASC""",
            p + dp,
        )
        if kind == "masuk":
            columns = [
                {"key": "trx_code", "label": "ID Transaksi", "type": "text", "width": 1.7},
                {"key": "trx_date", "label": "Tanggal Masuk", "type": "text", "width": 1.0},
                {"key": "item_code", "label": "Kode", "type": "text", "width": 0.9},
                {"key": "item_name", "label": "Nama Barang", "type": "text", "width": 2.2},
                {"key": "category_name", "label": "Kategori", "type": "text", "width": 1.6},
                {"key": "quantity", "label": "Jumlah", "type": "int", "width": 0.7},
                {"key": "unit", "label": "Satuan", "type": "text", "width": 0.8},
                {"key": "source", "label": "Sumber Barang", "type": "text", "width": 1.7},
                {"key": "officer_name", "label": "Petugas", "type": "text", "width": 1.5},
                {"key": "notes", "label": "Keterangan", "type": "text", "width": 1.8},
            ]
            for r in raw:
                rows.append({
                    "trx_code": r["trx_code"], "trx_date": format_date(r["trx_date"]), "item_code": r["item_code"],
                    "item_name": r["item_name"], "category_name": r["category_name"], "quantity": int(r["quantity"]),
                    "unit": r["unit"], "source": r["source"] or "-", "officer_name": r["officer_name"],
                    "notes": r["notes"] or "-",
                })
            summary = [
                {"label": "Jumlah Transaksi", "value": format_number(len(rows))},
                {"label": "Total Kuantitas", "value": format_number(sum(r["quantity"] for r in rows))},
                {"label": "Jenis Barang", "value": format_number(len({r['item_code'] for r in rows}))},
            ]
        else:
            columns = [
                {"key": "trx_code", "label": "ID Transaksi", "type": "text", "width": 1.7},
                {"key": "trx_date", "label": "Tanggal Keluar", "type": "text", "width": 1.0},
                {"key": "item_code", "label": "Kode", "type": "text", "width": 0.9},
                {"key": "item_name", "label": "Nama Barang", "type": "text", "width": 2.0},
                {"key": "category_name", "label": "Kategori", "type": "text", "width": 1.5},
                {"key": "quantity", "label": "Jumlah", "type": "int", "width": 0.7},
                {"key": "unit", "label": "Satuan", "type": "text", "width": 0.7},
                {"key": "recipient", "label": "Penerima", "type": "text", "width": 1.6},
                {"key": "unit_name", "label": "Unit Kerja", "type": "text", "width": 1.6},
                {"key": "request_code", "label": "ID Permintaan", "type": "text", "width": 1.5},
                {"key": "officer_name", "label": "Petugas", "type": "text", "width": 1.5},
                {"key": "notes", "label": "Keterangan", "type": "text", "width": 1.6},
            ]
            for r in raw:
                rows.append({
                    "trx_code": r["trx_code"], "trx_date": format_date(r["trx_date"]), "item_code": r["item_code"],
                    "item_name": r["item_name"], "category_name": r["category_name"], "quantity": int(r["quantity"]),
                    "unit": r["unit"], "recipient": r["recipient"] or "-", "unit_name": r["unit_name"] or "-",
                    "request_code": r["request_code"] or "-", "officer_name": r["officer_name"], "notes": r["notes"] or "-",
                })
            summary = [
                {"label": "Jumlah Transaksi", "value": format_number(len(rows))},
                {"label": "Total Kuantitas", "value": format_number(sum(r["quantity"] for r in rows))},
                {"label": "Jenis Barang", "value": format_number(len({r['item_code'] for r in rows}))},
            ]

    elif kind == "penggunaan":
        where = ["t.type = 'OUT'"]
        p = []
        if category_id:
            where.append("i.category_id = %s")
            p.append(category_id)
        if item_id:
            where.append("t.item_id = %s")
            p.append(item_id)
        if unit_id:
            where.append("t.unit_id = %s")
            p.append(unit_id)
        if dari:
            where.append("t.trx_date >= %s")
            p.append(dari)
        if sampai:
            where.append("t.trx_date <= %s")
            p.append(sampai)
        raw = query_all(
            f"""SELECT t.item_code, t.item_name, c.name AS category_name, t.unit,
                       SUM(t.quantity) AS total_qty, COUNT(*) AS trx_count, MAX(t.trx_date) AS last_date
                FROM stock_transactions t
                JOIN items i ON i.id = t.item_id
                JOIN categories c ON c.id = i.category_id
                WHERE {' AND '.join(where)}
                GROUP BY t.item_id, t.item_code, t.item_name, c.name, t.unit
                ORDER BY total_qty DESC, t.item_name ASC""",
            p,
        )
        columns = [
            {"key": "item_code", "label": "Kode", "type": "text", "width": 1.0},
            {"key": "item_name", "label": "Nama Barang", "type": "text", "width": 3.0},
            {"key": "category_name", "label": "Kategori", "type": "text", "width": 2.0},
            {"key": "unit", "label": "Satuan", "type": "text", "width": 0.9},
            {"key": "total_qty", "label": "Total Keluar", "type": "int", "width": 1.0},
            {"key": "trx_count", "label": "Jml. Transaksi", "type": "int", "width": 1.1},
            {"key": "last_date", "label": "Keluar Terakhir", "type": "text", "width": 1.2},
        ]
        for r in raw:
            rows.append({
                "item_code": r["item_code"], "item_name": r["item_name"], "category_name": r["category_name"],
                "unit": r["unit"], "total_qty": int(r["total_qty"]), "trx_count": int(r["trx_count"]),
                "last_date": format_date(r["last_date"]),
            })
        summary = [
            {"label": "Jenis Barang Terpakai", "value": format_number(len(rows))},
            {"label": "Total Kuantitas Keluar", "value": format_number(sum(r["total_qty"] for r in rows))},
            {"label": "Total Transaksi", "value": format_number(sum(r["trx_count"] for r in rows))},
        ]

    else:
        # permintaan, disetujui, ditolak
        where = ["1=1"]
        p = []
        if kind == "disetujui":
            where.append("r.status IN ('Disetujui', 'Diproses', 'Selesai') AND r.approved_at IS NOT NULL")
        elif kind == "ditolak":
            where.append("r.status = 'Ditolak'")
        if unit_id:
            where.append("r.unit_id = %s")
            p.append(unit_id)
        if item_id:
            where.append("EXISTS (SELECT 1 FROM request_details rd WHERE rd.request_id = r.id AND rd.item_id = %s)")
            p.append(item_id)
        if category_id:
            where.append("EXISTS (SELECT 1 FROM request_details rd JOIN items i ON i.id = rd.item_id WHERE rd.request_id = r.id AND i.category_id = %s)")
            p.append(category_id)
        if dari:
            where.append("r.request_date >= %s")
            p.append(dari)
        if sampai:
            where.append("r.request_date <= %s")
            p.append(sampai)
        raw = query_all(
            f"""SELECT r.id, r.code, r.request_date, r.applicant_name, COALESCE(r.unit_name, '-') AS unit_name,
                       r.purpose, r.status, r.decision_note, r.completed_at, r.approved_at,
                       ap.approver_name, ap.created_at AS approval_at, ap.note AS approval_note,
                       (SELECT GROUP_CONCAT(CONCAT(rd.item_name, ' (', rd.quantity, ' ', rd.unit, ')') ORDER BY rd.id SEPARATOR ', ')
                        FROM request_details rd WHERE rd.request_id = r.id) AS items_text,
                       (SELECT COALESCE(SUM(rd.quantity), 0) FROM request_details rd WHERE rd.request_id = r.id) AS total_qty
                FROM requests r
                LEFT JOIN approvals ap ON ap.request_id = r.id
                WHERE {' AND '.join(where)}
                ORDER BY r.request_date ASC, r.id ASC""",
            p,
        )
        if kind == "permintaan":
            columns = [
                {"key": "code", "label": "ID Permintaan", "type": "text", "width": 1.5},
                {"key": "request_date", "label": "Tanggal", "type": "text", "width": 0.95},
                {"key": "applicant_name", "label": "Pemohon", "type": "text", "width": 1.5},
                {"key": "unit_name", "label": "Unit Kerja", "type": "text", "width": 1.5},
                {"key": "items_text", "label": "Daftar Barang", "type": "text", "width": 2.7},
                {"key": "total_qty", "label": "Total Jumlah", "type": "int", "width": 0.8},
                {"key": "purpose", "label": "Keperluan", "type": "text", "width": 2.0},
                {"key": "status", "label": "Status", "type": "text", "width": 0.95},
                {"key": "decision_note", "label": "Catatan Keputusan", "type": "text", "width": 1.8},
                {"key": "completed_at", "label": "Tanggal Selesai", "type": "text", "width": 1.05},
            ]
        else:
            columns = [
                {"key": "code", "label": "ID Permintaan", "type": "text", "width": 1.5},
                {"key": "request_date", "label": "Tanggal", "type": "text", "width": 0.95},
                {"key": "applicant_name", "label": "Pemohon", "type": "text", "width": 1.5},
                {"key": "unit_name", "label": "Unit Kerja", "type": "text", "width": 1.5},
                {"key": "items_text", "label": "Daftar Barang", "type": "text", "width": 2.7},
                {"key": "total_qty", "label": "Total Jumlah", "type": "int", "width": 0.8},
                {"key": "approver_name", "label": "Diputuskan Oleh", "type": "text", "width": 1.6},
                {"key": "approval_at", "label": "Tanggal Keputusan", "type": "text", "width": 1.15},
                {"key": "status", "label": "Status", "type": "text", "width": 0.95},
                {"key": "approval_note", "label": "Alasan Penolakan" if kind == "ditolak" else "Catatan Persetujuan", "type": "text", "width": 2.2},
            ]
        for r in raw:
            rows.append({
                "code": r["code"], "request_date": format_date(r["request_date"]), "applicant_name": r["applicant_name"],
                "unit_name": r["unit_name"], "items_text": r["items_text"] or "-", "total_qty": int(r["total_qty"]),
                "purpose": r["purpose"] or "-", "status": r["status"],
                "decision_note": r["decision_note"] or "-",
                "completed_at": format_date(r["completed_at"]),
                "approver_name": r["approver_name"] or "-",
                "approval_at": format_date(r["approval_at"], with_time=True),
                "approval_note": r["approval_note"] or r["decision_note"] or "-",
            })
        summary = [
            {"label": "Jumlah Permintaan", "value": format_number(len(rows))},
            {"label": "Total Kuantitas Barang", "value": format_number(sum(r["total_qty"] for r in rows))},
        ]
        if kind == "permintaan":
            summary.append({"label": "Permintaan Selesai", "value": format_number(sum(1 for r in rows if r["status"] == "Selesai"))})

    filter_items = _filter_description(kind, filters)
    period_text = next((f["value"] for f in filter_items if f["label"] == "Periode"), "Seluruh data")
    return {
        "kind": kind,
        "title": title,
        "period": period_text,
        "filters": filter_items,
        "columns": columns,
        "rows": rows,
        "summary": summary,
        "note": note,
    }


# ---------------------------------------------------------------------------
# PDF
# ---------------------------------------------------------------------------
def _pdf_text(value) -> str:
    text = "" if value is None else str(value)
    text = text.encode("cp1252", "replace").decode("cp1252")
    return xml_escape(text).replace("\n", "<br/>")


def _logo_file(settings: dict) -> Path | None:
    rel = (settings.get("logo_path") or "img/logo.png").lstrip("/")
    if not (rel.startswith("img/") or rel.startswith("uploads/")):
        return None
    path = Path(current_app.static_folder) / rel
    return path if path.exists() else None


def build_pdf(report: dict, settings: dict, printed_by: str) -> BytesIO:
    landscape_mode = len(report["columns"]) > 5
    page_size = landscape(A4) if landscape_mode else A4
    buffer = BytesIO()
    doc = SimpleDocTemplate(
        buffer, pagesize=page_size,
        leftMargin=1.25 * cm, rightMargin=1.25 * cm, topMargin=1.2 * cm, bottomMargin=1.35 * cm,
        title=report["title"], author=settings.get("app_name", "MahkamahJanthoATK"),
    )
    content_width = page_size[0] - doc.leftMargin - doc.rightMargin

    body_style = ParagraphStyle("body", fontName="Helvetica", fontSize=7.6, leading=9.6, textColor=INK)
    body_right = ParagraphStyle("body_right", parent=body_style, alignment=2)
    header_style = ParagraphStyle("thead", fontName="Helvetica-Bold", fontSize=7.3, leading=9, textColor=colors.white, alignment=1)
    right_align = {c["key"] for c in report["columns"] if c["type"] == "int"}

    institution_lines = [
        f"<b><font size=13 color='#075d37'>{_pdf_text(settings.get('institution_name', ''))}</font></b>",
        _pdf_text(settings.get("institution_address", "")) or "-",
    ]
    contact_parts = [p for p in [settings.get("institution_phone"), settings.get("institution_email"), settings.get("institution_website")] if p]
    if contact_parts:
        institution_lines.append(_pdf_text(" | ".join(contact_parts)))
    header_text = Paragraph(
        "<br/>".join(institution_lines) + "<br/>"
        + f"<font size=10 color='#075d37'><b>{_pdf_text(report['title'])}</b></font><br/>"
        + f"<font size=8 color='#5b6b62'>Periode: {_pdf_text(report['period'])}</font>",
        ParagraphStyle("head", fontName="Helvetica", fontSize=8.5, leading=12, textColor=INK),
    )
    logo_file = _logo_file(settings)
    if logo_file:
        logo = Image(str(logo_file), width=1.5 * cm, height=1.85 * cm, kind="proportional")
        header = Table([[logo, header_text]], colWidths=[2.1 * cm, content_width - 2.1 * cm])
        header.setStyle(TableStyle([
            ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
            ("LEFTPADDING", (0, 0), (-1, -1), 0), ("RIGHTPADDING", (0, 0), (-1, -1), 0),
            ("TOPPADDING", (0, 0), (-1, -1), 0), ("BOTTOMPADDING", (0, 0), (-1, -1), 0),
        ]))
    else:
        header = header_text

    story: list = [header, Spacer(1, 0.25 * cm)]
    rule = Table([[""]], colWidths=[content_width], rowHeights=[0.08 * cm])
    rule.setStyle(TableStyle([("BACKGROUND", (0, 0), (-1, -1), GREEN), ("LINEBELOW", (0, 0), (-1, -1), 1.2, GOLD)]))
    story.extend([rule, Spacer(1, 0.28 * cm)])

    # Informasi filter dan ringkasan
    filter_text = "; ".join(f"<b>{_pdf_text(f['label'])}:</b> {_pdf_text(f['value'])}" for f in report["filters"])
    summary_text = " &nbsp;|&nbsp; ".join(f"{_pdf_text(s['label'])}: <b>{_pdf_text(s['value'])}</b>" for s in report["summary"])
    info = f"<font size=8>{filter_text}</font>"
    if summary_text:
        info += f"<br/><font size=8>{summary_text}</font>"
    if report.get("note"):
        info += f"<br/><font size=7.5 color='#718078'>{_pdf_text(report['note'])}</font>"
    story.extend([Paragraph(info, ParagraphStyle("info", fontName="Helvetica", fontSize=8, leading=11, textColor=INK)), Spacer(1, 0.22 * cm)])

    total_weight = sum(c.get("width", 1.5) for c in report["columns"])
    col_widths = [content_width * c.get("width", 1.5) / total_weight for c in report["columns"]]

    table_data = [[Paragraph(_pdf_text(c["label"]), header_style) for c in report["columns"]]]
    if report["rows"]:
        for row in report["rows"]:
            cells = []
            for col in report["columns"]:
                value = row.get(col["key"], "-")
                if isinstance(value, int):
                    value = format_number(value)
                style = body_right if col["key"] in right_align else body_style
                cells.append(Paragraph(_pdf_text(value if value not in (None, "") else "-"), style))
            table_data.append(cells)
    else:
        table_data.append([Paragraph("Tidak ada data yang sesuai dengan filter.", body_style)] + [""] * (len(report["columns"]) - 1))

    table = Table(table_data, colWidths=col_widths, repeatRows=1)
    table_style = [
        ("BACKGROUND", (0, 0), (-1, 0), GREEN),
        ("TEXTCOLOR", (0, 0), (-1, 0), colors.white),
        ("VALIGN", (0, 0), (-1, -1), "TOP"),
        ("GRID", (0, 0), (-1, -1), 0.35, LINE),
        ("LINEBELOW", (0, 0), (-1, 0), 0.8, GOLD),
        ("LEFTPADDING", (0, 0), (-1, -1), 3.5), ("RIGHTPADDING", (0, 0), (-1, -1), 3.5),
        ("TOPPADDING", (0, 0), (-1, -1), 3.2), ("BOTTOMPADDING", (0, 0), (-1, -1), 3.2),
    ]
    for idx in range(1, len(table_data)):
        if idx % 2 == 0:
            table_style.append(("BACKGROUND", (0, idx), (-1, idx), colors.HexColor("#f5f9f6")))
    if not report["rows"]:
        table_style.append(("SPAN", (0, 1), (-1, 1)))
    table.setStyle(TableStyle(table_style))
    story.append(table)

    printed_at = format_date(now_wib(), with_time=True)
    footer_left = f"{settings.get('app_name', 'MahkamahJanthoATK')} - Dicetak oleh {printed_by} pada {printed_at}"

    def draw_footer(canvas_obj, doc_obj):
        canvas_obj.saveState()
        canvas_obj.setStrokeColor(LINE)
        canvas_obj.setLineWidth(0.5)
        canvas_obj.line(doc_obj.leftMargin, 0.9 * cm, page_size[0] - doc_obj.rightMargin, 0.9 * cm)
        canvas_obj.setFont("Helvetica", 7.2)
        canvas_obj.setFillColor(MUTED)
        canvas_obj.drawString(doc_obj.leftMargin, 0.55 * cm, footer_left[:140])
        canvas_obj.drawRightString(page_size[0] - doc_obj.rightMargin, 0.55 * cm, f"Halaman {doc_obj.page}")
        canvas_obj.restoreState()

    doc.build(story, onFirstPage=draw_footer, onLaterPages=draw_footer)
    buffer.seek(0)
    return buffer


# ---------------------------------------------------------------------------
# Excel
# ---------------------------------------------------------------------------
def build_excel(report: dict, settings: dict, printed_by: str) -> BytesIO:
    wb = Workbook()
    ws = wb.active
    sheet_name = "".join(ch for ch in report["title"].replace("Laporan ", "") if ch not in "[]:*?/\\")[:31] or "Laporan"
    ws.title = sheet_name

    green_fill = PatternFill("solid", fgColor="075D37")
    gold_fill = PatternFill("solid", fgColor="D9BD36")
    soft_fill = PatternFill("solid", fgColor="F1F7F3")
    header_fill = PatternFill("solid", fgColor="0A7A45")
    thin = Side(style="thin", color="C9D8CE")
    border = Border(left=thin, right=thin, top=thin, bottom=thin)
    dark_font = Font(name="Calibri", size=10, color="20332A")
    bold_font = Font(name="Calibri", size=10, bold=True, color="20332A")

    ncols = len(report["columns"])
    last_col = get_column_letter(ncols)
    ws.merge_cells(f"A1:{last_col}1")
    ws["A1"] = settings.get("institution_name", "Mahkamah Syar'iyah Jantho")
    ws["A1"].font = Font(name="Calibri", size=14, bold=True, color="075D37")
    ws["A1"].alignment = Alignment(horizontal="center")
    ws.merge_cells(f"A2:{last_col}2")
    ws["A2"] = report["title"]
    ws["A2"].font = Font(name="Calibri", size=12, bold=True, color="20332A")
    ws["A2"].alignment = Alignment(horizontal="center")
    ws.merge_cells(f"A3:{last_col}3")
    ws["A3"] = "Periode: " + report["period"]
    ws["A3"].font = Font(name="Calibri", size=10, italic=True, color="53645A")
    ws["A3"].alignment = Alignment(horizontal="center")
    ws.row_dimensions[1].height = 22
    ws.row_dimensions[3].height = 18
    ws["A4"].fill = gold_fill
    for col_idx in range(1, ncols + 1):
        ws.cell(row=4, column=col_idx).fill = gold_fill
    ws.row_dimensions[4].height = 5

    header_row = 6
    for col_idx, col in enumerate(report["columns"], start=1):
        cell = ws.cell(row=header_row, column=col_idx, value=col["label"])
        cell.font = Font(name="Calibri", size=10, bold=True, color="FFFFFF")
        cell.fill = header_fill
        cell.alignment = Alignment(horizontal="center", vertical="center", wrap_text=True)
        cell.border = border
    ws.row_dimensions[header_row].height = 28

    for r_idx, row in enumerate(report["rows"], start=header_row + 1):
        for c_idx, col in enumerate(report["columns"], start=1):
            value = row.get(col["key"], "")
            cell = ws.cell(row=r_idx, column=c_idx, value=value)
            cell.font = dark_font
            cell.border = border
            is_int = col["type"] == "int"
            cell.alignment = Alignment(
                horizontal="right" if is_int else "left", vertical="top", wrap_text=not is_int,
            )
            if is_int and isinstance(value, int):
                cell.number_format = "#,##0"
            if r_idx % 2 == 0:
                cell.fill = soft_fill

    if not report["rows"]:
        ws.merge_cells(start_row=header_row + 1, start_column=1, end_row=header_row + 1, end_column=ncols)
        cell = ws.cell(row=header_row + 1, column=1, value="Tidak ada data yang sesuai dengan filter.")
        cell.font = Font(name="Calibri", size=10, italic=True, color="718078")
        cell.alignment = Alignment(horizontal="center", vertical="center")
        cell.border = border

    last_row = max(header_row + 1, header_row + len(report["rows"]))
    ws.auto_filter.ref = f"A{header_row}:{last_col}{last_row}"
    ws.freeze_panes = f"A{header_row + 1}"

    for c_idx, col in enumerate(report["columns"], start=1):
        longest = len(str(col["label"]))
        for row in report["rows"]:
            text_val = str(row.get(col["key"], ""))
            longest = max(longest, max((len(part) for part in text_val.split("\n")), default=0))
        width = min(max(10, longest + 2), 52 if col["type"] != "int" else 14)
        if col["label"] in ("Daftar Barang", "Keperluan", "Catatan Keputusan", "Alasan Penolakan", "Catatan Persetujuan", "Keterangan"):
            width = min(max(width, 30), 52)
        ws.column_dimensions[get_column_letter(c_idx)].width = width

    footer_row = last_row + 2
    ws.merge_cells(start_row=footer_row, start_column=1, end_row=footer_row, end_column=ncols)
    ws.cell(row=footer_row, column=1, value="Dicetak dari {} oleh {} pada {}".format(
        settings.get("app_name", "MahkamahJanthoATK"), printed_by, format_date(now_wib(), with_time=True)
    )).font = Font(name="Calibri", size=9, italic=True, color="718078")
    ws.page_setup.orientation = "landscape" if ncols > 5 else "portrait"
    ws.page_setup.fitToWidth = 1
    ws.page_setup.fitToHeight = 0
    ws.sheet_properties.pageSetUpPr.fitToPage = True
    ws.print_title_rows = f"1:{header_row}"
    ws.print_options.horizontalCentered = True

    # Lembar ringkasan
    info = wb.create_sheet("Ringkasan")
    info.column_dimensions["A"].width = 32
    info.column_dimensions["B"].width = 60
    info["A1"] = "Ringkasan " + report["title"]
    info["A1"].font = Font(name="Calibri", size=13, bold=True, color="075D37")
    r = 3
    for item in report["filters"]:
        info.cell(row=r, column=1, value=item["label"]).font = bold_font
        info.cell(row=r, column=2, value=item["value"]).font = dark_font
        r += 1
    r += 1
    info.cell(row=r, column=1, value="Ringkasan").font = Font(name="Calibri", size=11, bold=True, color="075D37")
    r += 1
    for item in report["summary"]:
        c1 = info.cell(row=r, column=1, value=item["label"])
        c2 = info.cell(row=r, column=2, value=item["value"])
        c1.font = bold_font
        c2.font = dark_font
        c1.fill = soft_fill
        c1.border = border
        c2.border = border
        r += 1
    info.cell(row=r + 1, column=1, value="Dicetak oleh").font = bold_font
    info.cell(row=r + 1, column=2, value=f"{printed_by} - {format_date(now_wib(), with_time=True)}").font = dark_font

    buffer = BytesIO()
    wb.save(buffer)
    buffer.seek(0)
    return buffer
