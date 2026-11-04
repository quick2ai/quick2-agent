"""Database connection and migrations.

Q2D_DATABASE_URL, e.g. postgresql://quick2demand:***@quick2ai.tailnet:5432/quick2demand
Records never leave the tailnet; this module is the only writer.
"""
from __future__ import annotations

import os
from pathlib import Path

import psycopg

MIGRATIONS_DIR = Path(__file__).resolve().parent.parent / "db" / "migrations"


def database_url() -> str:
    url = os.environ.get("Q2D_DATABASE_URL")
    if not url:
        raise SystemExit("Q2D_DATABASE_URL is not set")
    return url


def connect(url: str | None = None) -> psycopg.Connection:
    conn = psycopg.connect(url or database_url())
    conn.execute("SET search_path = q2d, public")
    return conn


def migrate(conn: psycopg.Connection) -> list[str]:
    """Apply every db/migrations/*.sql in name order, once each. Returns the names applied."""
    conn.execute(
        """CREATE TABLE IF NOT EXISTS public.q2d_migration
           (name text PRIMARY KEY, applied_at timestamptz NOT NULL DEFAULT now())"""
    )
    done = {r[0] for r in conn.execute("SELECT name FROM public.q2d_migration")}
    applied: list[str] = []
    for path in sorted(MIGRATIONS_DIR.glob("*.sql")):
        if path.name in done:
            continue
        conn.execute(path.read_text())
        conn.execute("INSERT INTO public.q2d_migration (name) VALUES (%s)", (path.name,))
        applied.append(path.name)
    conn.commit()
    return applied
