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
    print("schema present; skipping setup")
elif settings.env == "production":
    import os
    from .seed import bootstrap_production
    bootstrap_production(os.environ["PAFCPS_ADMIN_EMAIL"], os.getenv("PAFCPS_ADMIN_NAME", "Administrator"),
                         os.environ["PAFCPS_ADMIN_PASSWORD"], os.environ["PAFCPS_APP_DB_PASSWORD"])
    print("production install complete: one admin, rules loaded as drafts, no demo data")
else:
    seed()
