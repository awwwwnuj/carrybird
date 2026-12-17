"""Database access for SQLite (local dev/tests) or Postgres (production, e.g. Supabase).

Set DATABASE_URL=postgresql://... to use Postgres; otherwise a local SQLite file is used.
Queries are written once in SQLite style ('?' params, datetime('now')) and translated
for Postgres here, so the rest of the app doesn't care which one is running.
"""
import os
import re
import sqlite3

import click
from flask import current_app, g

# Timestamps are stored as UTC text 'YYYY-MM-DD HH:MM:SS' (dates as 'YYYY-MM-DD') in both databases.
_PG_NOW = "to_char(now() at time zone 'utc', 'YYYY-MM-DD HH24:MI:SS')"
_PG_TODAY = "to_char((now() at time zone 'utc')::date, 'YYYY-MM-DD')"
_NO_ID_TABLES = {"uploads"}  # keyed by something other than an 'id' column


def is_postgres():
    return bool(current_app.config.get("DATABASE_URL"))


def _pg_sql(sql):
    sql = sql.replace("datetime('now')", _PG_NOW).replace("date('now')", _PG_TODAY)
    sql = re.sub(r"\bLIKE\b", "ILIKE", sql)  # SQLite LIKE is case-insensitive for ASCII; match that
    return sql.replace("?", "%s")


def get_db():
    if "db" not in g:
        if is_postgres():
            import psycopg
            from psycopg.rows import dict_row
            url = current_app.config["DATABASE_URL"]
            # prepare_threshold=None keeps it compatible with Supabase's connection pooler.
            g.db = psycopg.connect(url, row_factory=dict_row, autocommit=True, prepare_threshold=None,
                                   connect_timeout=10)
            if current_app.config.get("DATABASE_SCHEMA"):
                g.db.execute("SET search_path TO %s" % current_app.config["DATABASE_SCHEMA"])
        else:
            g.db = sqlite3.connect(current_app.config["DATABASE"])
            g.db.row_factory = sqlite3.Row
            g.db.execute("PRAGMA foreign_keys = ON")
    return g.db


def close_db(_exc=None):
    db = g.pop("db", None)
    if db is not None:
        db.close()


def query(sql, args=(), one=False):
    db = get_db()
    if is_postgres():
        rows = db.execute(_pg_sql(sql), args).fetchall()
    else:
        cur = db.execute(sql, args)
        rows = cur.fetchall()
        cur.close()
    return (rows[0] if rows else None) if one else rows


def execute(sql, args=()):
    """Run a write. For INSERTs, returns the new row's id."""
    db = get_db()
    if is_postgres():
        pg = _pg_sql(sql)
        m = re.match(r"\s*INSERT\s+INTO\s+(\w+)", sql, re.I)
        if m and m.group(1).lower() not in _NO_ID_TABLES:
            row = db.execute(pg + " RETURNING id", args).fetchone()
            return row["id"] if row else None
        db.execute(pg, args)
        return None
    cur = db.execute(sql, args)
    db.commit()
    return cur.lastrowid


def init_db():
    db = get_db()
    if is_postgres():
        with current_app.open_resource("schema_pg.sql") as f:
            db.execute(f.read().decode("utf8"))
    else:
        with current_app.open_resource("schema.sql") as f:
            db.executescript(f.read().decode("utf8"))
        db.commit()


@click.command("init-db")
def init_db_command():
    """Create tables if they do not exist."""
    init_db()
    click.echo("Database ready (%s)." % ("Postgres" if is_postgres() else current_app.config["DATABASE"]))


def init_app(app):
    app.teardown_appcontext(close_db)
    app.cli.add_command(init_db_command)
    if not app.config.get("DATABASE_URL"):
        os.makedirs(os.path.dirname(app.config["DATABASE"]), exist_ok=True)
    with app.app_context():
        init_db()
