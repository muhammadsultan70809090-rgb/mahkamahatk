"""Autentikasi: login, pendaftaran pegawai, logout, dan profil."""
from __future__ import annotations

import re
from datetime import timedelta

import pymysql
from flask import Blueprint, flash, g, redirect, render_template, request, session, url_for
from werkzeug.security import check_password_hash, generate_password_hash

from ..db import query_all, query_one, transaction
from ..decorators import login_required
from ..utils import (
    clean_text,
    home_endpoint,
    is_safe_next,
    log_activity,
    now_wib,
    to_int,
)

bp = Blueprint("auth", __name__)

USERNAME_RE = re.compile(r"^[a-zA-Z0-9._-]{4,30}$")
_DUMMY_HASH = generate_password_hash("bukan-password-sungguhan-untuk-timing")


def _login_template_context(**extra):
    ctx = {
        "units": [],
        "login_error": None,
        "register_error": None,
        "show_register": False,
        "form": {"username": ""},
        "reg": {},
        "next_url": "",
        "is_registered": False,
    }
    ctx.update(extra)
    return ctx


@bp.route("/login", methods=["GET", "POST"])
def login():
    if g.get("user"):
        return redirect(url_for(home_endpoint(g.user)))

    next_url = request.values.get("next", "")
    if not is_safe_next(next_url):
        next_url = ""
    is_registered = request.args.get("registered") == "1"

    if request.method == "GET":
        username = clean_text(request.args.get("username"), 30)
        if is_registered:
            flash("Pendaftaran berhasil. Silakan masuk menggunakan akun baru Anda.", "success")
        return render_template("auth/login.html", **_login_template_context(
            form={"username": username}, next_url=next_url, is_registered=is_registered,
        ))

    username = clean_text(request.form.get("username"), 50).lower()
    password = request.form.get("password") or ""
    next_url = request.form.get("next", "")
    if not is_safe_next(next_url):
        next_url = ""

    def fail(message: str, log_reason: str):
        try:
            with transaction() as cur:
                log_activity(cur, "LOGIN_GAGAL", f"Login gagal untuk username '{username or '-'}' ({log_reason}).",
                             username=username or "-", role_code="-")
        except pymysql.MySQLError:
            pass
        return render_template("auth/login.html", **_login_template_context(
            login_error=message, form={"username": username}, next_url=next_url,
        ))

    if not username or not password:
        return fail("Username dan password wajib diisi.", "isian kosong")

    # Pembatasan percobaan: maksimal 8 kegagalan per username/IP dalam 15 menit.
    since = now_wib() - timedelta(minutes=15)
    attempts = query_one(
        """SELECT COUNT(*) AS jumlah FROM activity_logs
           WHERE action = 'LOGIN_GAGAL' AND created_at >= %s AND (username = %s OR ip_address = %s)""",
        (since, username, request.remote_addr),
    )
    if attempts and int(attempts["jumlah"]) >= 8:
        return fail("Terlalu banyak percobaan login yang gagal. Coba lagi dalam 15 menit.", "dibatasi sementara")

    user = query_one(
        """SELECT u.id, u.username, u.password_hash, u.is_active, r.code AS role_code
           FROM users u JOIN roles r ON r.id = u.role_id WHERE u.username = %s""",
        (username,),
    )
    if not user:
        check_password_hash(_DUMMY_HASH, password)  # samakan waktu respons
        return fail("Username atau password tidak sesuai.", "username tidak ditemukan")
    if not check_password_hash(user["password_hash"], password):
        return fail("Username atau password tidak sesuai.", "password salah")
    if not user["is_active"]:
        return fail("Username atau password tidak sesuai.", "akun nonaktif")

    session.clear()
    session["user_id"] = user["id"]
    session.permanent = True
    now = now_wib()
    with transaction() as cur:
        cur.execute("UPDATE users SET last_login_at = %s WHERE id = %s", (now, user["id"]))
        log_activity(
            cur, "LOGIN", f"{user['username']} berhasil masuk ke aplikasi.",
            actor={"id": user["id"], "username": user["username"], "role_code": user["role_code"]},
        )
    flash(f"Selamat datang, {user['username']}.", "success")

    fresh = query_one(
        """SELECT u.id, u.username, r.code AS role_code, r.permissions, u.full_name
           FROM users u JOIN roles r ON r.id = u.role_id WHERE u.id = %s""",
        (user["id"],),
    )
    from ..utils import parse_permissions

    actor = {
        "id": fresh["id"], "username": fresh["username"], "role_code": fresh["role_code"],
        "full_name": fresh["full_name"], "permissions": set(parse_permissions(fresh["permissions"])),
    }
    return redirect(next_url or url_for(home_endpoint(actor)))


@bp.route("/register", methods=["GET", "POST"])
def register():
    if g.get("user"):
        return redirect(url_for(home_endpoint(g.user)))
    units = query_all("SELECT id, name FROM units ORDER BY name")

    if request.method == "GET":
        return render_template("auth/login.html", **_login_template_context(units=units, show_register=True))

    full_name = clean_text(request.form.get("full_name"), 100)
    username = clean_text(request.form.get("username"), 30).lower()
    nip = clean_text(request.form.get("nip"), 30)
    unit_id = to_int(request.form.get("unit_id"))
    password = request.form.get("password") or ""
    confirm = request.form.get("confirm_password") or ""
    reg = {"full_name": full_name, "username": username, "nip": nip, "unit_id": unit_id}

    def fail(message: str):
        return render_template("auth/login.html", **_login_template_context(
            units=units, show_register=True, register_error=message, reg=reg,
        ))

    if len(full_name) < 3:
        return fail("Nama lengkap minimal 3 karakter.")
    if not USERNAME_RE.fullmatch(username):
        return fail("Username 4-30 karakter dan hanya boleh berisi huruf, angka, titik, garis bawah, atau strip.")
    if len(password) < 8:
        return fail("Password minimal 8 karakter.")
    if password != confirm:
        return fail("Konfirmasi password tidak sama.")
    if unit_id is not None and not query_one("SELECT id FROM units WHERE id = %s", (unit_id,)):
        return fail("Unit kerja yang dipilih tidak ditemukan.")

    role = query_one("SELECT id FROM roles WHERE code = 'pegawai'")
    if not role:
        return fail("Peran Pegawai belum tersedia. Hubungi administrator sistem.")
    if query_one("SELECT id FROM users WHERE username = %s", (username,)):
        return fail("Username sudah digunakan. Silakan pilih username lain.")

    try:
        with transaction() as cur:
            now = now_wib()
            cur.execute(
                """INSERT INTO users (username, password_hash, full_name, nip, unit_id, role_id, is_active, created_at, updated_at)
                   VALUES (%s, %s, %s, %s, %s, %s, 1, %s, %s)""",
                (username, generate_password_hash(password), full_name, nip or None, unit_id, role["id"], now, now),
            )
            new_id = cur.lastrowid
            log_activity(
                cur, "PENDAFTARAN", f"Akun pegawai {username} mendaftar melalui halaman publik.",
                actor={"id": new_id, "username": username, "role_code": "pegawai"},
            )
    except pymysql.err.IntegrityError:
        return fail("Username sudah digunakan. Silakan pilih username lain.")

    return redirect(url_for("auth.login", registered=1, username=username))


@bp.post("/logout")
@login_required
def logout():
    actor = g.user
    try:
        with transaction() as cur:
            log_activity(cur, "LOGOUT", f"{actor['username']} keluar dari aplikasi.", actor=actor)
    except pymysql.MySQLError:
        pass
    session.clear()
    flash("Anda telah keluar dari aplikasi.", "success")
    return redirect(url_for("auth.login"))


@bp.route("/profil", methods=["GET", "POST"])
@login_required
def profile():
    units = query_all("SELECT id, name FROM units ORDER BY name")
    user = g.user

    if request.method == "POST":
        action = request.form.get("form_action", "profile")
        if action == "password":
            current = request.form.get("current_password") or ""
            new = request.form.get("new_password") or ""
            confirm = request.form.get("confirm_password") or ""
            row = query_one("SELECT password_hash FROM users WHERE id = %s", (user["id"],))
            if not row or not check_password_hash(row["password_hash"], current):
                flash("Password saat ini tidak sesuai.", "error")
            elif len(new) < 8:
                flash("Password baru minimal 8 karakter.", "error")
            elif new != confirm:
                flash("Konfirmasi password baru tidak sama.", "error")
            elif new == current:
                flash("Password baru harus berbeda dari password saat ini.", "error")
            else:
                with transaction() as cur:
                    cur.execute(
                        "UPDATE users SET password_hash = %s, updated_at = %s WHERE id = %s",
                        (generate_password_hash(new), now_wib(), user["id"]),
                    )
                    log_activity(cur, "UBAH_PASSWORD", "Pengguna mengganti password sendiri.", actor=user)
                flash("Password berhasil diperbarui.", "success")
            return redirect(url_for("auth.profile"))

        full_name = clean_text(request.form.get("full_name"), 100)
        nip = clean_text(request.form.get("nip"), 30)
        unit_id = to_int(request.form.get("unit_id"))
        if len(full_name) < 3:
            flash("Nama lengkap minimal 3 karakter.", "error")
        elif unit_id is not None and not query_one("SELECT id FROM units WHERE id = %s", (unit_id,)):
            flash("Unit kerja yang dipilih tidak ditemukan.", "error")
        else:
            with transaction() as cur:
                cur.execute(
                    "UPDATE users SET full_name = %s, nip = %s, unit_id = %s, updated_at = %s WHERE id = %s",
                    (full_name, nip or None, unit_id, now_wib(), user["id"]),
                )
                log_activity(cur, "UBAH_PROFIL", "Pengguna memperbarui data profil.", actor=user)
            flash("Profil berhasil diperbarui.", "success")
        return redirect(url_for("auth.profile"))

    counts = query_one(
        """SELECT COUNT(*) AS total,
                  SUM(status = 'Pending') AS pending,
                  SUM(status IN ('Disetujui', 'Diproses', 'Selesai')) AS disetujui,
                  SUM(status = 'Selesai') AS selesai
           FROM requests WHERE applicant_id = %s""",
        (user["id"],),
    )
    return render_template("auth/profile.html", units=units, stats=counts)
