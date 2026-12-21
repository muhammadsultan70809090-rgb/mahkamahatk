"""Decorator autentikasi dan otorisasi berbasis izin."""
from __future__ import annotations

from functools import wraps

from flask import abort, flash, g, redirect, request, url_for


def login_required(view):
    @wraps(view)
    def wrapped(*args, **kwargs):
        if not g.get("user"):
            if request.method == "GET":
                flash("Silakan login terlebih dahulu untuk membuka halaman tersebut.", "warning")
            return redirect(url_for("auth.login", next=request.full_path.rstrip("?")))
        return view(*args, **kwargs)

    return wrapped


def permission_required(*permissions: str):
    """Izinkan pengguna yang memiliki minimal satu izin yang disebutkan."""
    needed = set(permissions)

    def decorator(view):
        @wraps(view)
        def wrapped(*args, **kwargs):
            if not g.get("user"):
                if request.method == "GET":
                    flash("Silakan login terlebih dahulu untuk membuka halaman tersebut.", "warning")
                return redirect(url_for("auth.login", next=request.full_path.rstrip("?")))
            if not (g.user.get("permissions", set()) & needed):
                abort(403)
            return view(*args, **kwargs)

        return wrapped

    return decorator
