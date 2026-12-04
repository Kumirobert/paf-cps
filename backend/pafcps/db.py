"""Database access. Every request runs in one transaction whose tenant scope is set
with `app.operator_ids`, so PostgreSQL row-level security filters every tenant table."""
from __future__ import annotations

import json
from contextlib import contextmanager
from pathlib import Path
from typing import Iterable, Iterator
from uuid import UUID

import psycopg
from psycopg.rows import dict_row
from psycopg.types.json import Jsonb

from .config import settings

SCHEMA_PATH = Path(__file__).with_name("schema.sql")


class PgArray(list):
    """A list to send as a PostgreSQL array rather than JSON."""


def _jsonable(value):
    if isinstance(value, PgArray):
        return list(value)
    if isinstance(value, dict):
        return Jsonb(value)
    if isinstance(value, list):
        # Lists of records go to JSON columns; lists of scalars are PostgreSQL arrays
        # (e.g. for = ANY(...)). Wrap in Jsonb explicitly for a JSON list of scalars.
        return Jsonb(value) if any(isinstance(v, (dict, list)) for v in value) else value
    return value


class Tx:
    """Thin wrapper over a psycopg connection with dict rows and JSON adaptation."""

    def __init__(self, conn: psycopg.Connection):
        self.conn = conn

    def all(self, sql: str, params: dict | None = None) -> list[dict]:
        with self.conn.cursor(row_factory=dict_row) as cur:
            cur.execute(sql, {k: _jsonable(v) for k, v in (params or {}).items()})
            return cur.fetchall() if cur.description else []

    def one(self, sql: str, params: dict | None = None) -> dict | None:
        rows = self.all(sql, params)
        return rows[0] if rows else None

    def val(self, sql: str, params: dict | None = None):
        row = self.one(sql, params)
        return next(iter(row.values())) if row else None

    def run(self, sql: str, params: dict | None = None) -> None:
        with self.conn.cursor() as cur:
            cur.execute(sql, {k: _jsonable(v) for k, v in (params or {}).items()})

    def many(self, sql: str, rows: Iterable[dict]) -> None:
        with self.conn.cursor() as cur:
            cur.executemany(sql, [{k: _jsonable(v) for k, v in r.items()} for r in rows])

    def set_scope(self, operator_ids: Iterable[UUID | str]) -> None:
        self.run("SELECT set_config('app.operator_ids', %(v)s, true)",
                 {"v": ",".join(str(o) for o in operator_ids)})

    def audit(self, actor: str, action: str, entity_type: str, entity_id, payload: dict | None = None,
              operator_id=None) -> None:
        self.run(
            """INSERT INTO evidence_audit_trail(operator_id, actor, action, entity_type, entity_id, payload, prev_hash, entry_hash)
               VALUES (%(op)s, %(actor)s, %(action)s, %(et)s, %(eid)s, %(payload)s, '', '')""",
            {"op": operator_id, "actor": actor, "action": action, "et": entity_type, "eid": str(entity_id),
             "payload": json.loads(json.dumps(payload or {}, default=str))},
        )


@contextmanager
def app_tx(scope: Iterable[UUID | str] = ()) -> Iterator[Tx]:
    """Transaction as the restricted application role, limited to `scope` operators."""
    with psycopg.connect(settings.app_dsn) as conn:
        tx = Tx(conn)
        tx.set_scope(scope)
        yield tx
        conn.commit()


@contextmanager
def owner_tx() -> Iterator[Tx]:
    """Owner transaction: migrations, seeding and authentication lookups only."""
    with psycopg.connect(settings.owner_dsn) as conn:
        yield Tx(conn)
        conn.commit()


def reset_schema() -> None:
    with psycopg.connect(settings.owner_dsn, autocommit=True) as conn:
        conn.execute("DROP SCHEMA IF EXISTS public CASCADE")
        conn.execute("CREATE SCHEMA public")
        conn.execute(SCHEMA_PATH.read_text())


def schema_exists() -> bool:
    with psycopg.connect(settings.owner_dsn) as conn:
        return conn.execute("SELECT to_regclass('public.operators') IS NOT NULL").fetchone()[0]
