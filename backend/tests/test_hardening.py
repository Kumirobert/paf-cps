"""Accounts, administration and hardening."""
import pytest

from pafcps.config import Settings
from pafcps.db import owner_tx


def test_security_headers(client):
    r = client.get("/api/system")
    assert r.headers["X-Frame-Options"] == "DENY"
    assert "default-src 'self'" in r.headers["Content-Security-Policy"]
    assert r.headers["Cache-Control"] == "no-store"


def test_failed_logins_are_recorded_and_lock_the_account(client):
    email = "engineer@paf-cps.demo"
    for _ in range(5):
        assert client.post("/api/auth/login", json={"email": email, "password": "wrong-password"}).status_code == 401
    r = client.post("/api/auth/login", json={"email": email, "password": "paf-cps-demo"})
    assert r.status_code == 429, "even the right password is refused while locked"
    with owner_tx() as tx:
        assert tx.val("SELECT count(*) FROM security_events WHERE event_type = 'login_failed' AND detail->>'email' = %(e)s",
                      {"e": email}) == 5
        tx.run("DELETE FROM security_events WHERE detail->>'email' = %(e)s", {"e": email})


def test_admin_creates_user_and_scopes_operators(client, robert, ids):
    weak = client.post("/api/users", headers=robert, json={"email": "new.analyst@example.com", "full_name": "New Analyst",
                                                           "role": "analyst", "operator_ids": [], "temporary_password": "short"})
    assert weak.status_code == 422
    r = client.post("/api/users", headers=robert, json={
        "email": "new.analyst@example.com", "full_name": "New Analyst", "role": "analyst",
        "operator_ids": [str(ids["operators"]["prairie"])], "temporary_password": "a-long-temporary-passphrase"})
    assert r.status_code == 201, r.text
    uid = r.json()["user_id"]
    tok = client.post("/api/auth/login", json={"email": "new.analyst@example.com", "password": "a-long-temporary-passphrase"}).json()["token"]
    h = {"Authorization": f"Bearer {tok}"}
    assert {o["company_name"] for o in client.get("/api/me", headers=h).json()["operators"]} == {"Prairie Grid Storage (synthetic)"}

    # change own password
    assert client.post("/api/me/password", headers=h, json={"current_password": "nope", "new_password": "another-long-passphrase"}).status_code == 403
    assert client.post("/api/me/password", headers=h, json={"current_password": "a-long-temporary-passphrase",
                                                            "new_password": "another-long-passphrase"}).status_code == 200

    # deactivate: existing token stops working at once
    assert client.patch(f"/api/users/{uid}", headers=robert, json={"is_active": False}).status_code == 200
    assert client.get("/api/me", headers=h).status_code == 401


def test_admin_cannot_lock_themselves_out(client, robert, ids):
    me = client.get("/api/me", headers=robert).json()
    assert client.patch(f"/api/users/{me['user_id']}", headers=robert, json={"is_active": False}).status_code == 409


def test_non_admin_cannot_manage_users(client, login):
    a = login("analyst.gulf@paf-cps.demo")
    assert client.post("/api/users", headers=a, json={"email": "x@example.com", "full_name": "Xavier Test", "role": "admin",
                                                      "temporary_password": "a-long-temporary-passphrase"}).status_code == 403


def test_production_refuses_development_secrets(monkeypatch):
    s = Settings(env="production", secret_key="change-me-before-sharing")
    with pytest.raises(RuntimeError):
        s.check_production()
    s = Settings(env="production", secret_key="x" * 40,
                 owner_dsn="postgresql://postgres:strong@db/pafcps", app_dsn="postgresql://pafcps_app:strong-app-secret@db/pafcps")
    s.check_production()


def test_register_operator_with_federation_enrollment(client, robert):
    r = client.post("/api/operators", headers=robert, json={"company_name": "Lakeside Storage (synthetic)",
                                                            "enroll_in_federation": True})
    assert r.status_code == 422, "enrollment needs an agreement reference"
    r = client.post("/api/operators", headers=robert, json={"company_name": "Lakeside Storage (synthetic)",
                                                            "enroll_in_federation": True, "agreement_ref": "DUA-2026-014"})
    assert r.status_code == 201
    with owner_tx() as tx:
        assert tx.val("SELECT count(*) FROM federated_participants WHERE operator_id = %(o)s", {"o": r.json()["operator_id"]}) == 1
        # keep later federation tests on the three seeded participants
        tx.run("UPDATE federated_participants SET status = 'suspended' WHERE operator_id = %(o)s", {"o": r.json()["operator_id"]})
