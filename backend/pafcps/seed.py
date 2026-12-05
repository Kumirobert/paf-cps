"""Build a demo database from the synthetic data in data/.

    python -m pafcps.seed            # reset schema, seed registry, rules, model, history, incidents

Demo accounts use development-only passwords printed at the end. The rule set
and reference model are approved by a non-login 'demo seed' account so the
demo runs; that is NOT a product-owner approval and is labeled as such in the
audit trail. The product owner re-approves rules in the app before any
evidence use.
"""
from __future__ import annotations

import os

import json
import sys

import psycopg
from psycopg import sql as psycopg_sql

from .config import settings
from .db import app_tx, owner_tx, reset_schema
from .federation import fingerprint, train_reference_model
from .ingest import import_labels, import_telemetry
from .model import artifact_hash
from .security import hash_password

# Every demo account shares one password. Set PAFCPS_DEMO_PASSWORD on any copy other people can reach
# and hand it out yourself; the sign-in page never shows it.
DEMO_PASSWORD = os.getenv("PAFCPS_DEMO_PASSWORD") or "paf-cps-demo"
# The product owner's own account gets a separate password, so testers cannot sign in as the administrator.
OWNER_PASSWORD = os.getenv("PAFCPS_OWNER_PASSWORD") or DEMO_PASSWORD
SEED_ACTOR = "demo-seed (not a human approval)"


def seed(with_incidents: bool = True, quiet: bool = False) -> dict:
    reset_schema()
    app_pw = os.getenv("PAFCPS_APP_DB_PASSWORD")
    if app_pw:
        with psycopg.connect(settings.owner_dsn, autocommit=True) as conn:
            conn.execute(psycopg_sql.SQL("ALTER ROLE pafcps_app PASSWORD {}").format(psycopg_sql.Literal(app_pw)))
    registry = json.loads((settings.data_dir / "operators.json").read_text())
    ids: dict = {"operators": {}, "users": {}}
    with owner_tx() as tx:
        seed_user = tx.one("""INSERT INTO users(email, full_name, password_hash, role, is_active)
                              VALUES ('seed@paf-cps.local', 'Demo seed (not a human approval)', '!', 'admin', FALSE)
                              RETURNING user_id""")["user_id"]
        ids["seed_user"] = seed_user
        for op in registry:
            oid = tx.one("""INSERT INTO operators(company_name, region_zone, compliance_tier)
                            VALUES (%(n)s, %(r)s, %(c)s) RETURNING operator_id""",
                         {"n": op["company_name"], "r": op["region_zone"], "c": op["compliance_tier"]})["operator_id"]
            ids["operators"][op["key"]] = oid
            tx.set_scope([oid])
            for a in op["assets"]:
                tx.run("""INSERT INTO grid_assets(operator_id, asset_name, asset_type, capacity_mwh, rated_power_kw,
                            scada_protocol, firmware_version)
                          VALUES (%(op)s, %(n)s, %(t)s, %(c)s, %(p)s, %(s)s, %(f)s)""",
                       {"op": oid, "n": a["asset_name"], "t": a["asset_type"], "c": a["capacity_mwh"],
                        "p": a["rated_power_kw"], "s": a["scada_protocol"], "f": a["firmware_version"]})
            tx.audit(SEED_ACTOR, "operator.registered", "operator", oid, {"name": op["company_name"]}, oid)
            tx.run("""INSERT INTO federated_participants(operator_id, credential_fingerprint, agreement_ref)
                      VALUES (%(op)s, %(f)s, 'DEMO-FEDERATION-AGREEMENT-v0')""", {"op": oid, "f": fingerprint(oid)})

        users = [
            ("robert@paf-cps.demo", "Robert Kumi Adu-Gyamfi (product owner)", "admin", list(ids["operators"])),
            ("tester@paf-cps.demo", "Invited tester", "tester", list(ids["operators"])),
            ("engineer@paf-cps.demo", "Dana Okafor (OT engineer)", "engineer", list(ids["operators"])),
            ("analyst.gulf@paf-cps.demo", "Gulf analyst", "analyst", ["gulf"]),
            ("approver.gulf@paf-cps.demo", "Gulf shift supervisor", "approver", ["gulf"]),
            ("analyst.prairie@paf-cps.demo", "Prairie analyst", "analyst", ["prairie"]),
            ("analyst.mountain@paf-cps.demo", "Mountain analyst", "analyst", ["mountain"]),
        ]
        for email, name, role, ops in users:
            uid = tx.one("""INSERT INTO users(email, full_name, password_hash, role) VALUES (%(e)s, %(n)s, %(p)s, %(r)s)
                            RETURNING user_id""", {"e": email, "n": name, "p": hash_password(OWNER_PASSWORD if role == "admin" else DEMO_PASSWORD), "r": role})["user_id"]
            ids["users"][email] = uid
            for k in ops:
                tx.run("INSERT INTO operator_memberships(user_id, operator_id) VALUES (%(u)s, %(o)s)",
                       {"u": uid, "o": ids["operators"][k]})

        load_reference(tx, seed_user, approve_rules=True)

    robert = ids["users"]["robert@paf-cps.demo"]
    results = {}
    for key, oid in ids["operators"].items():
        with app_tx([oid]) as tx:
            hist = (settings.data_dir / f"history_{key}.csv").read_bytes()
            results[f"history_{key}"] = import_telemetry(tx, oid, robert, SEED_ACTOR, f"history_{key}.csv", hist,
                                                         run_detection=False)
            results[f"labels_{key}"] = import_labels(tx, oid, SEED_ACTOR, f"labels_{key}.csv",
                                                     (settings.data_dir / f"labels_{key}.csv").read_bytes())
    if with_incidents:
        for key, oid in ids["operators"].items():
            with app_tx([oid]) as tx:
                inc = (settings.data_dir / f"incident_{key}.csv").read_bytes()
                results[f"incident_{key}"] = import_telemetry(tx, oid, robert, SEED_ACTOR, f"incident_{key}.csv", inc)
    if not quiet:
        print(json.dumps({k: v for k, v in results.items()}, indent=2, default=str))
        print("\nDemo accounts (password from PAFCPS_DEMO_PASSWORD; development default otherwise):")
        for email in ids["users"]:
            print("  ", email)
    return ids | {"results": results}


def load_reference(tx, approver_id, approve_rules: bool) -> None:
    """Rules, response catalogue and reference model. In production the rules
    load as drafts: detection ignores them until the product owner approves each."""
    from . import benchmark, model as mdl
    for path in sorted(settings.rules_dir.glob("*_v*.json")):
        spec = json.loads(path.read_text())
        if "rules" in spec:
            for r in spec["rules"]:
                eid = tx.one("""INSERT INTO safety_envelopes(asset_type, envelope_version, rule_name, rule_expression,
                                  severity, description, engineering_basis, status)
                                VALUES (%(t)s, %(v)s, %(n)s, %(x)s, %(s)s, %(d)s, %(b)s, %(st)s) RETURNING envelope_id""",
                             {"t": spec["asset_type"], "v": spec["envelope_version"], "n": r["rule_name"],
                              "x": r["rule_expression"], "s": r["severity"], "d": r["description"],
                              "b": r["engineering_basis"], "st": "approved" if approve_rules else "draft"})["envelope_id"]
                if approve_rules:
                    tx.run("""INSERT INTO review_decisions(entity_type, entity_id, decision, rationale, decided_by)
                              VALUES ('safety_envelope', %(e)s, 'approve', 'Demo seed so the synthetic demo runs; requires product-owner re-approval', %(u)s)""",
                           {"e": eid, "u": approver_id})
            tx.audit(SEED_ACTOR, "rules.loaded", "safety_envelope_set", f"{spec['asset_type']}:{spec['envelope_version']}",
                     {"rules": [r["rule_name"] for r in spec["rules"]], "file": path.name,
                      "status": "approved (demo seed)" if approve_rules else "draft"})
        if "mitigations" in spec:
            for m in spec["mitigations"]:
                tx.run("""INSERT INTO mitigation_catalog(asset_type, code, name, description, twin_effect)
                          VALUES (%(t)s, %(c)s, %(n)s, %(d)s, %(e)s)""",
                       {"t": spec["asset_type"], "c": m["code"], "n": m["name"], "d": m["description"], "e": m["twin_effect"]})
    params = train_reference_model()
    Xte, yte = benchmark.load()["test"]
    mid = tx.one("""INSERT INTO model_registry(model_version, model_type, artifact_sha256, feature_schema_version,
                      parameters, metrics, validation_status, is_active)
                    VALUES ('ref-0.1', 'logistic_regression', %(h)s, %(f)s, %(p)s, %(m)s, 'APPROVED', TRUE)
                    RETURNING model_id""",
                 {"h": artifact_hash(params), "f": params["feature_schema_version"], "p": params,
                  "m": {"benchmark": mdl.evaluate(params, Xte, yte)}})["model_id"]
    tx.run("""INSERT INTO model_promotions(model_id, action, approved_by, rationale)
              VALUES (%(m)s, 'PROMOTE', %(u)s, 'Reference model trained on the synthetic benchmark only')""",
           {"m": mid, "u": approver_id})
    tx.audit(SEED_ACTOR, "model.registered", "model", mid, {"version": "ref-0.1", "training": params["training_data"]})


def bootstrap_production(admin_email: str, admin_name: str, admin_password: str, app_db_password: str) -> None:
    """Empty production install: schema, reference content, one admin. No synthetic operators or data."""
    from .security import check_password_policy
    problem = check_password_policy(admin_password)
    if problem:
        raise SystemExit(f"PAFCPS_ADMIN_PASSWORD: {problem}")
    if len(app_db_password) < 16:
        raise SystemExit("PAFCPS_APP_DB_PASSWORD must be at least 16 characters")
    reset_schema()
    with owner_tx() as tx:
        tx.run("SELECT 1")
        with tx.conn.cursor() as cur:
            cur.execute(psycopg_sql.SQL("ALTER ROLE pafcps_app PASSWORD {}").format(psycopg_sql.Literal(app_db_password)))
        sys_user = tx.one("""INSERT INTO users(email, full_name, password_hash, role, is_active)
                             VALUES ('system@paf-cps.local', 'System (not a person)', '!', 'admin', FALSE) RETURNING user_id""")["user_id"]
        tx.one("""INSERT INTO users(email, full_name, password_hash, role) VALUES (%(e)s, %(n)s, %(p)s, 'admin')
                  RETURNING user_id""", {"e": admin_email.lower(), "n": admin_name, "p": hash_password(admin_password)})
        load_reference(tx, sys_user, approve_rules=False)
        tx.audit("bootstrap", "install.production", "system", "paf-cps", {"admin": admin_email.lower()})


if __name__ == "__main__":
    seed(with_incidents="--no-incidents" not in sys.argv)
