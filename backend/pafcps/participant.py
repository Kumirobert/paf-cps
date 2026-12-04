"""Federated participant: the code that runs on each operator's side.

A participant trains on its own tenant's data and returns only an update.
It runs either in-process (tests, single-machine demo) or as its own HTTP
service, one per operator (docker compose services participant-*).

Secure aggregation (mode "secure"), a simplified form of Bonawitz et al. 2017:
  1. Each participant makes a fresh X25519 key pair for the round and
     publishes only the public key.
  2. For every other participant j, it derives a shared secret with j's public
     key, expands it with HKDF into a seed, and draws a mask vector m_ij from a
     seeded generator. The lower-ordered participant adds m_ij, the higher one
     subtracts it, so every pair's masks cancel in the sum.
  3. It clips its own delta to the agreed norm, weights it by its sample count,
     adds its masks and sends the result. The coordinator sees only masked
     vectors; their sum is the weighted sum of clipped deltas.
Limits of this implementation (documented in governance/federation.md): no
dropout recovery (a missing participant aborts the round), no defence against
a participant who skips clipping beyond the aggregate bound check, and keys
are per round and unauthenticated beyond the coordinator token.
"""
from __future__ import annotations

import hashlib
import os
from dataclasses import dataclass, field

import numpy as np
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric.x25519 import X25519PrivateKey, X25519PublicKey
from cryptography.hazmat.primitives.kdf.hkdf import HKDF

from . import model as mdl
from .db import Tx, app_tx

MASK_SCALE = 50.0


def clip(delta: np.ndarray, norm: float) -> tuple[np.ndarray, bool]:
    n = float(np.linalg.norm(delta))
    if n > norm:
        return delta * (norm / n), True
    return delta, False


def pairwise_mask(private: X25519PrivateKey, peer_public_b64: str, round_id: int, dim: int) -> np.ndarray:
    peer = X25519PublicKey.from_public_bytes(bytes.fromhex(peer_public_b64))
    shared = private.exchange(peer)
    seed = HKDF(algorithm=hashes.SHA256(), length=32, salt=None,
                info=f"paf-cps/secagg/round/{round_id}".encode()).derive(shared)
    rng = np.random.default_rng(int.from_bytes(seed, "big"))
    return rng.standard_normal(dim) * MASK_SCALE


@dataclass
class RoundState:
    private: X25519PrivateKey
    public_hex: str


@dataclass
class ParticipantCore:
    """Holds per-round secrets in memory only; never persisted or sent."""
    operator_id: str
    rounds: dict = field(default_factory=dict)

    def round_key(self, round_id: int) -> str:
        priv = X25519PrivateKey.generate()
        pub = priv.public_key().public_bytes(serialization.Encoding.Raw, serialization.PublicFormat.Raw).hex()
        self.rounds[round_id] = RoundState(priv, pub)
        return pub

    def update(self, round_id: int, base: dict, mode: str, clip_norm: float, me: str,
               peers: dict[str, str] | None = None, test_harness_fault: bool = False) -> dict:
        from .federation import local_train  # local import: federation imports this module
        with app_tx([self.operator_id]) as tx:   # tenant boundary
            u = local_train(tx, base)
        if u["delta"] is None:
            self.rounds.pop(round_id, None)
            return {"n": 0, "positives": 0, "status": "no_data"}
        delta = u["delta"]
        if test_harness_fault:
            delta = -40.0 * delta + 5.0         # emulate a poisoned participant
        if mode == "screened":
            return {"n": u["n"], "positives": u["positives"], "delta": delta.tolist(), "status": "ok"}

        # secure: clip locally (an honest participant does; a faulty one may not), weight, mask
        if not test_harness_fault:
            delta, _ = clip(delta, clip_norm)
        state = self.rounds.pop(round_id, None)
        if state is None:
            raise ValueError("no key for this round")
        masked = delta * u["n"]
        for pid, pub in sorted((peers or {}).items()):
            if pid == me:
                continue
            m = pairwise_mask(state.private, pub, round_id, masked.shape[0])
            masked = masked + m if me < pid else masked - m
        return {"n": u["n"], "positives": u["positives"], "masked": masked.tolist(), "status": "ok"}


# ---------------------------------------------------------------- transports
class InProcessTransport:
    def __init__(self):
        self.cores: dict[str, ParticipantCore] = {}

    def _core(self, operator_id) -> ParticipantCore:
        return self.cores.setdefault(str(operator_id), ParticipantCore(str(operator_id)))

    def key(self, p: dict, round_id: int) -> str:
        return self._core(p["operator_id"]).round_key(round_id)

    def update(self, p: dict, round_id: int, **kw) -> dict:
        return self._core(p["operator_id"]).update(round_id, **kw)


class HttpTransport:
    """Coordinator side. PAFCPS_PARTICIPANTS='Company name=http://host:port;...'"""

    def __init__(self, mapping: dict[str, str], token: str):
        self.mapping, self.token = mapping, token

    def _post(self, p: dict, path: str, body: dict) -> dict:
        import httpx
        url = self.mapping.get(p["company_name"])
        if not url:
            raise RuntimeError(f"no participant service configured for {p['company_name']}")
        r = httpx.post(url.rstrip("/") + path, json=body, timeout=120,
                       headers={"Authorization": f"Bearer {self.token}"})
        r.raise_for_status()
        return r.json()

    def key(self, p: dict, round_id: int) -> str:
        return self._post(p, f"/rounds/{round_id}/key", {})["public_key"]

    def update(self, p: dict, round_id: int, **kw) -> dict:
        return self._post(p, f"/rounds/{round_id}/update", kw)


_inproc = InProcessTransport()


def transport():
    spec = os.getenv("PAFCPS_PARTICIPANTS", "").strip()
    if not spec:
        return _inproc
    mapping = dict(item.split("=", 1) for item in spec.split(";") if "=" in item)
    return HttpTransport({k.strip(): v.strip() for k, v in mapping.items()}, os.getenv("PAFCPS_FEDERATION_TOKEN", ""))


# ------------------------------------------------------ participant service
from pydantic import BaseModel  # noqa: E402


class UpdateIn(BaseModel):
    base: dict
    mode: str
    clip_norm: float
    me: str
    peers: dict[str, str] | None = None
    test_harness_fault: bool = False


def _make_app():
    import hmac

    from fastapi import FastAPI, Header, HTTPException

    from .db import owner_tx

    app = FastAPI(title="PAF-CPS participant")
    token = os.getenv("PAFCPS_FEDERATION_TOKEN", "")
    name = os.getenv("PAFCPS_PARTICIPANT_OPERATOR", "")
    state: dict = {}

    def core() -> ParticipantCore:
        if "core" not in state:
            with owner_tx() as tx:   # resolve own operator id once; all training runs tenant-scoped
                row = tx.one("SELECT operator_id FROM operators WHERE company_name = %(n)s", {"n": name})
            if not row:
                raise HTTPException(503, f"operator {name!r} not found")
            state["core"] = ParticipantCore(str(row["operator_id"]))
        return state["core"]

    def auth(authorization: str):
        if not token or not hmac.compare_digest(authorization, f"Bearer {token}"):
            raise HTTPException(401, "coordinator token required")

    @app.get("/health")
    def health():
        return {"operator": name, "ok": True}

    @app.post("/rounds/{round_id}/key")
    def key(round_id: int, authorization: str = Header(default="")):
        auth(authorization)
        return {"public_key": core().round_key(round_id)}

    @app.post("/rounds/{round_id}/update")
    def update(round_id: int, body: UpdateIn, authorization: str = Header(default="")):
        auth(authorization)
        return core().update(round_id, **body.model_dump())

    return app


def masked_sha(vec) -> str:
    return hashlib.sha256(np.asarray(vec, dtype=float).tobytes()).hexdigest()


app = _make_app() if os.getenv("PAFCPS_PARTICIPANT_OPERATOR") else None
