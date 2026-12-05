from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path
from urllib.parse import quote, urlsplit, urlunsplit

REPO_ROOT = Path(__file__).resolve().parents[2]


def _derive_app_dsn(owner_dsn: str) -> str:
    """Same server and database as the owner connection, but as the restricted pafcps_app role."""
    parts = urlsplit(owner_dsn)
    password = quote(os.getenv("PAFCPS_APP_DB_PASSWORD") or "pafcps_app", safe="")
    host = parts.netloc.rsplit("@", 1)[-1]
    return urlunsplit((parts.scheme, f"pafcps_app:{password}@{host}", parts.path, parts.query, parts.fragment))


_OWNER_DSN = os.getenv("PAFCPS_OWNER_DSN", "postgresql://postgres@localhost:5432/pafcps")


@dataclass(frozen=True)
class Settings:
    owner_dsn: str = _OWNER_DSN
    app_dsn: str = os.getenv("PAFCPS_APP_DSN") or _derive_app_dsn(_OWNER_DSN)
    env: str = os.getenv("PAFCPS_ENV", "demo")            # demo | production
    secret_key: str = os.getenv("PAFCPS_SECRET_KEY", "dev-only-change-me")
    token_ttl_s: int = int(os.getenv("PAFCPS_TOKEN_TTL_S", "43200"))
    object_store: Path = Path(os.getenv("PAFCPS_OBJECT_STORE", str(REPO_ROOT / "var" / "objects")))
    data_dir: Path = Path(os.getenv("PAFCPS_DATA_DIR", str(REPO_ROOT / "data")))
    rules_dir: Path = Path(os.getenv("PAFCPS_RULES_DIR", str(REPO_ROOT / "rules")))
    frontend_dist: Path = Path(os.getenv("PAFCPS_FRONTEND_DIST", str(REPO_ROOT / "frontend" / "dist")))
    # Recommendation-only: no module may hold an equipment write path. Kept as an
    # explicit constant so tests can assert on it and a reviewer can find it.
    control_actions_enabled: bool = field(default=False, init=False)

    def check_production(self) -> None:
        """Refuse to run in production with development secrets."""
        if self.env != "production":
            return
        weak = {"dev-only-change-me", "change-me-before-sharing"}
        if self.secret_key in weak or len(self.secret_key) < 32:
            raise RuntimeError("PAFCPS_SECRET_KEY must be a random value of at least 32 characters in production")
        if "pafcps-dev-only" in self.owner_dsn or "pafcps_app:pafcps_app@" in self.app_dsn:
            raise RuntimeError("development database passwords are not allowed in production")


settings = Settings()
