"""Password hashing and signed bearer tokens (stdlib only)."""
from __future__ import annotations

import base64
import hashlib
import hmac
import json
import os
import time

from .config import settings

ITERATIONS = 200_000

# What each role may do. The product owner account is an admin.
PERMISSIONS = {
    "admin": {"read", "import", "review", "case_work", "decide", "close", "rules_draft", "rules_approve",
              "assets", "federation", "models_promote", "evidence", "users"},
    "approver": {"read", "review", "case_work", "decide", "close", "models_promote", "evidence"},
    "engineer": {"read", "import", "review", "case_work", "rules_draft", "assets", "evidence"},
    "analyst": {"read", "import", "review", "case_work", "evidence"},
}
# Invited testers can try every workflow across all operators, but cannot manage accounts.
PERMISSIONS["tester"] = PERMISSIONS["admin"] - {"users"}


def hash_password(password: str) -> str:
    salt = os.urandom(16)
    dk = hashlib.pbkdf2_hmac("sha256", password.encode(), salt, ITERATIONS)
    return f"pbkdf2_sha256${ITERATIONS}${salt.hex()}${dk.hex()}"


def verify_password(password: str, stored: str) -> bool:
    try:
        _, iters, salt, digest = stored.split("$")
    except ValueError:
        return False
    dk = hashlib.pbkdf2_hmac("sha256", password.encode(), bytes.fromhex(salt), int(iters))
    return hmac.compare_digest(dk.hex(), digest)


def _b64(b: bytes) -> str:
    return base64.urlsafe_b64encode(b).rstrip(b"=").decode()


def _unb64(s: str) -> bytes:
    return base64.urlsafe_b64decode(s + "=" * (-len(s) % 4))


def issue_token(user_id: str) -> str:
    body = _b64(json.dumps({"sub": user_id, "exp": int(time.time()) + settings.token_ttl_s}).encode())
    sig = _b64(hmac.new(settings.secret_key.encode(), body.encode(), hashlib.sha256).digest())
    return f"{body}.{sig}"


def read_token(token: str) -> str | None:
    try:
        body, sig = token.split(".")
    except ValueError:
        return None
    expected = _b64(hmac.new(settings.secret_key.encode(), body.encode(), hashlib.sha256).digest())
    if not hmac.compare_digest(sig, expected):
        return None
    data = json.loads(_unb64(body))
    if data.get("exp", 0) < time.time():
        return None
    return data.get("sub")


MIN_PASSWORD_LENGTH = 12


def check_password_policy(password: str) -> str | None:
    """Return a reason the password is unacceptable, or None."""
    if len(password) < MIN_PASSWORD_LENGTH:
        return f"password must be at least {MIN_PASSWORD_LENGTH} characters"
    if password.lower() in {"paf-cps-demo", "password1234", "changeme1234"}:
        return "that password is too common"
    return None
