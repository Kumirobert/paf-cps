"""Secure aggregation and participant services."""
import os

import numpy as np
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.x25519 import X25519PrivateKey
from fastapi.testclient import TestClient

from pafcps import federation, participant
from pafcps.db import owner_tx


def test_pairwise_masks_cancel():
    keys = [X25519PrivateKey.generate() for _ in range(3)]
    pubs = [k.public_key().public_bytes(serialization.Encoding.Raw, serialization.PublicFormat.Raw).hex() for k in keys]
    dim = 9
    vals = [np.arange(dim) * (i + 1.0) for i in range(3)]
    ids = ["a", "b", "c"]
    masked = []
    for i, me in enumerate(ids):
        v = vals[i].copy()
        for j, other in enumerate(ids):
            if other == me:
                continue
            m = participant.pairwise_mask(keys[i], pubs[j], 7, dim)
            v = v + m if me < other else v - m
        masked.append(v)
        assert not np.allclose(v, vals[i]), "a single masked vector must not reveal the update"
    assert np.allclose(sum(masked), sum(vals), atol=1e-8)


def test_secure_round_matches_screened(ids, client, robert):
    screened = client.post("/api/federation/rounds", json={"mode": "screened"}, headers=robert).json()
    secure = client.post("/api/federation/rounds", json={"mode": "secure"}, headers=robert).json()
    assert secure["status"] == "completed" and secure["mode"] == "secure"
    assert all(u["status"] == "MASKED" and u["norm"] is None for u in secure["updates"])
    # Same clipped, weighted average either way, so the candidates score the same
    assert abs(secure["metrics"]["benchmark_candidate"]["f1"] - screened["metrics"]["benchmark_candidate"]["f1"]) < 1e-3
    with owner_tx() as tx:
        stored = tx.all("SELECT update_norm, status FROM federated_updates WHERE round_id = %(r)s", {"r": secure["round_id"]})
    assert stored and all(r["update_norm"] is None for r in stored)


def test_secure_round_discards_unclipped_participant(client, robert):
    before = {m["model_version"] for m in client.get("/api/models", headers=robert).json()}
    out = client.post("/api/federation/rounds", json={"mode": "secure", "simulate_faulty_participant": True},
                      headers=robert).json()
    assert out["status"] == "failed" and out["candidate_model_id"] is None
    assert "did not clip" in out["discarded"]
    after = {m["model_version"] for m in client.get("/api/models", headers=robert).json()}
    assert before == after


def test_participant_service_over_http(ids, monkeypatch):
    """Each operator's participant runs as its own service; the coordinator reaches it with a token."""
    monkeypatch.setenv("PAFCPS_FEDERATION_TOKEN", "test-token")
    clients = {}
    with owner_tx() as tx:
        names = [r["company_name"] for r in tx.all("SELECT company_name FROM operators")]
    for name in names:
        monkeypatch.setenv("PAFCPS_PARTICIPANT_OPERATOR", name)
        clients[name] = TestClient(participant._make_app())

    assert clients[names[0]].post("/rounds/1/key").status_code == 401

    class TestHttp(participant.HttpTransport):
        def _post(self, p, path, body):
            r = clients[p["company_name"]].post(path, json=body, headers={"Authorization": f"Bearer {self.token}"})
            r.raise_for_status()
            return r.json()

    monkeypatch.setattr(participant, "transport", lambda: TestHttp({n: "http://svc" for n in names}, "test-token"))
    out = federation.run_round(None, "test", mode="secure")
    assert out["status"] == "completed" and out["accepted"] == 3
    os.environ.pop("PAFCPS_PARTICIPANT_OPERATOR", None)
