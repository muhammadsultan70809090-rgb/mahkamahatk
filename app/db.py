"""Lapisan koneksi dan transaksi database MySQL/MariaDB."""
from __future__ import annotations

from contextlib import contextmanager
from typing import Any, Iterable, Iterator

import pymysql
from flask import current_app, g
from pymysql.cursors import DictCursor


def make_connection(database: str | None = None):
    """Buat koneksi PyMySQL baru dengan pengaturan aplikasi saat ini."""
    cfg = current_app.config
    kwargs: dict[str, Any] = {
        "host": cfg["DB_HOST"],
        "port": int(cfg["DB_PORT"]),
        "user": cfg["DB_USER"],
        "password": cfg["DB_PASSWORD"],
        "charset": "utf8mb4",
        "cursorclass": DictCursor,
        "autocommit": False,
        "connect_timeout": 8,
        "read_timeout": 30,
        "write_timeout": 30,
    }
    if database:
        kwargs["database"] = database
    if cfg.get("DB_SSL"):
        # Penyedia MySQL remote (mis. Aiven, PlanetScale) mewajibkan koneksi TLS.
        ssl_args: dict[str, Any] = {}
        ca_path = (cfg.get("DB_SSL_CA") or "").strip()
        if ca_path:
            ssl_args["ca"] = ca_path
        kwargs["ssl"] = ssl_args
    conn = pymysql.connect(**kwargs)
    with conn.cursor() as cur:
        cur.execute("SET time_zone = '+07:00'")
    conn.commit()
    return conn


def get_db():
    """Koneksi database yang dipakai selama satu request."""
    if "db" not in g:
        g.db = make_connection(current_app.config["DB_NAME"])
    return g.db


def close_db(exc: BaseException | None = None) -> None:
    conn = g.pop("db", None)
    if conn is not None:
        try:
            if exc is not None:
                conn.rollback()
        finally:
            conn.close()


@contextmanager
def transaction() -> Iterator[Any]:
    """Konteks transaksi: commit bila sukses, rollback bila terjadi error."""
    conn = get_db()
    cur = conn.cursor()
    try:
        yield cur
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        cur.close()


def query_all(sql: str, params: Iterable[Any] | dict | None = None) -> list[dict]:
    cur = get_db().cursor()
    try:
        cur.execute(sql, params)
        return list(cur.fetchall())
    finally:
        cur.close()


def query_one(sql: str, params: Iterable[Any] | dict | None = None) -> dict | None:
    cur = get_db().cursor()
    try:
        cur.execute(sql, params)
        return cur.fetchone()
    finally:
        cur.close()


def scalar(sql: str, params: Iterable[Any] | dict | None = None, default: Any = 0) -> Any:
    cur = get_db().cursor()
    try:
        cur.execute(sql, params)
        row = cur.fetchone()
        if not row:
            return default
        value = next(iter(row.values()))
        return default if value is None else value
    finally:
        cur.close()
