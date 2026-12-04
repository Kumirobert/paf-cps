"""M7 evidence vault: case evidence packages with a hashed manifest."""
from __future__ import annotations

import csv
import hashlib
import io
import json
import zipfile
from datetime import datetime, timedelta, timezone

from . import twin
from .config import settings
from .db import Tx


def _dump(o) -> bytes:
    return json.dumps(o, indent=2, default=str, sort_keys=True).encode()


def build_package(tx: Tx, case_id, user: dict) -> dict:
    case = tx.one("SELECT * FROM cases WHERE case_id = %(c)s", {"c": case_id})
    if case is None:
        raise LookupError("case")
    anomalies = tx.all("SELECT * FROM anomalies_detected WHERE case_id = %(c)s ORDER BY window_start", {"c": case_id})
    aids = [a["anomaly_id"] for a in anomalies]
    sims = tx.all("""SELECT s.*, m.code FROM digital_twin_sims s LEFT JOIN mitigation_catalog m USING (mitigation_id)
                     WHERE anomaly_id = ANY(%(a)s) ORDER BY m.code""", {"a": aids})
    sim_ids = [s["simulation_id"] for s in sims]
    files = {
        "case.json": _dump({"case": case,
                            "events": tx.all("SELECT * FROM case_events WHERE case_id = %(c)s ORDER BY event_id", {"c": case_id}),
                            "tasks": tx.all("SELECT * FROM case_tasks WHERE case_id = %(c)s ORDER BY created_at", {"c": case_id})}),
        "anomalies.json": _dump(anomalies),
        "simulations.json": _dump({"simulator_version": twin.SIMULATOR_VERSION, "assumptions": twin.ASSUMPTIONS,
                                   "limits": twin.LIMITS, "simulations": sims}),
        "decisions.json": _dump(tx.all("""SELECT d.*, u.full_name, u.role FROM review_decisions d JOIN users u ON u.user_id = d.decided_by
                                          WHERE d.entity_id = ANY(%(ids)s) OR d.entity_id = %(c)s ORDER BY decided_at""",
                                       {"ids": aids + sim_ids, "c": case_id})),
        "actions.json": _dump(tx.all("SELECT * FROM action_records WHERE case_id = %(c)s ORDER BY performed_at", {"c": case_id})),
        "verification.json": _dump(tx.all("SELECT * FROM verification_checks WHERE case_id = %(c)s ORDER BY checked_at", {"c": case_id})),
        "audit_entries.json": _dump(tx.all("""SELECT * FROM evidence_audit_trail
                                              WHERE entity_id = ANY(%(ids)s) ORDER BY audit_id""",
                                           {"ids": [str(x) for x in aids + sim_ids + [case_id]]})),
        "model_and_rules.json": _dump({
            "models": tx.all("SELECT model_id, model_version, artifact_sha256, validation_status, metrics FROM model_registry WHERE model_id = ANY(%(m)s)",
                             {"m": [a["model_id"] for a in anomalies if a["model_id"]]}),
            "rules": tx.all("""SELECT envelope_id, rule_name, envelope_version, rule_expression, severity, engineering_basis, status
                               FROM safety_envelopes WHERE envelope_version = ANY(%(v)s)""",
                            {"v": list({a["envelope_version"] for a in anomalies if a["envelope_version"]})})}),
    }
    if anomalies:
        a0 = anomalies[0]
        tel = tx.all("""SELECT observed_at, voltage_v, current_a, power_kw, temperature_c, state_of_charge_pct, network_packet_count,
                               unauthorized_api_attempts, command_count, latency_ms, system_status_code, data_quality_flags, source_hash
                        FROM telemetry_inbound_logs WHERE asset_id = %(a)s AND observed_at BETWEEN %(s)s AND %(e)s ORDER BY observed_at""",
                     {"a": a0["asset_id"], "s": a0["window_start"] - timedelta(minutes=30),
                      "e": a0["window_end"] + timedelta(minutes=30)})
        buf = io.StringIO()
        if tel:
            w = csv.DictWriter(buf, fieldnames=list(tel[0].keys()))
            w.writeheader()
            w.writerows(tel)
        files["telemetry_window.csv"] = buf.getvalue().encode()

    chain = tx.one("SELECT * FROM verify_audit_chain()")
    manifest = {
        "package_format": "paf-cps-evidence/1",
        "case_id": str(case_id),
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "generated_by": user["email"],
        "audit_chain_at_export": {"entries_checked": chain["entries"], "intact": chain["first_bad"] is None},
        "system_status": "prototype; synthetic data; recommendation-only",
        "files": {name: hashlib.sha256(data).hexdigest() for name, data in sorted(files.items())},
    }
    mbytes = _dump(manifest)
    manifest_sha = hashlib.sha256(mbytes).hexdigest()
    zbuf = io.BytesIO()
    with zipfile.ZipFile(zbuf, "w", zipfile.ZIP_DEFLATED) as z:
        for name, data in sorted(files.items()):
            z.writestr(name, data)
        z.writestr("manifest.json", mbytes)
    key = f"evidence/{case['operator_id']}/{case_id}/{manifest_sha[:16]}.zip"
    path = settings.object_store / key
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(zbuf.getvalue())
    pkg = tx.one("""INSERT INTO evidence_packages(operator_id, case_id, manifest_sha256, storage_key, created_by)
                    VALUES (%(op)s, %(c)s, %(h)s, %(k)s, %(u)s) RETURNING package_id""",
                 {"op": case["operator_id"], "c": case_id, "h": manifest_sha, "k": key, "u": user["user_id"]})
    tx.audit(user["email"], "evidence.exported", "case", case_id,
             {"package_id": str(pkg["package_id"]), "manifest_sha256": manifest_sha}, case["operator_id"])
    return {"package_id": str(pkg["package_id"]), "manifest_sha256": manifest_sha, "storage_key": key,
            "files": manifest["files"]}


def verify_package(blob: bytes) -> dict:
    """Recompute every file hash against the manifest inside a package."""
    with zipfile.ZipFile(io.BytesIO(blob)) as z:
        manifest = json.loads(z.read("manifest.json"))
        bad = [n for n, h in manifest["files"].items() if hashlib.sha256(z.read(n)).hexdigest() != h]
    return {"ok": not bad, "mismatched": bad, "files": len(manifest["files"])}
