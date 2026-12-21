"""Fungsi bantu yang dipakai beberapa blueprint."""
from __future__ import annotations

from flask import abort

from ..db import query_all, query_one


def attach_request_summaries(rows: list[dict], key: str = "id") -> list[dict]:
    """Lampirkan daftar barang, total jumlah, dan jumlah jenis ke baris permintaan."""
    if not rows:
        return rows
    ids = [row[key] for row in rows]
    placeholders = ",".join(["%s"] * len(ids))
    details = query_all(
        f"""SELECT request_id, item_id, item_code, item_name, unit, quantity
            FROM request_details WHERE request_id IN ({placeholders}) ORDER BY id""",
        ids,
    )
    by_request: dict[int, list[dict]] = {}
    for d in details:
        by_request.setdefault(d["request_id"], []).append(d)
    for row in rows:
        items = by_request.get(row[key], [])
        row["items"] = items
        row["total_qty"] = sum(int(x["quantity"]) for x in items)
        row["item_count"] = len(items)
    return rows


def get_request_detail_bundle(request_id: int) -> dict:
    req = query_one(
        """SELECT r.*, u.username AS applicant_username, u.full_name AS applicant_profile_name,
                  ap.id AS approval_id, ap.approver_name, ap.decision AS approval_decision,
                  ap.note AS approval_note, ap.created_at AS approval_at
           FROM requests r
           JOIN users u ON u.id = r.applicant_id
           LEFT JOIN approvals ap ON ap.request_id = r.id
           WHERE r.id = %s""",
        (request_id,),
    )
    if not req:
        abort(404)
    details = query_all(
        """SELECT rd.*, i.stock, i.min_stock, i.is_active, c.name AS category_name
           FROM request_details rd
           JOIN items i ON i.id = rd.item_id
           JOIN categories c ON c.id = i.category_id
           WHERE rd.request_id = %s ORDER BY rd.id""",
        (request_id,),
    )
    for d in details:
        d["stock_enough"] = int(d["stock"]) >= int(d["quantity"])
    transactions = query_all(
        "SELECT * FROM stock_transactions WHERE request_id = %s ORDER BY id",
        (request_id,),
    )
    approvals = query_all(
        """SELECT a.*, u.username AS approver_username
           FROM approvals a LEFT JOIN users u ON u.id = a.approver_id
           WHERE a.request_id = %s ORDER BY a.id DESC""",
        (request_id,),
    )
    return {"req": req, "details": details, "transactions": transactions, "approvals": approvals}


def can_view_request(user: dict, req: dict) -> bool:
    """Pemohon selalu boleh melihat miliknya; peran lain sesuai izin."""
    if int(req["applicant_id"]) == int(user["id"]):
        return True
    return bool(user.get("permissions", set()) & {
        "requests.view_all", "approvals.view", "approvals.decide", "requests.process", "stock.out",
    })
