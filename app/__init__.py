"""Pabrik aplikasi MahkamahJanthoATK."""
from __future__ import annotations

import hmac
import json
import secrets
import traceback

import pymysql
from flask import Flask, abort, g, redirect, render_template, request, session, url_for
from jinja2 import StrictUndefined

from .config import Config
from .db import close_db, query_one, scalar
from .utils import (
    ADMIN_DASHBOARD_PERMISSIONS,
    DEFAULT_SETTINGS,
    STATUS_CLASS,
    SYSTEM_DASHBOARD_PERMISSIONS,
    build_nav,
    can,
    format_date,
    format_date_long,
    format_number,
    get_settings,
    home_endpoint,
    parse_permissions,
    today_wib,
)


def create_app(test_config: dict | None = None) -> Flask:
    # Folder template dan aset statis dipisahkan dari kode backend (paket app).
    from pathlib import Path

    base_dir = Path(__file__).resolve().parent.parent
    app = Flask(
        __name__,
        static_folder=str(base_dir / "static"),
        template_folder=str(base_dir / "app" / "templates"),
    )
    app.config.from_object(Config)
    if test_config:
        app.config.update(test_config)
    app.jinja_env.undefined = StrictUndefined
    app.jinja_env.trim_blocks = True
    app.jinja_env.lstrip_blocks = True

    # ------------------------------------------------------------------
    # Blueprint
    # ------------------------------------------------------------------
    from .routes.admin import bp as admin_bp
    from .routes.approvals import bp as approvals_bp
    from .routes.auth import bp as auth_bp
    from .routes.employee import bp as employee_bp
    from .routes.reports import bp as reports_bp
    from .routes.stock import bp as stock_bp
    from .routes.system import bp as system_bp

    for blueprint in (auth_bp, employee_bp, admin_bp, approvals_bp, stock_bp, reports_bp, system_bp):
        app.register_blueprint(blueprint)

    # ------------------------------------------------------------------
    # Sesi, pengguna, dan CSRF
    # ------------------------------------------------------------------
    def csrf_token() -> str:
        token = session.get("_csrf_token")
        if not token:
            token = secrets.token_urlsafe(32)
            session["_csrf_token"] = token
        return token

    def load_user() -> None:
        g.user = None
        user_id = session.get("user_id")
        if not user_id:
            return
        row = query_one(
            """SELECT u.id, u.username, u.full_name, u.nip, u.unit_id, u.is_active, u.last_login_at,
                      r.id AS role_id, r.code AS role_code, r.name AS role_name, r.permissions,
                      un.name AS unit_name
               FROM users u
               JOIN roles r ON r.id = u.role_id
               LEFT JOIN units un ON un.id = u.unit_id
               WHERE u.id = %s""",
            (user_id,),
        )
        if not row or not row["is_active"]:
            session.clear()
            return
        g.user = {
            "id": row["id"],
            "username": row["username"],
            "full_name": row["full_name"],
            "nip": row["nip"],
            "unit_id": row["unit_id"],
            "unit_name": row["unit_name"],
            "role_id": row["role_id"],
            "role_code": row["role_code"],
            "role_name": row["role_name"],
            "permissions": set(parse_permissions(row["permissions"])),
            "last_login_at": row["last_login_at"],
        }

    @app.before_request
    def before_request():
        load_user()
        if request.endpoint == "static":
            return None
        if request.method == "POST":
            sent = request.form.get("csrf_token") or request.headers.get("X-CSRF-Token") or ""
            expected = session.get("_csrf_token", "")
            if not expected or not sent or not hmac.compare_digest(str(expected), str(sent)):
                abort(400, description="Token keamanan formulir tidak valid atau sesi telah berakhir. Muat ulang halaman lalu coba lagi.")
        return None

    # ------------------------------------------------------------------
    # Konteks template
    # ------------------------------------------------------------------
    def logo_url(settings: dict) -> str:
        path = (settings.get("logo_path") or app.config["DEFAULT_LOGO"]).lstrip("/")
        if not path.startswith("img/") and not path.startswith("uploads/"):
            path = app.config["DEFAULT_LOGO"]
        return url_for("static", filename=path)

    @app.context_processor
    def inject_globals():
        settings = get_settings()
        user = g.get("user")
        counts = {"pending": 0, "low_stock": 0}
        try:
            if user:
                perms = user["permissions"]
                if perms & {"approvals.view", "approvals.decide"}:
                    counts["pending"] = int(scalar("SELECT COUNT(*) FROM requests WHERE status = 'Pending'"))
                if perms & {"stock.manage", "items.manage", "stock.in", "stock.out"}:
                    counts["low_stock"] = int(
                        scalar("SELECT COUNT(*) FROM items WHERE is_active = 1 AND stock <= min_stock")
                    )
        except pymysql.MySQLError:
            pass
        return {
            "settings": settings,
            "logo_url": logo_url(settings),
            "nav_groups": build_nav(user),
            "nav_counts": counts,
            "csrf_token": csrf_token,
            "current_user": user,
            "can": can,
            "current_year": today_wib().year,
            "today": today_wib(),
            "status_class": STATUS_CLASS,
            "format_date_long": format_date_long,
        }

    app.jinja_env.filters["tanggal"] = format_date
    app.jinja_env.filters["waktu"] = lambda v: format_date(v, with_time=True)
    app.jinja_env.filters["tanggal_long"] = format_date_long
    app.jinja_env.filters["angka"] = format_number
    # Tersedia juga untuk macro yang diimpor tanpa konteks (misalnya macro csrf()).
    app.jinja_env.globals["csrf_token"] = csrf_token

    # ------------------------------------------------------------------
    # Halaman awal dan penanganan error
    # ------------------------------------------------------------------
    @app.route("/")
    def index():
        if not g.get("user"):
            return redirect(url_for("auth.login"))
        return redirect(url_for(home_endpoint(g.user)))

    def render_error(code: int, title: str, message: str):
        return render_template("errors/error.html", code=code, title=title, message=message), code

    @app.errorhandler(400)
    def handle_400(error):
        return render_error(400, "Permintaan Tidak Valid", getattr(error, "description", None) or "Permintaan tidak dapat diproses.")

    @app.errorhandler(403)
    def handle_403(error):
        return render_error(403, "Akses Ditolak", "Anda tidak memiliki hak akses untuk membuka halaman atau menjalankan aksi ini.")

    @app.errorhandler(404)
    def handle_404(error):
        return render_error(404, "Halaman Tidak Ditemukan", "Halaman atau data yang Anda cari tidak ditemukan.")

    @app.errorhandler(405)
    def handle_405(error):
        return render_error(405, "Metode Tidak Diizinkan", "Aksi ini tidak dapat dijalankan dengan cara tersebut.")

    @app.errorhandler(413)
    def handle_413(error):
        return render_error(413, "Berkas Terlalu Besar", "Ukuran berkas melebihi batas 2 MB.")

    @app.errorhandler(pymysql.MySQLError)
    def handle_db_error(error):
        app.logger.error("Kesalahan database: %s\n%s", error, traceback.format_exc())
        return render_error(500, "Gangguan Database", "Sistem tidak dapat mengakses database. Periksa koneksi server MySQL lalu coba lagi.")

    @app.errorhandler(500)
    def handle_500(error):
        app.logger.error("Kesalahan server: %s\n%s", error, traceback.format_exc())
        return render_error(500, "Terjadi Kesalahan", "Terjadi kesalahan pada server. Silakan coba lagi atau hubungi administrator sistem.")

    # ------------------------------------------------------------------
    # Header keamanan dan pembersihan koneksi
    # ------------------------------------------------------------------
    @app.after_request
    def set_security_headers(response):
        response.headers.setdefault("X-Content-Type-Options", "nosniff")
        response.headers.setdefault("X-Frame-Options", "SAMEORIGIN")
        response.headers.setdefault("Referrer-Policy", "same-origin")
        response.headers.setdefault(
            "Content-Security-Policy",
            "default-src 'self'; img-src 'self' data:; style-src 'self' 'unsafe-inline'; "
            "script-src 'self'; font-src 'self'; form-action 'self'; frame-ancestors 'self'; base-uri 'self'",
        )
        if request.endpoint != "static":
            response.headers.setdefault("Cache-Control", "no-store")
        return response

    app.teardown_appcontext(close_db)
    return app
