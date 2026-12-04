"""Container entrypoint helper: wait for PostgreSQL, seed the demo once, then exit."""
from __future__ import annotations

import time

import psycopg

from .config import settings
from .db import schema_exists
from .seed import seed

for attempt in range(60):
    try:
        psycopg.connect(settings.owner_dsn).close()
        break
    except psycopg.OperationalError:
        time.sleep(1)
else:
    raise SystemExit("database not reachable")

if schema_exists():
    print("schema present; skipping seed (run `python -m pafcps.seed` to reset)")
else:
    seed()
