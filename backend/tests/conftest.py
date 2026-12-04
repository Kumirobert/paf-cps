import pytest
from fastapi.testclient import TestClient

from pafcps.main import app
from pafcps.seed import DEMO_PASSWORD, seed


@pytest.fixture(scope="session")
def ids():
    """Fresh database seeded from the synthetic data (incident days included)."""
    return seed(with_incidents=True, quiet=True)


@pytest.fixture(scope="session")
def client(ids):
    return TestClient(app)


@pytest.fixture(scope="session")
def login(client):
    cache = {}

    def _login(email: str) -> dict:
        if email not in cache:
            r = client.post("/api/auth/login", json={"email": email, "password": DEMO_PASSWORD})
            assert r.status_code == 200, r.text
            cache[email] = {"Authorization": f"Bearer {r.json()['token']}"}
        return cache[email]
    return _login


@pytest.fixture(scope="session")
def robert(login):
    return login("robert@paf-cps.demo")
