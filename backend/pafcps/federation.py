"""M6 federated learning and model governance.

Each enrolled operator trains locally inside its own tenant-scoped transaction;
only a weight delta leaves that function. The coordinator validates every
update (finite values, magnitude, direction against the robust median), clips
it, aggregates the accepted ones by sample count (FedAvg), and registers a
CANDIDATE model. A human must promote a candidate before detection uses it,
and any previously approved model can be restored.

Scope note: participants are simulated inside one deployment. Secure
aggregation (cryptographic masking of individual updates) is NOT implemented
in this release; the coordinator sees each clipped delta. That is recorded as
a known limitation, not presented as a privacy guarantee.
"""
from __future__ import annotations

import hashlib
import json
from datetime import datetime, timezone

import numpy as np

from . import benchmark
from . import model as mdl
from .db import Tx, app_tx, owner_tx
from .features import enrich

CLIP_NORM = 1.0
LOCAL_EPOCHS = 60
LOCAL_LR = 0.1
PROMOTION_F1_TOLERANCE = 0.02


def _label_rows(enriched: list[dict], windows: list[dict]) -> list[int]:
    labels = []
    for e in enriched:
        lab = 0
        for w in windows:
            if w["asset_id"] == e["asset_id"] and w["window_start"] <= e["observed_at"] < w["window_end"]:
                lab = int(w["label"])
                if lab == 1:
                    break
        labels.append(lab)
    return labels


def local_train(tx: Tx, base: dict) -> dict:
    """Runs in ONE operator's scope. Returns only the delta and counts."""
    assets = tx.all("SELECT * FROM grid_assets WHERE asset_type = 'BESS_INVERTER'")
    windows = tx.all("SELECT asset_id, window_start, window_end, label FROM training_labels")
    X, y = [], []
    for a in assets:
        rows = tx.all("SELECT * FROM telemetry_inbound_logs WHERE asset_id = %(a)s ORDER BY observed_at",
                      {"a": a["asset_id"]})
        if not rows:
            continue
        enriched = enrich(rows, float(a["rated_power_kw"]), float(a["capacity_mwh"]))
        labels = _label_rows(enriched, [w for w in windows if w["asset_id"] == a["asset_id"]])
        for e, lab in zip(enriched, labels):
            if e["features"] is not None:
                X.append(e["features"])
                y.append(lab)
    if not X:
        return {"n": 0, "delta": None, "positives": 0}
    X_, y_ = np.array(X), np.array(y)
    local = mdl.train_logreg(X_, y_, base["scaler"], init=base, epochs=LOCAL_EPOCHS, lr=LOCAL_LR)
    return {"n": len(y_), "positives": int(y_.sum()), "delta": mdl.vec(local) - mdl.vec(base),
            "local_metrics": mdl.evaluate(local, X_, y_)}


def _screen(updates: list[dict]) -> tuple[list, list]:
    """Screened mode: the coordinator sees each delta, quarantines outliers, clips the rest."""
    raw = [u for u in updates if u.get("delta") is not None]
    finite = [u["delta"] for u in raw if np.all(np.isfinite(u["delta"]))]
    norms = [float(np.linalg.norm(d)) for d in finite]
    med_norm = float(np.median(norms)) if norms else 0.0
    med_dir = np.median(np.array(finite), axis=0) if finite else None
    accepted, records = [], []
    for u in updates:
        rec = {"participant_id": u["participant_id"], "n": u["n"], "clipped": False}
        d = u.get("delta")
        if d is None:
            rec |= {"norm": 0.0, "status": "QUARANTINED", "reason": "no labeled local data", "sha": "0" * 64}
            records.append(rec)
            continue
        rec["sha"] = hashlib.sha256(np.asarray(d).tobytes()).hexdigest()
        norm = float(np.linalg.norm(d)) if np.all(np.isfinite(d)) else float("inf")
        rec["norm"] = norm if np.isfinite(norm) else 1e9
        reason = None
        if not np.all(np.isfinite(d)):
            reason = "malformed update: non-finite values"
        elif med_norm > 0 and norm > 5 * med_norm and len(norms) >= 3:
            reason = f"magnitude {norm:.2f} exceeds 5x median ({med_norm:.2f})"
        elif med_dir is not None and len(finite) >= 3:
            cos = float(d @ med_dir / (np.linalg.norm(d) * np.linalg.norm(med_dir) + 1e-12))
            if cos < 0:
                reason = f"direction disagrees with participant median (cosine {cos:.2f})"
        if reason:
            rec |= {"status": "QUARANTINED", "reason": reason}
        else:
            if norm > CLIP_NORM:
                d = d * (CLIP_NORM / norm)
                rec["clipped"] = True
            rec |= {"status": "ACCEPTED", "reason": None}
            accepted.append((u["n"], d))
        records.append(rec)
    if not accepted:
        return None, records
    total = sum(n for n, _ in accepted)
    return sum(n * d for n, d in accepted) / total, records


def _secure_sum(updates: list[dict]) -> tuple[np.ndarray | None, list, str | None]:
    """Secure mode: only masked vectors arrive; their sum is the weighted sum of clipped deltas."""
    records, masked, total = [], [], 0
    for u in updates:
        rec = {"participant_id": u["participant_id"], "n": u["n"], "clipped": True, "norm": None}
        if u.get("masked") is None:
            rec |= {"status": "QUARANTINED", "reason": "no labeled local data", "sha": "0" * 64}
        else:
            rec |= {"status": "MASKED", "reason": "contents hidden by secure aggregation",
                    "sha": hashlib.sha256(np.asarray(u["masked"]).tobytes()).hexdigest()}
            masked.append(np.asarray(u["masked"], dtype=float))
            total += u["n"]
        records.append(rec)
    if len(masked) != len(updates):
        # Without dropout recovery, missing participants leave masks uncancelled.
        return None, records, "a participant sent no update, so the masks cannot cancel; round discarded"
    agg = sum(masked) / total
    if not np.all(np.isfinite(agg)):
        return None, records, "aggregate has non-finite values; round discarded"
    norm = float(np.linalg.norm(agg))
    if norm > CLIP_NORM * 1.0001:
        # A weighted mean of vectors clipped to CLIP_NORM cannot exceed it: someone did not clip.
        return None, records, (f"aggregate norm {norm:.2f} exceeds the clip bound {CLIP_NORM}; "
                               f"a participant did not clip; round discarded")
    return agg, records, None


def run_round(started_by, actor: str, simulate_faulty_participant: bool = False, mode: str = "screened") -> dict:
    from .participant import transport
    if mode not in ("screened", "secure"):
        raise GovernanceError("mode must be screened or secure")
    method = "fedavg_clipped_median_screen" if mode == "screened" else "secure_aggregation_pairwise_masks"
    with owner_tx() as otx:
        base_row = otx.one("SELECT * FROM model_registry WHERE is_active")
        participants = otx.all("""SELECT p.participant_id, p.operator_id, o.company_name FROM federated_participants p
                                  JOIN operators o USING (operator_id) WHERE p.status = 'active' ORDER BY o.company_name""")
        rnd = otx.one("""INSERT INTO federated_rounds(base_model_id, aggregation_method, clip_norm, participant_count, started_by, mode)
                         VALUES (%(b)s, %(m)s, %(c)s, %(n)s, %(u)s, %(mode)s) RETURNING round_id""",
                      {"b": base_row["model_id"], "m": method, "c": CLIP_NORM, "n": len(participants), "u": started_by, "mode": mode})
    base = base_row["parameters"]
    round_id = rnd["round_id"]
    t = transport()

    peers = {}
    if mode == "secure":
        for p in participants:
            peers[str(p["participant_id"])] = t.key(p, round_id)

    updates = []
    for i, p in enumerate(participants):
        fault = simulate_faulty_participant and i == len(participants) - 1
        r = t.update(p, round_id, base=base, mode=mode, clip_norm=CLIP_NORM, me=str(p["participant_id"]),
                     peers=peers or None, test_harness_fault=fault)
        updates.append({"participant_id": p["participant_id"], "operator": p["company_name"], "n": r["n"],
                        "positives": r.get("positives", 0), "test_harness_fault": fault,
                        "delta": np.asarray(r["delta"], dtype=float) if r.get("delta") is not None else None,
                        "masked": r.get("masked")})

    discard_reason = None
    if mode == "screened":
        agg, records = _screen(updates)
    else:
        agg, records, discard_reason = _secure_sum(updates)
    accepted = [r for r in records if r["status"] in ("ACCEPTED", "MASKED")] if agg is not None else []

    metrics: dict = {"mode": mode, "participants": [
        {"operator": u["operator"], "n": u["n"], "positives": u["positives"], "test_harness_fault": u["test_harness_fault"]}
        for u in updates]}
    if discard_reason:
        metrics["discarded"] = discard_reason
    candidate_id = None
    status = "failed"
    if agg is not None:
        cand = mdl.from_vec(mdl.vec(base) + agg, base)
        Xte, yte = benchmark.load()["test"]
        base_m, cand_m = mdl.evaluate(base, Xte, yte), mdl.evaluate(cand, Xte, yte)
        metrics |= {"benchmark_base": base_m, "benchmark_candidate": cand_m,
                    "f1_change": round(cand_m["f1"] - base_m["f1"], 4)}
        status = "completed"
    with owner_tx() as otx:
        if agg is not None:
            version = f"fed-r{round_id}"
            row = otx.one("""INSERT INTO model_registry(model_version, model_type, artifact_sha256, feature_schema_version,
                               parameters, metrics, validation_status, parent_model_id)
                             VALUES (%(v)s, 'logistic_regression', %(h)s, %(f)s, %(p)s, %(m)s, 'CANDIDATE', %(b)s)
                             RETURNING model_id""",
                          {"v": version, "h": mdl.artifact_hash(cand), "f": cand["feature_schema_version"], "p": cand,
                           "m": {"benchmark": cand_m, "round_id": round_id, "mode": mode}, "b": base_row["model_id"]})
            candidate_id = row["model_id"]
        for r in records:
            otx.run("""INSERT INTO federated_updates(round_id, participant_id, n_samples, update_norm, clipped, status, reason, update_sha256)
                       VALUES (%(r)s, %(p)s, %(n)s, %(norm)s, %(c)s, %(s)s, %(re)s, %(h)s)""",
                    {"r": round_id, "p": r["participant_id"], "n": r["n"],
                     "norm": None if r["norm"] is None else round(min(r["norm"], 1e6), 5),
                     "c": r["clipped"], "s": r["status"], "re": r["reason"], "h": r["sha"]})
        otx.run("""UPDATE federated_rounds SET status = %(s)s, candidate_model_id = %(c)s, accepted_updates = %(a)s,
                     rejected_updates = %(rj)s, metrics = %(m)s, completed_at = now() WHERE round_id = %(r)s""",
                {"s": status, "c": candidate_id, "a": len(accepted), "rj": len(records) - len(accepted),
                 "m": metrics, "r": round_id})
        otx.audit(actor, "federation.round_completed", "federated_round", round_id,
                  {"mode": mode, "accepted": len(accepted), "rejected": len(records) - len(accepted),
                   "candidate": str(candidate_id) if candidate_id else None, "discarded": discard_reason,
                   "f1_change": metrics.get("f1_change"), "test_harness_fault": simulate_faulty_participant})
    return {"round_id": round_id, "mode": mode, "status": status,
            "candidate_model_id": str(candidate_id) if candidate_id else None,
            "accepted": len(accepted), "quarantined": len(records) - len(accepted), "discarded": discard_reason,
            "metrics": metrics,
            "updates": [{k: v for k, v in r.items() if k != "sha"} | {"participant_id": str(r["participant_id"])} for r in records]}


class GovernanceError(ValueError):
    pass


def promote(model_id, user_id, actor: str, rationale: str) -> dict:
    with owner_tx() as tx:
        cand = tx.one("SELECT * FROM model_registry WHERE model_id = %(m)s FOR UPDATE", {"m": model_id})
        if cand is None:
            raise GovernanceError("model not found")
        if cand["validation_status"] != "CANDIDATE":
            raise GovernanceError(f"only CANDIDATE models can be promoted (this one is {cand['validation_status']})")
        cur = tx.one("SELECT * FROM model_registry WHERE is_active")
        Xte, yte = benchmark.load()["test"]
        cm, bm = mdl.evaluate(cand["parameters"], Xte, yte), mdl.evaluate(cur["parameters"], Xte, yte)
        if cm["f1"] < bm["f1"] - PROMOTION_F1_TOLERANCE:
            raise GovernanceError(f"promotion gate failed: candidate F1 {cm['f1']} is below active F1 {bm['f1']} "
                                  f"minus tolerance {PROMOTION_F1_TOLERANCE}")
        tx.run("UPDATE model_registry SET is_active = FALSE WHERE is_active")
        tx.run("UPDATE model_registry SET is_active = TRUE, validation_status = 'APPROVED' WHERE model_id = %(m)s", {"m": model_id})
        tx.run("""INSERT INTO model_promotions(model_id, previous_model_id, action, approved_by, rationale)
                  VALUES (%(m)s, %(p)s, 'PROMOTE', %(u)s, %(r)s)""",
               {"m": model_id, "p": cur["model_id"], "u": user_id, "r": rationale})
        tx.run("""INSERT INTO review_decisions(entity_type, entity_id, decision, rationale, decided_by)
                  VALUES ('model', %(m)s, 'approve', %(r)s, %(u)s)""", {"m": model_id, "r": rationale, "u": user_id})
        tx.audit(actor, "model.promoted", "model", model_id,
                 {"version": cand["model_version"], "previous": cur["model_version"], "benchmark": cm, "rationale": rationale})
        return {"active": cand["model_version"], "previous": cur["model_version"], "benchmark": cm}


def reject(model_id, user_id, actor: str, rationale: str) -> dict:
    with owner_tx() as tx:
        m = tx.one("SELECT * FROM model_registry WHERE model_id = %(m)s", {"m": model_id})
        if m is None or m["validation_status"] != "CANDIDATE":
            raise GovernanceError("only CANDIDATE models can be rejected")
        tx.run("UPDATE model_registry SET validation_status = 'REJECTED' WHERE model_id = %(m)s", {"m": model_id})
        tx.run("""INSERT INTO review_decisions(entity_type, entity_id, decision, rationale, decided_by)
                  VALUES ('model', %(m)s, 'reject', %(r)s, %(u)s)""", {"m": model_id, "r": rationale, "u": user_id})
        tx.audit(actor, "model.rejected", "model", model_id, {"version": m["model_version"], "rationale": rationale})
        return {"rejected": m["model_version"]}


def rollback(target_model_id, user_id, actor: str, rationale: str) -> dict:
    with owner_tx() as tx:
        target = tx.one("SELECT * FROM model_registry WHERE model_id = %(m)s", {"m": target_model_id})
        if target is None or target["validation_status"] != "APPROVED":
            raise GovernanceError("rollback target must be a previously approved model")
        cur = tx.one("SELECT * FROM model_registry WHERE is_active")
        if cur["model_id"] == target["model_id"]:
            raise GovernanceError("target is already active")
        tx.run("UPDATE model_registry SET is_active = FALSE WHERE is_active")
        tx.run("UPDATE model_registry SET is_active = TRUE WHERE model_id = %(m)s", {"m": target_model_id})
        tx.run("""INSERT INTO model_promotions(model_id, previous_model_id, action, approved_by, rationale)
                  VALUES (%(m)s, %(p)s, 'ROLLBACK', %(u)s, %(r)s)""",
               {"m": target_model_id, "p": cur["model_id"], "u": user_id, "r": rationale})
        tx.audit(actor, "model.rolled_back", "model", target_model_id,
                 {"restored": target["model_version"], "replaced": cur["model_version"], "rationale": rationale})
        return {"active": target["model_version"], "replaced": cur["model_version"]}


def train_reference_model(sample_frac: float = 0.25, seed: int = 7) -> dict:
    """v0.1: trained on a sample of the synthetic reference benchmark only (no operator data)."""
    Xtr, ytr = benchmark.load()["train"]
    rng = np.random.default_rng(seed)
    idx = rng.random(len(ytr)) < sample_frac
    scaler = mdl.fit_scaler(Xtr)
    params = mdl.train_logreg(Xtr[idx], ytr[idx], scaler, epochs=40, lr=0.1)
    params["trained_at"] = datetime.now(timezone.utc).isoformat()
    params["training_data"] = f"synthetic benchmark train split, {sample_frac:.0%} sample, seed {seed}"
    return params


def fingerprint(operator_id) -> str:
    return hashlib.sha256(f"participant-credential:{operator_id}".encode()).hexdigest()


def dumps(o) -> str:
    return json.dumps(o, default=str)
