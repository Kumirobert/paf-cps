"""Invited-tester account: sign-in by username, every workflow, no account management."""
from pafcps.seed import DEMO_PASSWORD


def test_tester_signs_in_by_username_and_cannot_manage_accounts(client):
    r = client.post("/api/auth/login", json={"email": "tester", "password": DEMO_PASSWORD})
    assert r.status_code == 200, r.text
    h = {"Authorization": f"Bearer {r.json()['token']}"}
    me = client.get("/api/me", headers=h).json()
    assert me["role"] == "tester"
    assert {"decide", "close", "rules_approve", "federation", "models_promote"} <= set(me["permissions"])
    assert "users" not in me["permissions"]
    assert len(me["operators"]) == 3
    assert client.get("/api/users", headers=h).status_code == 403


def test_wrong_password_and_unknown_username_give_the_same_answer(client):
    a = client.post("/api/auth/login", json={"email": "tester", "password": "not-it"})
    b = client.post("/api/auth/login", json={"email": "nobody", "password": "not-it"})
    assert a.status_code == b.status_code == 401
    assert a.json() == b.json()


def test_owner_password_is_separate_when_set(monkeypatch):
    import importlib
    import pafcps.seed as seed_mod
    monkeypatch.setenv("PAFCPS_DEMO_PASSWORD", "tester-pass-123")
    monkeypatch.setenv("PAFCPS_OWNER_PASSWORD", "owner-pass-456")
    m = importlib.reload(seed_mod)
    try:
        assert m.DEMO_PASSWORD == "tester-pass-123" and m.OWNER_PASSWORD == "owner-pass-456"
    finally:
        monkeypatch.delenv("PAFCPS_DEMO_PASSWORD")
        monkeypatch.delenv("PAFCPS_OWNER_PASSWORD")
        importlib.reload(seed_mod)


def test_shared_demo_sign_in_cannot_change_its_password(client):
    tok = client.post("/api/auth/login", json={"email": "tester", "password": DEMO_PASSWORD}).json()["token"]
    r = client.post("/api/me/password", headers={"Authorization": f"Bearer {tok}"},
                    json={"current_password": DEMO_PASSWORD, "new_password": "someone-else-locked-out"})
    assert r.status_code == 403
    assert client.post("/api/auth/login", json={"email": "tester", "password": DEMO_PASSWORD}).status_code == 200
