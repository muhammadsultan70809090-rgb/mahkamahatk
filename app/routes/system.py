"""Administrasi sistem: pengguna, hak akses, unit kerja, pengaturan, dan log aktivitas."""
from __future__ import annotations

import io
import json
import re
from uuid import uuid4

import pymysql
from flask import Blueprint, current_app, flash, g, redirect, render_template, request, url_for
from PIL import Image, UnidentifiedImageError
from werkzeug.security import generate_password_hash

from ..db import query_all, query_one, scalar, transaction
from ..decorators import login_required, permission_required
from ..utils import (
    ALL_PERMISSIONS,
    DEFAULT_SETTINGS,
    PERMISSION_GROUPS,
    ROLE_CORE_PERMISSIONS,
    SYSTEM_DASHBOARD_PERMISSIONS,
    build_pagination,
    clean_text,
    get_settings,
    log_activity,
    now_wib,
    parse_date,
    parse_permissions,
    to_int,
    today_wib,
)

bp = Blueprint("system", __name__)

USERNAME_RE = re.compile(r"^[a-z0-9._-]{4,30}$")
EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")


def _other_active_managers(cur, exclude_user_id: int) -> bool:
    cur.execute(
        """SELECT r.permissions FROM users u JOIN roles r ON r.id = u.role_id
           WHERE u.is_active = 1 AND u.id <> %s""",
        (exclude_user_id,),
    )
    return any("users.manage" in parse_permissions(row["permissions"]) for row in cur.fetchall())


def _upsert_setting(cur, key: str, value: str) -> None:
    cur.execute(
        """INSERT INTO settings (setting_key, setting_value, updated_at) VALUES (%s, %s, %s)
           ON DUPLICATE KEY UPDATE setting_value = VALUES(setting_value), updated_at = VALUES(updated_at)""",
        (key, value, now_wib()),
    )


# ---------------------------------------------------------------------------
# Dashboard administrator sistem
# ---------------------------------------------------------------------------
@bp.get("/sistem")
@login_required
@permission_required(*SYSTEM_DASHBOARD_PERMISSIONS)
def dashboard():
    today = today_wib()
    stats = query_one(
        """SELECT
             (SELECT COUNT(*) FROM users) AS total_users,
             (SELECT COUNT(*) FROM users WHERE is_active = 1) AS active_users,
             (SELECT COUNT(*) FROM roles) AS total_roles,
             (SELECT COUNT(*) FROM units) AS total_units,
             (SELECT COUNT(*) FROM items) AS total_items,
             (SELECT COUNT(*) FROM activity_logs WHERE DATE(created_at) = %s) AS today_logs
        """,
        (today,),
    )
    role_counts = query_all(
        """SELECT r.id, r.name, r.code, COUNT(u.id) AS total,
                  COALESCE(SUM(u.is_active = 1), 0) AS active
           FROM roles r LEFT JOIN users u ON u.role_id = r.id
           GROUP BY r.id, r.name, r.code ORDER BY r.id"""
    )
    recent_logs = query_all(
        """SELECT username, role_code, action, description, created_at
           FROM activity_logs ORDER BY created_at DESC, id DESC LIMIT 8"""
    )
    return render_template("system/dashboard.html", stats=stats, role_counts=role_counts, recent_logs=recent_logs)


# ---------------------------------------------------------------------------
# Manajemen pengguna
# ---------------------------------------------------------------------------
def _users_context(q: str, role_filter: int | None):
    where = ["1=1"]
    params: list = []
    if q:
        where.append("(u.username LIKE %s OR u.full_name LIKE %s OR u.nip LIKE %s)")
        like = f"%{q}%"
        params.extend([like, like, like])
    if role_filter:
        where.append("u.role_id = %s")
        params.append(role_filter)
    rows = query_all(
        f"""SELECT u.id, u.username, u.full_name, u.nip, u.unit_id, u.role_id, u.is_active,
                   u.last_login_at, u.created_at, r.name AS role_name, r.code AS role_code,
                   un.name AS unit_name
            FROM users u JOIN roles r ON r.id = u.role_id
            LEFT JOIN units un ON un.id = u.unit_id
            WHERE {' AND '.join(where)}
            ORDER BY u.is_active DESC, u.full_name""",
        params,
    )
    roles = query_all("SELECT id, code, name FROM roles ORDER BY id")
    units = query_all("SELECT id, name FROM units ORDER BY name")
    summary = query_one(
        """SELECT COUNT(*) AS total, COALESCE(SUM(is_active = 1), 0) AS active,
                  COALESCE(SUM(is_active = 0), 0) AS inactive FROM users"""
    )
    return {
        "users": rows, "roles": roles, "units": units, "q": q,
        "role_filter": role_filter, "summary": summary,
    }


def _parse_user_form():
    data = {
        "username": clean_text(request.form.get("username"), 30).lower(),
        "full_name": clean_text(request.form.get("full_name"), 100),
        "nip": clean_text(request.form.get("nip"), 30),
        "unit_id": to_int(request.form.get("unit_id")),
        "role_id": to_int(request.form.get("role_id")),
        "is_active": 1 if request.form.get("is_active") == "1" else 0,
    }
    errors: list[str] = []
    if not USERNAME_RE.fullmatch(data["username"]):
        errors.append("Username 4-30 karakter; hanya huruf kecil, angka, titik, garis bawah, atau strip.")
    if len(data["full_name"]) < 3:
        errors.append("Nama lengkap minimal 3 karakter.")
    if not data["role_id"]:
        errors.append("Peran pengguna wajib dipilih.")
    return data, errors


@bp.get("/pengguna")
@login_required
@permission_required("users.manage")
def users():
    q = (request.args.get("q") or "").strip()[:100]
    role_filter = to_int(request.args.get("peran"))
    return render_template("system/users.html", **_users_context(q, role_filter))


@bp.post("/pengguna")
@login_required
@permission_required("users.manage")
def user_create():
    data, errors = _parse_user_form()
    password = request.form.get("password") or ""
    if len(password) < 8:
        errors.append("Password minimal 8 karakter.")
    if errors:
        for message in errors:
            flash(message, "error")
        return redirect(url_for("system.users"))

    try:
        with transaction() as cur:
            cur.execute("SELECT id FROM roles WHERE id = %s", (data["role_id"],))
            role = cur.fetchone()
            if not role:
                raise ValueError("Peran yang dipilih tidak ditemukan.")
            if data["unit_id"] is not None:
                cur.execute("SELECT id FROM units WHERE id = %s", (data["unit_id"],))
                if not cur.fetchone():
                    raise ValueError("Unit kerja yang dipilih tidak ditemukan.")
            cur.execute("SELECT id FROM users WHERE username = %s", (data["username"],))
            if cur.fetchone():
                raise ValueError("Username sudah digunakan.")
            now = now_wib()
            cur.execute(
                """INSERT INTO users (username, password_hash, full_name, nip, unit_id, role_id, is_active, created_at, updated_at)
                   VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s)""",
                (data["username"], generate_password_hash(password), data["full_name"], data["nip"] or None,
                 data["unit_id"], data["role_id"], data["is_active"], now, now),
            )
            log_activity(cur, "PENGGUNA_DITAMBAH", f"Akun {data['username']} ({data['full_name']}) dibuat.", actor=g.user)
    except ValueError as exc:
        flash(str(exc), "error")
        return redirect(url_for("system.users"))
    except pymysql.err.IntegrityError:
        flash("Username sudah digunakan. Gunakan username lain.", "error")
        return redirect(url_for("system.users"))
    flash(f"Akun {data['username']} berhasil dibuat.", "success")
    return redirect(url_for("system.users"))


@bp.post("/pengguna/<int:user_id>/edit")
@login_required
@permission_required("users.manage")
def user_edit(user_id: int):
    data, errors = _parse_user_form()
    password = request.form.get("password") or ""
    if password and len(password) < 8:
        errors.append("Password baru minimal 8 karakter (kosongkan bila tidak diubah).")
    if errors:
        for message in errors:
            flash(message, "error")
        return redirect(url_for("system.users"))

    try:
        with transaction() as cur:
            cur.execute(
                """SELECT u.id, u.username, u.role_id, u.is_active, r.permissions
                   FROM users u JOIN roles r ON r.id = u.role_id WHERE u.id = %s FOR UPDATE""",
                (user_id,),
            )
            target = cur.fetchone()
            if not target:
                raise ValueError("Pengguna tidak ditemukan.")
            cur.execute("SELECT id, code, name, permissions FROM roles WHERE id = %s", (data["role_id"],))
            new_role = cur.fetchone()
            if not new_role:
                raise ValueError("Peran yang dipilih tidak ditemukan.")
            if data["unit_id"] is not None:
                cur.execute("SELECT id FROM units WHERE id = %s", (data["unit_id"],))
                if not cur.fetchone():
                    raise ValueError("Unit kerja yang dipilih tidak ditemukan.")
            cur.execute("SELECT id FROM users WHERE username = %s AND id <> %s", (data["username"], user_id))
            if cur.fetchone():
                raise ValueError("Username sudah digunakan oleh akun lain.")

            if user_id == g.user["id"]:
                if data["role_id"] != target["role_id"]:
                    raise ValueError("Anda tidak dapat mengubah peran akun sendiri.")
                if not data["is_active"]:
                    raise ValueError("Anda tidak dapat menonaktifkan akun sendiri.")

            was_manager = bool(target["is_active"]) and "users.manage" in parse_permissions(target["permissions"])
            will_be_manager = bool(data["is_active"]) and "users.manage" in parse_permissions(new_role["permissions"])
            if was_manager and not will_be_manager and not _other_active_managers(cur, user_id):
                raise ValueError("Harus tersisa minimal satu pengguna aktif yang dapat mengelola pengguna.")

            now = now_wib()
            if password:
                cur.execute(
                    """UPDATE users SET username = %s, full_name = %s, nip = %s, unit_id = %s, role_id = %s,
                              is_active = %s, password_hash = %s, updated_at = %s WHERE id = %s""",
                    (data["username"], data["full_name"], data["nip"] or None, data["unit_id"], data["role_id"],
                     data["is_active"], generate_password_hash(password), now, user_id),
                )
                extra = " Password direset."
            else:
                cur.execute(
                    """UPDATE users SET username = %s, full_name = %s, nip = %s, unit_id = %s, role_id = %s,
                              is_active = %s, updated_at = %s WHERE id = %s""",
                    (data["username"], data["full_name"], data["nip"] or None, data["unit_id"], data["role_id"],
                     data["is_active"], now, user_id),
                )
                extra = ""
            log_activity(
                cur, "PENGGUNA_DIUBAH",
                f"Akun {target['username']} diperbarui menjadi {data['username']} ({new_role['name']}, {'aktif' if data['is_active'] else 'nonaktif'}).{extra}",
                actor=g.user,
            )
    except ValueError as exc:
        flash(str(exc), "error")
        return redirect(url_for("system.users"))
    except pymysql.err.IntegrityError:
        flash("Username sudah digunakan atau data melanggar aturan database.", "error")
        return redirect(url_for("system.users"))
    flash(f"Akun {data['username']} berhasil diperbarui.{(' ' + extra.strip()) if extra else ''}", "success")
    return redirect(url_for("system.users"))


@bp.post("/pengguna/<int:user_id>/hapus")
@login_required
@permission_required("users.manage")
def user_delete(user_id: int):
    if user_id == g.user["id"]:
        flash("Anda tidak dapat menghapus akun sendiri.", "error")
        return redirect(url_for("system.users"))
    try:
        with transaction() as cur:
            cur.execute(
                """SELECT u.id, u.username, u.full_name, u.is_active, r.permissions
                   FROM users u JOIN roles r ON r.id = u.role_id WHERE u.id = %s FOR UPDATE""",
                (user_id,),
            )
            target = cur.fetchone()
            if not target:
                raise ValueError("Pengguna tidak ditemukan.")
            if target["is_active"] and "users.manage" in parse_permissions(target["permissions"]) and not _other_active_managers(cur, user_id):
                raise ValueError("Akun tidak dapat dihapus karena merupakan satu-satunya pengelola pengguna yang aktif.")
            cur.execute(
                """SELECT (SELECT COUNT(*) FROM requests WHERE applicant_id = %s)
                        + (SELECT COUNT(*) FROM approvals WHERE approver_id = %s)
                        + (SELECT COUNT(*) FROM stock_transactions WHERE officer_id = %s) AS refs""",
                (user_id, user_id, user_id),
            )
            if int(cur.fetchone()["refs"]) > 0:
                raise ValueError(
                    f"Akun {target['username']} sudah memiliki riwayat permintaan, persetujuan, atau transaksi. "
                    "Nonaktifkan akun agar riwayat tetap utuh."
                )
            cur.execute("DELETE FROM users WHERE id = %s", (user_id,))
            log_activity(cur, "PENGGUNA_DIHAPUS", f"Akun {target['username']} ({target['full_name']}) dihapus.", actor=g.user)
    except ValueError as exc:
        flash(str(exc), "error")
        return redirect(url_for("system.users"))
    except pymysql.err.IntegrityError:
        flash("Akun tidak dapat dihapus karena masih terhubung dengan data lain. Nonaktifkan akun tersebut.", "error")
        return redirect(url_for("system.users"))
    flash(f"Akun {target['username']} berhasil dihapus.", "success")
    return redirect(url_for("system.users"))


# ---------------------------------------------------------------------------
# Hak akses peran
# ---------------------------------------------------------------------------
@bp.get("/hak-akses")
@login_required
@permission_required("roles.manage")
def roles():
    rows = query_all(
        """SELECT r.id, r.code, r.name, r.description, r.permissions,
                  COUNT(u.id) AS user_count, COALESCE(SUM(u.is_active = 1), 0) AS active_count
           FROM roles r LEFT JOIN users u ON u.role_id = r.id
           GROUP BY r.id, r.code, r.name, r.description, r.permissions ORDER BY r.id"""
    )
    for row in rows:
        row["permission_set"] = set(parse_permissions(row["permissions"]))
        row["core_set"] = ROLE_CORE_PERMISSIONS.get(row["code"], set())
    return render_template("system/roles.html", roles=rows, permission_groups=PERMISSION_GROUPS)


@bp.post("/hak-akses/<int:role_id>")
@login_required
@permission_required("roles.manage")
def role_update(role_id: int):
    selected = request.form.getlist("permissions")
    role = query_one("SELECT id, code, name FROM roles WHERE id = %s", (role_id,))
    if not role:
        flash("Peran tidak ditemukan.", "error")
        return redirect(url_for("system.roles"))
    unknown = [p for p in selected if p not in ALL_PERMISSIONS]
    if unknown:
        flash("Terdapat izin yang tidak dikenali. Muat ulang halaman lalu coba lagi.", "error")
        return redirect(url_for("system.roles"))
    perms = sorted(set(selected))
    core = ROLE_CORE_PERMISSIONS.get(role["code"], set())
    missing_core = sorted(core - set(perms))
    if missing_core:
        flash(
            f"Izin inti untuk peran {role['name']} tidak boleh dicabut: {', '.join(missing_core)}.",
            "error",
        )
        return redirect(url_for("system.roles"))
    with transaction() as cur:
        cur.execute(
            "UPDATE roles SET permissions = %s, updated_at = %s WHERE id = %s",
            (json.dumps(perms), now_wib(), role_id),
        )
        log_activity(
            cur, "HAK_AKSES_DIUBAH",
            f"Hak akses peran {role['name']} diperbarui ({len(perms)} izin).",
            actor=g.user,
        )
    flash(f"Hak akses peran {role['name']} berhasil diperbarui. Menu dan akses pengguna mengikuti izin baru pada permintaan berikutnya.", "success")
    return redirect(url_for("system.roles"))


# ---------------------------------------------------------------------------
# Unit kerja
# ---------------------------------------------------------------------------
@bp.get("/unit-kerja")
@login_required
@permission_required("units.manage")
def units():
    rows = query_all(
        """SELECT un.id, un.name,
                  (SELECT COUNT(*) FROM users u WHERE u.unit_id = un.id) AS user_count,
                  (SELECT COUNT(*) FROM requests r WHERE r.unit_id = un.id) AS request_count,
                  (SELECT COUNT(*) FROM stock_transactions t WHERE t.unit_id = un.id) AS trx_count
           FROM units un ORDER BY un.name"""
    )
    return render_template("system/units.html", units=rows)


@bp.post("/unit-kerja")
@login_required
@permission_required("units.manage")
def unit_create():
    name = clean_text(request.form.get("name"), 120)
    if len(name) < 2:
        flash("Nama unit kerja minimal 2 karakter.", "error")
        return redirect(url_for("system.units"))
    if query_one("SELECT id FROM units WHERE LOWER(name) = LOWER(%s)", (name,)):
        flash("Unit kerja dengan nama tersebut sudah ada.", "error")
        return redirect(url_for("system.units"))
    try:
        with transaction() as cur:
            cur.execute(
                "INSERT INTO units (name, created_at, updated_at) VALUES (%s, %s, %s)",
                (name, now_wib(), now_wib()),
            )
            log_activity(cur, "UNIT_DITAMBAH", f"Unit kerja {name} ditambahkan.", actor=g.user)
    except pymysql.err.IntegrityError:
        flash("Unit kerja dengan nama tersebut sudah ada.", "error")
        return redirect(url_for("system.units"))
    flash(f"Unit kerja {name} berhasil ditambahkan.", "success")
    return redirect(url_for("system.units"))


@bp.post("/unit-kerja/<int:unit_id>/edit")
@login_required
@permission_required("units.manage")
def unit_edit(unit_id: int):
    name = clean_text(request.form.get("name"), 120)
    if len(name) < 2:
        flash("Nama unit kerja minimal 2 karakter.", "error")
        return redirect(url_for("system.units"))
    try:
        with transaction() as cur:
            cur.execute("SELECT id, name FROM units WHERE id = %s FOR UPDATE", (unit_id,))
            unit = cur.fetchone()
            if not unit:
                raise ValueError("Unit kerja tidak ditemukan.")
            cur.execute("SELECT id FROM units WHERE LOWER(name) = LOWER(%s) AND id <> %s", (name, unit_id))
            if cur.fetchone():
                raise ValueError("Unit kerja dengan nama tersebut sudah ada.")
            cur.execute("UPDATE units SET name = %s, updated_at = %s WHERE id = %s", (name, now_wib(), unit_id))
            log_activity(cur, "UNIT_DIUBAH", f"Unit kerja {unit['name']} diubah menjadi {name}.", actor=g.user)
    except ValueError as exc:
        flash(str(exc), "error")
        return redirect(url_for("system.units"))
    except pymysql.err.IntegrityError:
        flash("Unit kerja dengan nama tersebut sudah ada.", "error")
        return redirect(url_for("system.units"))
    flash(f"Unit kerja {name} berhasil diperbarui.", "success")
    return redirect(url_for("system.units"))


@bp.post("/unit-kerja/<int:unit_id>/hapus")
@login_required
@permission_required("units.manage")
def unit_delete(unit_id: int):
    try:
        with transaction() as cur:
            cur.execute("SELECT id, name FROM units WHERE id = %s FOR UPDATE", (unit_id,))
            unit = cur.fetchone()
            if not unit:
                raise ValueError("Unit kerja tidak ditemukan.")
            cur.execute(
                """SELECT (SELECT COUNT(*) FROM users WHERE unit_id = %s)
                        + (SELECT COUNT(*) FROM requests WHERE unit_id = %s)
                        + (SELECT COUNT(*) FROM stock_transactions WHERE unit_id = %s) AS refs""",
                (unit_id, unit_id, unit_id),
            )
            if int(cur.fetchone()["refs"]) > 0:
                raise ValueError(
                    f"Unit kerja {unit['name']} masih digunakan oleh data pengguna, permintaan, atau transaksi. "
                    "Pindahkan data terkait sebelum menghapus."
                )
            cur.execute("DELETE FROM units WHERE id = %s", (unit_id,))
            log_activity(cur, "UNIT_DIHAPUS", f"Unit kerja {unit['name']} dihapus.", actor=g.user)
    except ValueError as exc:
        flash(str(exc), "error")
        return redirect(url_for("system.units"))
    except pymysql.err.IntegrityError:
        flash("Unit kerja masih digunakan oleh data lain.", "error")
        return redirect(url_for("system.units"))
    flash(f"Unit kerja {unit['name']} berhasil dihapus.", "success")
    return redirect(url_for("system.units"))


# ---------------------------------------------------------------------------
# Pengaturan aplikasi
# ---------------------------------------------------------------------------
def _delete_uploaded_logo(relative_path: str | None) -> None:
    if not relative_path or not relative_path.startswith("uploads/"):
        return
    upload_dir = current_app.config["UPLOAD_FOLDER"]
    file_path = upload_dir / relative_path.split("/", 1)[1]
    try:
        file_path.unlink(missing_ok=True)
    except OSError:
        pass


@bp.route("/pengaturan", methods=["GET", "POST"])
@login_required
@permission_required("settings.manage")
def settings_page():
    if request.method == "POST":
        action = request.form.get("action", "general")
        current_settings = get_settings(force=True)

        if action == "logo_reset":
            old_logo = current_settings.get("logo_path")
            with transaction() as cur:
                _upsert_setting(cur, "logo_path", current_app.config["DEFAULT_LOGO"])
                log_activity(cur, "LOGO_DIATUR_ULANG", "Logo aplikasi dikembalikan ke logo resmi bawaan.", actor=g.user)
            _delete_uploaded_logo(old_logo)
            flash("Logo aplikasi berhasil dikembalikan ke logo resmi Mahkamah Syar'iyah Jantho.", "success")
            return redirect(url_for("system.settings_page"))

        if action == "logo":
            file = request.files.get("logo")
            if not file or not file.filename:
                flash("Pilih berkas logo yang akan diunggah.", "error")
                return redirect(url_for("system.settings_page"))
            raw = file.read()
            if not raw:
                flash("Berkas logo kosong.", "error")
                return redirect(url_for("system.settings_page"))
            if len(raw) > 2 * 1024 * 1024:
                flash("Ukuran berkas logo melebihi batas 2 MB.", "error")
                return redirect(url_for("system.settings_page"))
            try:
                image = Image.open(io.BytesIO(raw))
                image.load()
                if (image.format or "").upper() not in {"PNG", "JPEG", "WEBP"}:
                    raise ValueError("format")
                if image.width < 32 or image.height < 32 or image.width > 5000 or image.height > 5000:
                    raise ValueError("ukuran")
                if image.mode not in ("RGB", "RGBA"):
                    image = image.convert("RGBA")
                image.thumbnail((1000, 1000), Image.Resampling.LANCZOS)
                output = io.BytesIO()
                image.save(output, format="PNG")
            except (UnidentifiedImageError, OSError, ValueError):
                flash("Berkas logo harus berupa gambar PNG, JPG, atau WEBP yang valid (minimal 32 x 32 piksel).", "error")
                return redirect(url_for("system.settings_page"))

            upload_dir = current_app.config["UPLOAD_FOLDER"]
            filename = f"logo_{uuid4().hex[:12]}.png"
            try:
                upload_dir.mkdir(parents=True, exist_ok=True)
                (upload_dir / filename).write_bytes(output.getvalue())
            except OSError:
                flash(
                    "Logo tidak dapat disimpan karena penyimpanan server bersifat sementara atau hanya-baca. "
                    "Gunakan server dengan penyimpanan tetap untuk mengubah logo.",
                    "error",
                )
                return redirect(url_for("system.settings_page"))
            old_logo = current_settings.get("logo_path")
            with transaction() as cur:
                _upsert_setting(cur, "logo_path", f"uploads/{filename}")
                log_activity(cur, "LOGO_DIUBAH", f"Logo aplikasi diperbarui dengan berkas {file.filename}.", actor=g.user)
            _delete_uploaded_logo(old_logo)
            flash("Logo aplikasi berhasil diperbarui.", "success")
            return redirect(url_for("system.settings_page"))

        values = {
            "app_name": clean_text(request.form.get("app_name"), 80),
            "app_tagline": clean_text(request.form.get("app_tagline"), 150),
            "institution_name": clean_text(request.form.get("institution_name"), 150),
            "institution_address": clean_text(request.form.get("institution_address"), 255),
            "institution_phone": clean_text(request.form.get("institution_phone"), 50),
            "institution_email": clean_text(request.form.get("institution_email"), 150),
            "institution_website": clean_text(request.form.get("institution_website"), 150),
            "footer_text": clean_text(request.form.get("footer_text"), 255),
        }
        errors: list[str] = []
        if len(values["app_name"]) < 2:
            errors.append("Nama aplikasi minimal 2 karakter.")
        if len(values["institution_name"]) < 2:
            errors.append("Nama instansi minimal 2 karakter.")
        if values["institution_email"] and not EMAIL_RE.fullmatch(values["institution_email"]):
            errors.append("Format email instansi tidak valid.")
        if errors:
            for message in errors:
                flash(message, "error")
            return redirect(url_for("system.settings_page"))
        with transaction() as cur:
            for key, value in values.items():
                _upsert_setting(cur, key, value)
            log_activity(cur, "PENGATURAN_DIUBAH", "Informasi aplikasi dan instansi diperbarui.", actor=g.user)
        flash("Pengaturan aplikasi berhasil disimpan.", "success")
        return redirect(url_for("system.settings_page"))

    current_settings = get_settings(force=True)
    return render_template("system/settings.html", values=current_settings)


# ---------------------------------------------------------------------------
# Log aktivitas
# ---------------------------------------------------------------------------
@bp.get("/log-aktivitas")
@login_required
@permission_required("logs.view")
def logs():
    q = (request.args.get("q") or "").strip()[:100]
    action_filter = (request.args.get("aksi") or "").strip()[:80]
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
    per_page = 30

    where = ["1=1"]
    params: list = []
    if q:
        where.append("(username LIKE %s OR role_code LIKE %s OR action LIKE %s OR description LIKE %s OR ip_address LIKE %s)")
        like = f"%{q}%"
        params.extend([like] * 5)
    if action_filter:
        where.append("action = %s")
        params.append(action_filter)
    if dari:
        where.append("DATE(created_at) >= %s")
        params.append(dari)
    if sampai:
        where.append("DATE(created_at) <= %s")
        params.append(sampai)
    where_sql = " AND ".join(where)

    total = int(scalar(f"SELECT COUNT(*) FROM activity_logs WHERE {where_sql}", params))
    rows = query_all(
        f"""SELECT id, username, role_code, action, description, ip_address, created_at
            FROM activity_logs WHERE {where_sql}
            ORDER BY created_at DESC, id DESC LIMIT %s OFFSET %s""",
        params + [per_page, (page - 1) * per_page],
    )
    actions = [row["action"] for row in query_all("SELECT DISTINCT action FROM activity_logs ORDER BY action")]
    pager = build_pagination(total, page, per_page, "system.logs", {
        "q": q, "aksi": action_filter, "dari": dari_raw, "sampai": sampai_raw,
    })
    return render_template(
        "system/logs.html", logs=rows, actions=actions, pager=pager, q=q,
        action_filter=action_filter, dari=dari_raw, sampai=sampai_raw,
    )
