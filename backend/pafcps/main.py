"""PAF-CPS HTTP API (FastAPI). Every handler runs in one tenant-scoped transaction."""
from __future__ import annotations

import csv
import io
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
from typing import Literal
from uuid import UUID

from fastapi import Depends, FastAPI, File, Header, HTTPException, Query, Request, UploadFile
from fastapi.responses import FileResponse, PlainTextResponse, Response
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from . import cases as wf
from . import evidence, federation
from .config import settings
from .db import app_tx, owner_tx
from .ingest import ImportError_, import_labels, import_telemetry
from .rules import RuleError, validate
from .security import PERMISSIONS, check_password_policy, hash_password, issue_token, read_token, verify_password

settings.check_production()

app = FastAPI(title="PAF-CPS", version="1.0.0-rc1",
              description="Physics-Aware Federated Cyber-Physical Security Platform. Recommendation-only prototype on synthetic data.")


@app.middleware("http")
async def security_headers(request: Request, call_next):
    resp = await call_next(request)
    resp.headers.setdefault("X-Content-Type-Options", "nosniff")
    resp.headers.setdefault("X-Frame-Options", "DENY")
    resp.headers.setdefault("Referrer-Policy", "no-referrer")
    resp.headers.setdefault("Permissions-Policy", "camera=(), microphone=(), geolocation=()")
    resp.headers.setdefault("Content-Security-Policy",
                            "default-src 'self'; img-src 'self' data:; style-src 'self' 'unsafe-inline'; "
                            "font-src 'self'; connect-src 'self'; frame-ancestors 'none'; base-uri 'self'")
    if request.url.path.startswith("/api/"):
        resp.headers.setdefault("Cache-Control", "no-store")
    return resp


# ------------------------------------------------------------------ auth
def current_user(authorization: str = Header(default="")) -> dict:
    token = authorization.removeprefix("Bearer ").strip()
    uid = read_token(token) if token else None
    if not uid:
        raise HTTPException(401, "not authenticated")
    with owner_tx() as tx:
        u = tx.one("SELECT user_id, email, full_name, role, is_active FROM users WHERE user_id = %(u)s", {"u": uid})
        if not u or not u["is_active"]:
            raise HTTPException(401, "account inactive")
        u["operator_ids"] = [r["operator_id"] for r in tx.all(
            "SELECT operator_id FROM operator_memberships WHERE user_id = %(u)s", {"u": uid})]
    u["permissions"] = PERMISSIONS[u["role"]]
    return u


def need(user: dict, perm: str) -> None:
    if perm not in user["permissions"]:
        raise HTTPException(403, f"role '{user['role']}' lacks permission '{perm}'")


@contextmanager
def scoped(user: dict):
    with app_tx(user["operator_ids"]) as tx:
        yield tx


def not_found_or_denied(user: dict, table: str, key: str, value) -> HTTPException:
    """Same 404 either way; a record outside the caller's scope is logged as a security event."""
    with owner_tx() as tx:
        exists = tx.one(f"SELECT operator_id FROM {table} WHERE {key} = %(v)s", {"v": value})
        if exists:
            tx.run("""INSERT INTO security_events(user_id, event_type, detail) VALUES (%(u)s, 'cross_tenant_access_denied', %(d)s)""",
                   {"u": user["user_id"], "d": {"table": table, "id": str(value), "path_operator": str(exists["operator_id"])}})
            tx.audit(user["email"], "security.cross_tenant_denied", table, value, {})
    return HTTPException(404, "not found")


class Login(BaseModel):
    email: str
    password: str


LOCKOUT_FAILURES = 5
LOCKOUT_MINUTES = 15


@app.post("/api/auth/login")
def login(body: Login):
    email = body.email.strip().lower()
    with owner_tx() as tx:
        if "@" not in email:
            # A username is the part of the email before the @, when exactly one account matches.
            matches = tx.all("SELECT email FROM users WHERE split_part(email, '@', 1) = %(u)s", {"u": email})
            if len(matches) == 1:
                email = matches[0]["email"]
        recent = tx.val("""SELECT count(*) FROM security_events WHERE event_type = 'login_failed'
                           AND detail->>'email' = %(e)s AND created_at > now() - make_interval(mins => %(m)s)""",
                        {"e": email, "m": LOCKOUT_MINUTES})
        if recent >= LOCKOUT_FAILURES:
            tx.run("INSERT INTO security_events(event_type, detail) VALUES ('login_locked', %(d)s)", {"d": {"email": email}})
            locked = True
        else:
            locked = False
            u = tx.one("SELECT user_id, password_hash, is_active FROM users WHERE email = %(e)s", {"e": email})
            ok = bool(u and u["is_active"] and verify_password(body.password, u["password_hash"]))
            if not ok:
                tx.run("INSERT INTO security_events(event_type, detail) VALUES ('login_failed', %(d)s)", {"d": {"email": email}})
    # Raise only after the transaction commits, so the security event is kept.
    if locked:
        raise HTTPException(429, f"too many failed sign-ins; try again in {LOCKOUT_MINUTES} minutes")
    if not ok:
        raise HTTPException(401, "invalid username or password")
    return {"token": issue_token(str(u["user_id"]))}


@app.get("/api/me")
def me(user: dict = Depends(current_user)):
    with scoped(user) as tx:
        ops = tx.all("SELECT operator_id, company_name, region_zone, compliance_tier FROM operators ORDER BY company_name")
    return {k: user[k] for k in ("user_id", "email", "full_name", "role")} | {
        "permissions": sorted(user["permissions"]), "operators": ops}


@app.get("/api/system")
def system_info():
    return {"version": app.version, "env": settings.env, "status_label": "prototype",
            "data": "synthetic only" if settings.env != "production" else "operator data",
            "control_actions_enabled": settings.control_actions_enabled,
            "statement": "PAF-CPS recommends and records. It has no path to send commands to equipment."}


# ------------------------------------------------------------ registry
@app.get("/api/operators")
def operators(user: dict = Depends(current_user)):
    with scoped(user) as tx:
        return tx.all("""SELECT o.*, (SELECT count(*) FROM grid_assets a WHERE a.operator_id = o.operator_id) assets
                         FROM operators o ORDER BY company_name""")


class OperatorIn(BaseModel):
    company_name: str = Field(min_length=2, max_length=255)
    region_zone: str | None = None
    compliance_tier: str | None = None
    enroll_in_federation: bool = False
    agreement_ref: str | None = None


@app.post("/api/operators", status_code=201)
def create_operator(body: OperatorIn, user: dict = Depends(current_user)):
    need(user, "users")
    if body.enroll_in_federation and not body.agreement_ref:
        raise HTTPException(422, "enrolling in federation needs a data-use agreement reference")
    with owner_tx() as tx:
        if tx.one("SELECT 1 FROM operators WHERE company_name = %(n)s", {"n": body.company_name}):
            raise HTTPException(409, "an operator with that name exists")
        op = tx.one("""INSERT INTO operators(company_name, region_zone, compliance_tier) VALUES (%(n)s, %(r)s, %(c)s)
                       RETURNING operator_id""", {"n": body.company_name, "r": body.region_zone, "c": body.compliance_tier})
        tx.run("INSERT INTO operator_memberships(user_id, operator_id) VALUES (%(u)s, %(o)s)",
               {"u": user["user_id"], "o": op["operator_id"]})
        if body.enroll_in_federation:
            tx.run("""INSERT INTO federated_participants(operator_id, credential_fingerprint, agreement_ref)
                      VALUES (%(o)s, %(f)s, %(a)s)""",
                   {"o": op["operator_id"], "f": federation.fingerprint(op["operator_id"]), "a": body.agreement_ref})
        tx.audit(user["email"], "operator.registered", "operator", op["operator_id"], body.model_dump(), op["operator_id"])
    return {"operator_id": str(op["operator_id"])}


@app.get("/api/assets")
def assets(user: dict = Depends(current_user)):
    with scoped(user) as tx:
        return tx.all("""SELECT a.*, o.company_name,
                           (SELECT max(observed_at) FROM telemetry_inbound_logs t WHERE t.asset_id = a.asset_id) last_reading,
                           (SELECT count(*) FROM anomalies_detected x WHERE x.asset_id = a.asset_id AND x.human_review_status = 'PENDING'
                              AND x.severity IN ('high','critical')) open_high
                         FROM grid_assets a JOIN operators o USING (operator_id) ORDER BY o.company_name, a.asset_name""")


class AssetIn(BaseModel):
    operator_id: UUID
    asset_name: str = Field(min_length=1, max_length=120)
    asset_type: Literal["BESS_INVERTER", "SCADA_GATEWAY", "SUBSTATION_RTU"]
    rated_power_kw: float | None = None
    capacity_mwh: float | None = None
    scada_protocol: str | None = None
    firmware_version: str | None = None


@app.post("/api/assets", status_code=201)
def create_asset(body: AssetIn, user: dict = Depends(current_user)):
    need(user, "assets")
    if body.operator_id not in user["operator_ids"]:
        raise not_found_or_denied(user, "operators", "operator_id", body.operator_id)
    with scoped(user) as tx:
        row = tx.one("""INSERT INTO grid_assets(operator_id, asset_name, asset_type, rated_power_kw, capacity_mwh, scada_protocol, firmware_version)
                        VALUES (%(operator_id)s, %(asset_name)s, %(asset_type)s, %(rated_power_kw)s, %(capacity_mwh)s, %(scada_protocol)s, %(firmware_version)s)
                        RETURNING asset_id""", body.model_dump())
        tx.audit(user["email"], "asset.registered", "asset", row["asset_id"], body.model_dump(mode="json"), body.operator_id)
        return row


@app.get("/api/assets/{asset_id}/telemetry")
def telemetry(asset_id: UUID, start: datetime | None = None, end: datetime | None = None,
              user: dict = Depends(current_user)):
    with scoped(user) as tx:
        a = tx.one("SELECT * FROM grid_assets WHERE asset_id = %(a)s", {"a": asset_id})
        if a is None:
            raise not_found_or_denied(user, "grid_assets", "asset_id", asset_id)
        if end is None:
            end = tx.val("SELECT max(observed_at) FROM telemetry_inbound_logs WHERE asset_id = %(a)s", {"a": asset_id})
        if end is None:
            return {"asset": a, "rows": []}
        start = start or end - timedelta(hours=6)
        rows = tx.all("""SELECT observed_at, power_kw, temperature_c, state_of_charge_pct, voltage_v, network_packet_count,
                                unauthorized_api_attempts, command_count, data_quality_flags
                         FROM telemetry_inbound_logs WHERE asset_id = %(a)s AND observed_at BETWEEN %(s)s AND %(e)s
                         ORDER BY observed_at""", {"a": asset_id, "s": start, "e": end})
        return {"asset": a, "rows": rows}


# ------------------------------------------------------------ ingestion
@app.post("/api/operators/{operator_id}/imports", status_code=201)
async def upload(operator_id: UUID, file: UploadFile = File(...), kind: Literal["telemetry", "labels"] = "telemetry",
                 user: dict = Depends(current_user)):
    need(user, "import")
    if operator_id not in user["operator_ids"]:
        raise not_found_or_denied(user, "operators", "operator_id", operator_id)
    content = await file.read()
    if len(content) > 50 * 1024 * 1024:
        raise HTTPException(413, "file larger than 50 MB")
    try:
        with scoped(user) as tx:
            if kind == "labels":
                return import_labels(tx, operator_id, user["email"], file.filename or "labels.csv", content)
            return import_telemetry(tx, operator_id, user["user_id"], user["email"], file.filename or "upload.csv", content)
    except (ImportError_, ValueError, KeyError) as exc:
        raise HTTPException(422, f"import rejected: {exc}") from exc


class Reading(BaseModel):
    asset_name: str
    observed_at: datetime
    voltage_v: float | None = None
    current_a: float | None = None
    power_kw: float | None = None
    temperature_c: float | None = None
    state_of_charge_pct: float | None = None
    network_packet_count: int | None = None
    unauthorized_api_attempts: int | None = 0
    command_count: int | None = 0
    latency_ms: int | None = None
    system_status_code: str | None = None


@app.post("/api/operators/{operator_id}/readings", status_code=201)
def manual_entry(operator_id: UUID, readings: list[Reading], user: dict = Depends(current_user)):
    """Manual entry: same validation and detection path as a file import."""
    need(user, "import")
    if operator_id not in user["operator_ids"]:
        raise not_found_or_denied(user, "operators", "operator_id", operator_id)
    buf = io.StringIO()
    w = csv.DictWriter(buf, fieldnames=list(Reading.model_fields))
    w.writeheader()
    for r in readings:
        w.writerow(r.model_dump(mode="json"))
    with scoped(user) as tx:
        return import_telemetry(tx, operator_id, user["user_id"], user["email"], "manual-entry.csv", buf.getvalue().encode())


@app.get("/api/imports")
def imports(user: dict = Depends(current_user)):
    with scoped(user) as tx:
        return tx.all("""SELECT r.*, o.company_name, u.full_name created_by_name,
                           (SELECT count(*) FROM data_quality_issues d WHERE d.ingestion_run_id = r.run_id) dq_issues,
                           (SELECT count(*) FROM anomalies_detected a WHERE a.ingestion_run_id = r.run_id) anomalies
                         FROM ingestion_runs r JOIN operators o USING (operator_id) LEFT JOIN users u ON u.user_id = r.created_by
                         ORDER BY r.created_at DESC""")


@app.get("/api/data-quality")
def dq(user: dict = Depends(current_user)):
    with scoped(user) as tx:
        return tx.all("""SELECT d.*, a.asset_name, o.company_name FROM data_quality_issues d
                         LEFT JOIN grid_assets a USING (asset_id) JOIN operators o ON o.operator_id = d.operator_id
                         ORDER BY d.observed_at DESC NULLS LAST LIMIT 200""")


# ------------------------------------------------------------ anomalies
@app.get("/api/anomalies")
def anomalies(severity: str | None = None, status: str | None = None, user: dict = Depends(current_user)):
    with scoped(user) as tx:
        return tx.all("""SELECT x.anomaly_id, x.operator_id, o.company_name, x.asset_id, a.asset_name, x.anomaly_class, x.anomaly_type,
                                x.severity, x.confidence_score, x.uncertainty, x.window_start, x.window_end, x.human_review_status,
                                x.case_id, x.model_score
                         FROM anomalies_detected x JOIN grid_assets a USING (asset_id) JOIN operators o ON o.operator_id = x.operator_id
                         WHERE (%(s)s::text IS NULL OR x.severity = %(s)s) AND (%(st)s::text IS NULL OR x.human_review_status = %(st)s)
                         ORDER BY CASE x.severity WHEN 'critical' THEN 0 WHEN 'high' THEN 1 WHEN 'medium' THEN 2 ELSE 3 END,
                                  x.window_start DESC""", {"s": severity, "st": status})


@app.get("/api/anomalies/{anomaly_id}")
def anomaly(anomaly_id: UUID, user: dict = Depends(current_user)):
    with scoped(user) as tx:
        a = tx.one("""SELECT x.*, g.asset_name, g.asset_type, g.rated_power_kw, o.company_name, m.model_version
                      FROM anomalies_detected x JOIN grid_assets g USING (asset_id) JOIN operators o ON o.operator_id = x.operator_id
                      LEFT JOIN model_registry m ON m.model_id = x.model_id WHERE x.anomaly_id = %(a)s""", {"a": anomaly_id})
        if a is None:
            raise not_found_or_denied(user, "anomalies_detected", "anomaly_id", anomaly_id)
        a["simulations"] = tx.all("""SELECT s.simulation_id, s.simulation_result, s.is_safe_to_recommend, s.violated_constraints,
                                            s.mitigation_action, s.simulator_version, s.assumptions_json, s.initial_state, s.trajectory,
                                            m.code, m.description
                                     FROM digital_twin_sims s LEFT JOIN mitigation_catalog m USING (mitigation_id)
                                     WHERE anomaly_id = %(a)s
                                     ORDER BY s.is_safe_to_recommend DESC, s.simulation_result, m.code""", {"a": anomaly_id})
        a["telemetry"] = tx.all("""SELECT observed_at, power_kw, temperature_c, state_of_charge_pct, voltage_v, unauthorized_api_attempts,
                                          command_count, network_packet_count
                                   FROM telemetry_inbound_logs WHERE asset_id = %(as)s
                                   AND observed_at BETWEEN %(s)s - interval '45 minutes' AND %(e)s + interval '45 minutes'
                                   ORDER BY observed_at""", {"as": a["asset_id"], "s": a["window_start"], "e": a["window_end"]})
        return a


class Review(BaseModel):
    decision: Literal["CONFIRMED", "DISMISSED"]
    rationale: str = Field(min_length=3)


@app.post("/api/anomalies/{anomaly_id}/review")
def review(anomaly_id: UUID, body: Review, user: dict = Depends(current_user)):
    need(user, "review")
    try:
        with scoped(user) as tx:
            return wf.review_anomaly(tx, anomaly_id, body.decision, body.rationale, user)
    except LookupError:
        raise not_found_or_denied(user, "anomalies_detected", "anomaly_id", anomaly_id)
    except wf.WorkflowError as exc:
        raise HTTPException(409, str(exc)) from exc


# ------------------------------------------------------------------ cases
@app.get("/api/cases")
def list_cases(status: str | None = None, user: dict = Depends(current_user)):
    with scoped(user) as tx:
        return tx.all("""SELECT c.*, o.company_name, u.full_name assignee,
                           (SELECT count(*) FROM case_tasks t WHERE t.case_id = c.case_id AND t.status = 'open') open_tasks
                         FROM cases c JOIN operators o USING (operator_id) LEFT JOIN users u ON u.user_id = c.assigned_to
                         WHERE (%(s)s::text IS NULL OR c.status = %(s)s)
                         ORDER BY (c.status = 'closed'), CASE c.priority WHEN 'critical' THEN 0 WHEN 'high' THEN 1 ELSE 2 END, c.created_at DESC""",
                      {"s": status})


@app.get("/api/cases/{case_id}")
def get_case(case_id: UUID, user: dict = Depends(current_user)):
    with scoped(user) as tx:
        c = tx.one("""SELECT c.*, o.company_name, u.full_name assignee FROM cases c JOIN operators o USING (operator_id)
                      LEFT JOIN users u ON u.user_id = c.assigned_to WHERE case_id = %(c)s""", {"c": case_id})
        if c is None:
            raise not_found_or_denied(user, "cases", "case_id", case_id)
        c["anomalies"] = tx.all("""SELECT x.anomaly_id, x.anomaly_type, x.anomaly_class, x.severity, x.window_start, x.window_end,
                                          x.human_review_status, g.asset_name
                                   FROM anomalies_detected x JOIN grid_assets g USING (asset_id) WHERE case_id = %(c)s""", {"c": case_id})
        c["simulations"] = tx.all("""SELECT s.simulation_id, s.mitigation_action, s.simulation_result, s.is_safe_to_recommend,
                                            s.violated_constraints, m.code, m.description, s.assumptions_json->'summary' summary
                                     FROM digital_twin_sims s JOIN anomalies_detected x USING (anomaly_id)
                                     LEFT JOIN mitigation_catalog m USING (mitigation_id) WHERE x.case_id = %(c)s
                                     ORDER BY s.is_safe_to_recommend DESC, m.code""", {"c": case_id})
        c["events"] = tx.all("""SELECT e.*, u.full_name actor FROM case_events e LEFT JOIN users u ON u.user_id = e.actor_id
                                WHERE case_id = %(c)s ORDER BY event_id""", {"c": case_id})
        c["tasks"] = tx.all("""SELECT t.*, u.full_name assignee FROM case_tasks t LEFT JOIN users u ON u.user_id = t.assigned_to
                               WHERE case_id = %(c)s ORDER BY created_at""", {"c": case_id})
        c["actions"] = tx.all("SELECT * FROM action_records WHERE case_id = %(c)s ORDER BY performed_at", {"c": case_id})
        c["verifications"] = tx.all("""SELECT v.*, u.full_name checked_by_name FROM verification_checks v JOIN users u ON u.user_id = v.checked_by
                                       WHERE case_id = %(c)s ORDER BY checked_at""", {"c": case_id})
        c["packages"] = tx.all("SELECT * FROM evidence_packages WHERE case_id = %(c)s ORDER BY created_at DESC", {"c": case_id})
        c["members"] = tx.all("""SELECT u.user_id, u.full_name, u.role FROM operator_memberships m JOIN users u USING (user_id)
                                 WHERE m.operator_id = %(op)s AND u.is_active ORDER BY u.full_name""", {"op": c["operator_id"]})
        return c


def _case_call(user: dict, case_id: UUID, perm: str, fn, *args):
    need(user, perm)
    try:
        with scoped(user) as tx:
            return fn(tx, case_id, *args, user)
    except LookupError:
        raise not_found_or_denied(user, "cases", "case_id", case_id)
    except wf.WorkflowError as exc:
        raise HTTPException(409, str(exc)) from exc


class Assign(BaseModel):
    user_id: UUID


class TaskIn(BaseModel):
    title: str = Field(min_length=3)
    assigned_to: UUID | None = None


class Note(BaseModel):
    note: str = ""


class Decision(BaseModel):
    simulation_id: UUID
    decision: Literal["approve", "reject"]
    rationale: str = Field(min_length=3)


class ActionIn(BaseModel):
    description: str = Field(min_length=3)
    performed_by: str = Field(min_length=2)
    performed_at: datetime
    simulation_id: UUID | None = None


class VerifyIn(BaseModel):
    method: Literal["telemetry_followup", "manual"] = "telemetry_followup"
    note: str | None = None


class CloseIn(BaseModel):
    summary: str = Field(min_length=3)


class ReopenIn(BaseModel):
    reason: str = Field(min_length=3)


@app.post("/api/cases/{case_id}/assign")
def assign(case_id: UUID, body: Assign, user: dict = Depends(current_user)):
    return _case_call(user, case_id, "case_work", wf.assign, body.user_id)


@app.post("/api/cases/{case_id}/tasks", status_code=201)
def add_task(case_id: UUID, body: TaskIn, user: dict = Depends(current_user)):
    return _case_call(user, case_id, "case_work", wf.add_task, body.title, body.assigned_to)


@app.post("/api/tasks/{task_id}/complete")
def complete_task(task_id: UUID, user: dict = Depends(current_user)):
    need(user, "case_work")
    try:
        with scoped(user) as tx:
            return wf.complete_task(tx, task_id, user)
    except LookupError:
        raise not_found_or_denied(user, "case_tasks", "task_id", task_id)


@app.post("/api/cases/{case_id}/submit")
def submit(case_id: UUID, body: Note, user: dict = Depends(current_user)):
    return _case_call(user, case_id, "case_work", wf.submit_for_decision, body.note)


@app.post("/api/cases/{case_id}/decision")
def decision(case_id: UUID, body: Decision, user: dict = Depends(current_user)):
    return _case_call(user, case_id, "decide", wf.decide, body.simulation_id, body.decision, body.rationale)


@app.post("/api/cases/{case_id}/actions", status_code=201)
def action(case_id: UUID, body: ActionIn, user: dict = Depends(current_user)):
    return _case_call(user, case_id, "case_work", wf.record_action, body.description, body.performed_by,
                      body.performed_at, body.simulation_id)


@app.post("/api/cases/{case_id}/verify")
def verify(case_id: UUID, body: VerifyIn, user: dict = Depends(current_user)):
    need(user, "case_work")
    try:
        with scoped(user) as tx:
            return wf.verify(tx, case_id, user, body.method, body.note)
    except LookupError:
        raise not_found_or_denied(user, "cases", "case_id", case_id)
    except wf.WorkflowError as exc:
        raise HTTPException(409, str(exc)) from exc


@app.post("/api/cases/{case_id}/close")
def close(case_id: UUID, body: CloseIn, user: dict = Depends(current_user)):
    return _case_call(user, case_id, "close", wf.close, body.summary)


@app.post("/api/cases/{case_id}/reopen")
def reopen(case_id: UUID, body: ReopenIn, user: dict = Depends(current_user)):
    return _case_call(user, case_id, "case_work", wf.reopen, body.reason)


# ------------------------------------------------------------- evidence
@app.post("/api/cases/{case_id}/evidence-package", status_code=201)
def package(case_id: UUID, user: dict = Depends(current_user)):
    need(user, "evidence")
    try:
        with scoped(user) as tx:
            return evidence.build_package(tx, case_id, user)
    except LookupError:
        raise not_found_or_denied(user, "cases", "case_id", case_id)


@app.get("/api/evidence-packages/{package_id}/download")
def download(package_id: UUID, user: dict = Depends(current_user)):
    with scoped(user) as tx:
        p = tx.one("SELECT * FROM evidence_packages WHERE package_id = %(p)s", {"p": package_id})
    if p is None:
        raise not_found_or_denied(user, "evidence_packages", "package_id", package_id)
    return FileResponse(settings.object_store / p["storage_key"], media_type="application/zip",
                        filename=f"paf-cps-evidence-{p['case_id']}.zip")


@app.get("/api/audit")
def audit(limit: int = Query(100, le=1000), user: dict = Depends(current_user)):
    with scoped(user) as tx:
        return tx.all("SELECT * FROM evidence_audit_trail ORDER BY audit_id DESC LIMIT %(l)s", {"l": limit})


@app.get("/api/audit/verify")
def audit_verify(user: dict = Depends(current_user)):
    with scoped(user) as tx:
        r = tx.one("SELECT * FROM verify_audit_chain()")
    return {"entries_checked": r["entries"], "intact": r["first_bad"] is None, "first_bad_entry": r["first_bad"]}


# ------------------------------------------------------- rules + mitigations
@app.get("/api/rules")
def rules(user: dict = Depends(current_user)):
    with scoped(user) as tx:
        return tx.all("""SELECT e.*, d.decided_at approved_at, u.full_name approved_by, u.is_active approver_is_person
                         FROM safety_envelopes e
                         LEFT JOIN LATERAL (SELECT * FROM review_decisions r WHERE r.entity_id = e.envelope_id AND r.decision = 'approve'
                                            ORDER BY decided_at DESC LIMIT 1) d ON TRUE
                         LEFT JOIN users u ON u.user_id = d.decided_by
                         ORDER BY e.asset_type, e.rule_name, e.created_at DESC""")


class RuleIn(BaseModel):
    asset_type: str
    envelope_version: str
    rule_name: str
    rule_expression: str
    severity: Literal["low", "medium", "high", "critical"]
    description: str
    engineering_basis: str = Field(min_length=10)


@app.post("/api/rules", status_code=201)
def draft_rule(body: RuleIn, user: dict = Depends(current_user)):
    need(user, "rules_draft")
    try:
        validate(body.rule_expression)
    except RuleError as exc:
        raise HTTPException(422, f"invalid rule: {exc}") from exc
    with owner_tx() as tx:
        prev = tx.one("""SELECT envelope_id FROM safety_envelopes WHERE asset_type = %(t)s AND rule_name = %(n)s AND status = 'approved'""",
                      {"t": body.asset_type, "n": body.rule_name})
        row = tx.one("""INSERT INTO safety_envelopes(asset_type, envelope_version, rule_name, rule_expression, severity, description,
                          engineering_basis, status, supersedes_id)
                        VALUES (%(asset_type)s, %(envelope_version)s, %(rule_name)s, %(rule_expression)s, %(severity)s, %(description)s,
                          %(engineering_basis)s, 'draft', %(sup)s) RETURNING envelope_id""",
                     body.model_dump() | {"sup": prev["envelope_id"] if prev else None})
        tx.audit(user["email"], "rule.drafted", "safety_envelope", row["envelope_id"], body.model_dump())
        return row


class ApproveIn(BaseModel):
    rationale: str = Field(min_length=3)


@app.post("/api/rules/{envelope_id}/approve")
def approve_rule(envelope_id: UUID, body: ApproveIn, user: dict = Depends(current_user)):
    need(user, "rules_approve")
    with owner_tx() as tx:
        r = tx.one("SELECT * FROM safety_envelopes WHERE envelope_id = %(e)s FOR UPDATE", {"e": envelope_id})
        if r is None:
            raise HTTPException(404, "not found")
        if r["status"] == "retired":
            raise HTTPException(409, "retired rules cannot be approved")
        tx.run("""UPDATE safety_envelopes SET status = 'retired' WHERE asset_type = %(t)s AND rule_name = %(n)s
                  AND status = 'approved' AND envelope_id <> %(e)s""", {"t": r["asset_type"], "n": r["rule_name"], "e": envelope_id})
        tx.run("UPDATE safety_envelopes SET status = 'approved' WHERE envelope_id = %(e)s", {"e": envelope_id})
        tx.run("""INSERT INTO review_decisions(entity_type, entity_id, decision, rationale, decided_by)
                  VALUES ('safety_envelope', %(e)s, 'approve', %(r)s, %(u)s)""", {"e": envelope_id, "r": body.rationale, "u": user["user_id"]})
        tx.audit(user["email"], "rule.approved", "safety_envelope", envelope_id,
                 {"rule": r["rule_name"], "expression": r["rule_expression"], "rationale": body.rationale})
    return {"status": "approved"}


@app.get("/api/mitigations")
def mitigations(user: dict = Depends(current_user)):
    with scoped(user) as tx:
        return tx.all("SELECT * FROM mitigation_catalog ORDER BY asset_type, code")


# ------------------------------------------------------------- federation
@app.get("/api/models")
def models(user: dict = Depends(current_user)):
    with scoped(user) as tx:
        return tx.all("""SELECT model_id, model_version, model_type, artifact_sha256, feature_schema_version, metrics, validation_status,
                                is_active, parent_model_id, created_at, parameters->'weights' weights, parameters->'feature_names' feature_names
                         FROM model_registry ORDER BY created_at DESC""")


@app.get("/api/federation")
def federation_state(user: dict = Depends(current_user)):
    need(user, "read")
    with owner_tx() as tx:
        participants = tx.all("""SELECT p.participant_id, o.company_name, p.status, p.agreement_ref, p.enrolled_at,
                                   left(p.credential_fingerprint, 16) credential_fingerprint
                                 FROM federated_participants p JOIN operators o USING (operator_id) ORDER BY o.company_name""")
        rounds = tx.all("""SELECT r.*, b.model_version base_version, c.model_version candidate_version, c.validation_status candidate_status
                           FROM federated_rounds r JOIN model_registry b ON b.model_id = r.base_model_id
                           LEFT JOIN model_registry c ON c.model_id = r.candidate_model_id ORDER BY round_id DESC""")
        updates = tx.all("""SELECT u.round_id, o.company_name, u.n_samples, u.update_norm, u.clipped, u.status, u.reason, u.received_at
                            FROM federated_updates u JOIN federated_participants p USING (participant_id)
                            JOIN operators o USING (operator_id) ORDER BY u.round_id DESC, o.company_name""")
        promotions = tx.all("""SELECT p.*, m.model_version, pm.model_version previous_version, u.full_name approved_by_name
                               FROM model_promotions p JOIN model_registry m ON m.model_id = p.model_id
                               LEFT JOIN model_registry pm ON pm.model_id = p.previous_model_id
                               JOIN users u ON u.user_id = p.approved_by ORDER BY p.created_at DESC""")
    return {"participants": participants, "rounds": rounds, "updates": updates, "promotions": promotions,
            "privacy_note": "Raw telemetry stays with each operator. In secure mode, participants clip their own update and add "
                            "pairwise masks that cancel in the sum, so the coordinator sees only the total; in screened mode it "
                            "sees each clipped update and can quarantine outliers individually."}


class RoundIn(BaseModel):
    simulate_faulty_participant: bool = False
    mode: Literal["screened", "secure"] = "screened"


@app.post("/api/federation/rounds", status_code=201)
def start_round(body: RoundIn, user: dict = Depends(current_user)):
    need(user, "federation")
    return federation.run_round(user["user_id"], user["email"], body.simulate_faulty_participant, body.mode)


@app.post("/api/models/{model_id}/promote")
def promote(model_id: UUID, body: ApproveIn, user: dict = Depends(current_user)):
    need(user, "models_promote")
    try:
        return federation.promote(model_id, user["user_id"], user["email"], body.rationale)
    except federation.GovernanceError as exc:
        raise HTTPException(409, str(exc)) from exc


@app.post("/api/models/{model_id}/reject")
def reject(model_id: UUID, body: ApproveIn, user: dict = Depends(current_user)):
    need(user, "models_promote")
    try:
        return federation.reject(model_id, user["user_id"], user["email"], body.rationale)
    except federation.GovernanceError as exc:
        raise HTTPException(409, str(exc)) from exc


@app.post("/api/models/{model_id}/rollback")
def rollback(model_id: UUID, body: ApproveIn, user: dict = Depends(current_user)):
    need(user, "models_promote")
    try:
        return federation.rollback(model_id, user["user_id"], user["email"], body.rationale)
    except federation.GovernanceError as exc:
        raise HTTPException(409, str(exc)) from exc


# ---------------------------------------------------- dashboard + reports
@app.get("/api/dashboard")
def dashboard(user: dict = Depends(current_user)):
    with scoped(user) as tx:
        out = {
            "open_cases": tx.all("""SELECT priority, count(*) n FROM cases WHERE status <> 'closed' GROUP BY priority"""),
            "cases_by_status": tx.all("SELECT status, count(*) n FROM cases GROUP BY status"),
            "anomalies_by_severity": tx.all("""SELECT severity, count(*) n, count(*) FILTER (WHERE human_review_status = 'PENDING') pending
                                               FROM anomalies_detected GROUP BY severity"""),
            "anomalies_by_class": tx.all("SELECT anomaly_class, count(*) n FROM anomalies_detected GROUP BY anomaly_class ORDER BY n DESC"),
            "recurring": tx.all("""SELECT g.asset_name, o.company_name, r->>'rule_name' rule_name, count(*) n
                                   FROM anomalies_detected x JOIN grid_assets g USING (asset_id) JOIN operators o ON o.operator_id = x.operator_id,
                                   jsonb_array_elements(x.rule_trace) r GROUP BY 1, 2, 3 ORDER BY n DESC, 1 LIMIT 10"""),
            "monitoring_gaps": tx.all("""SELECT g.asset_name, g.asset_type, o.company_name, max(t.observed_at) last_reading,
                                           (SELECT count(*) FROM data_quality_issues d WHERE d.asset_id = g.asset_id) dq_issues
                                         FROM grid_assets g JOIN operators o USING (operator_id)
                                         LEFT JOIN telemetry_inbound_logs t ON t.asset_id = g.asset_id
                                         GROUP BY g.asset_id, g.asset_name, g.asset_type, o.company_name
                                         HAVING max(t.observed_at) IS NULL OR (SELECT count(*) FROM data_quality_issues d WHERE d.asset_id = g.asset_id) > 0
                                         ORDER BY o.company_name, g.asset_name"""),
            "active_model": tx.one("SELECT model_version, metrics, created_at FROM model_registry WHERE is_active"),
            "unread_notifications": tx.val("SELECT count(*) FROM notifications WHERE user_id = %(u)s AND read_at IS NULL",
                                           {"u": user["user_id"]}),
            "alerts_with_rule_trace_pct": tx.val("""SELECT round(100.0 * count(*) FILTER (WHERE jsonb_array_length(rule_trace) > 0)
                                                    / nullif(count(*) FILTER (WHERE severity IN ('high','critical')), 0), 1)
                                                    FROM anomalies_detected WHERE severity IN ('high','critical')"""),
        }
        chain = tx.one("SELECT * FROM verify_audit_chain()")
        out["audit_chain"] = {"entries": chain["entries"], "intact": chain["first_bad"] is None}
        return out


@app.get("/api/reports/{kind}", response_class=PlainTextResponse)
def report(kind: Literal["cases", "anomalies", "monitoring-gaps"], user: dict = Depends(current_user)):
    with scoped(user) as tx:
        if kind == "cases":
            rows = tx.all("""SELECT o.company_name operator, c.title, c.priority, c.status, u.full_name assignee, c.created_at, c.closed_at,
                               c.reopen_count, (SELECT count(*) FROM action_records a WHERE a.case_id = c.case_id) actions,
                               (SELECT bool_or(passed) FROM verification_checks v WHERE v.case_id = c.case_id) verified
                             FROM cases c JOIN operators o USING (operator_id) LEFT JOIN users u ON u.user_id = c.assigned_to
                             ORDER BY c.created_at""")
        elif kind == "anomalies":
            rows = tx.all("""SELECT o.company_name operator, g.asset_name, x.anomaly_class, x.severity, x.confidence_score, x.uncertainty,
                               x.window_start, x.window_end, x.human_review_status, jsonb_array_length(x.rule_trace) rules_violated
                             FROM anomalies_detected x JOIN grid_assets g USING (asset_id) JOIN operators o ON o.operator_id = x.operator_id
                             ORDER BY x.window_start""")
        else:
            rows = tx.all("""SELECT o.company_name operator, g.asset_name, d.issue_type, d.observed_at, d.detail
                             FROM data_quality_issues d JOIN operators o ON o.operator_id = d.operator_id
                             LEFT JOIN grid_assets g ON g.asset_id = d.asset_id ORDER BY d.observed_at""")
    buf = io.StringIO()
    if rows:
        w = csv.DictWriter(buf, fieldnames=list(rows[0].keys()))
        w.writeheader()
        w.writerows(rows)
    return Response(buf.getvalue(), media_type="text/csv",
                    headers={"Content-Disposition": f"attachment; filename=paf-cps-{kind}-report.csv"})


# ------------------------------------------------------------- my work
@app.get("/api/my-work")
def my_work(user: dict = Depends(current_user)):
    with scoped(user) as tx:
        out = {
            "my_cases": tx.all("""SELECT c.case_id, c.title, c.priority, c.status, c.updated_at, o.company_name,
                                    (SELECT count(*) FROM case_tasks t WHERE t.case_id = c.case_id AND t.status = 'open') open_tasks
                                  FROM cases c JOIN operators o USING (operator_id)
                                  WHERE c.assigned_to = %(u)s AND c.status <> 'closed'
                                  ORDER BY CASE c.priority WHEN 'critical' THEN 0 WHEN 'high' THEN 1 ELSE 2 END, c.updated_at DESC""",
                               {"u": user["user_id"]}),
            "my_tasks": tx.all("""SELECT t.task_id, t.title, t.created_at, c.case_id, c.title case_title
                                  FROM case_tasks t JOIN cases c USING (case_id)
                                  WHERE t.assigned_to = %(u)s AND t.status = 'open' ORDER BY t.created_at""",
                               {"u": user["user_id"]}),
            "decisions_waiting": [],
            "unassigned_cases": [],
            "alerts_to_review": [],
            "actions_to_verify": [],
        }
        if "decide" in user["permissions"]:
            out["decisions_waiting"] = tx.all("""SELECT c.case_id, c.title, c.priority, c.updated_at, o.company_name, u.full_name assignee
                                                 FROM cases c JOIN operators o USING (operator_id) LEFT JOIN users u ON u.user_id = c.assigned_to
                                                 WHERE c.status = 'awaiting_decision' ORDER BY c.updated_at""")
        if "case_work" in user["permissions"]:
            out["unassigned_cases"] = tx.all("""SELECT c.case_id, c.title, c.priority, c.created_at, o.company_name
                                                FROM cases c JOIN operators o USING (operator_id)
                                                WHERE c.assigned_to IS NULL AND c.status <> 'closed'
                                                ORDER BY CASE c.priority WHEN 'critical' THEN 0 WHEN 'high' THEN 1 ELSE 2 END, c.created_at""")
            out["actions_to_verify"] = tx.all("""SELECT c.case_id, c.title, c.priority, o.company_name,
                                                   (SELECT max(performed_at) FROM action_records a WHERE a.case_id = c.case_id) performed_at
                                                 FROM cases c JOIN operators o USING (operator_id)
                                                 WHERE c.status = 'action_recorded' AND (c.assigned_to = %(u)s OR c.assigned_to IS NULL)
                                                 AND NOT EXISTS (SELECT 1 FROM verification_checks v WHERE v.case_id = c.case_id AND v.passed
                                                                 AND v.checked_at > (SELECT max(recorded_at) FROM action_records a WHERE a.case_id = c.case_id))""",
                                              {"u": user["user_id"]})
        if "review" in user["permissions"]:
            out["alerts_to_review"] = tx.all("""SELECT x.anomaly_id, x.anomaly_type, x.severity, x.window_start, g.asset_name, o.company_name
                                                FROM anomalies_detected x JOIN grid_assets g USING (asset_id) JOIN operators o ON o.operator_id = x.operator_id
                                                WHERE x.human_review_status = 'PENDING' AND x.severity IN ('critical','high','medium')
                                                ORDER BY CASE x.severity WHEN 'critical' THEN 0 WHEN 'high' THEN 1 ELSE 2 END, x.window_start""")
        out["total"] = sum(len(v) for v in out.values() if isinstance(v, list))
        return out


# ---------------------------------------------------------- validation
VALIDATION_FILE = settings.data_dir.parent / "docs" / "validation" / "validation-results.json"


@app.get("/api/validation")
def validation_report(user: dict = Depends(current_user)):
    need(user, "read")
    import json as _json
    if not VALIDATION_FILE.exists():
        return {"report": None}
    data = _json.loads(VALIDATION_FILE.read_text())
    data["event_detection"].pop("per_event", None)
    for c in data["event_detection"]["twin"].get("checks", []):
        c.pop("results", None)
    return {"report": data}


@app.post("/api/validation/lab-check")
def validation_lab_check(user: dict = Depends(current_user)):
    """Run the held-out benchmark through live detection with the current rules and active model.
    Everything it writes is rolled back; real operator data is untouched."""
    need(user, "users")
    from . import benchmark, model as mdl
    from .validate import event_detection
    with owner_tx() as tx:
        res = event_detection(tx)
        active = tx.one("SELECT model_version, parameters FROM model_registry WHERE is_active")
        approved = tx.val("SELECT count(*) FROM safety_envelopes WHERE status = 'approved'")
        tx.conn.rollback()
    Xte, yte = benchmark.load()["test"]
    res.pop("per_event", None)
    for c in res["twin"].get("checks", []):
        c.pop("results", None)
    with owner_tx() as tx:
        tx.audit(user["email"], "validation.lab_check", "validation", "benchmark-test",
                 {"high_plus": res["threshold_high_plus"], "model": active["model_version"], "approved_rules": approved})
    return {"ran_at": datetime.now(timezone.utc).isoformat(), "active_model": active["model_version"],
            "approved_rules": approved, "model_benchmark": mdl.evaluate(active["parameters"], Xte, yte), "event_detection": res}


# ---------------------------------------------------------------- guide
@app.get("/api/guide", response_class=PlainTextResponse)
def guide(user: dict = Depends(current_user)):
    path = settings.data_dir.parent / "docs" / "user-guide.md"
    return PlainTextResponse(path.read_text() if path.exists() else "# Guide\n\nThe user guide is not installed.",
                             media_type="text/markdown")


@app.get("/api/notifications")
def notifications(user: dict = Depends(current_user)):
    with scoped(user) as tx:
        return tx.all("""SELECT * FROM notifications WHERE user_id = %(u)s ORDER BY created_at DESC LIMIT 50""", {"u": user["user_id"]})


@app.post("/api/notifications/read-all")
def read_all(user: dict = Depends(current_user)):
    with scoped(user) as tx:
        tx.run("UPDATE notifications SET read_at = now() WHERE user_id = %(u)s AND read_at IS NULL", {"u": user["user_id"]})
    return {"ok": True}


@app.get("/api/users")
def users(user: dict = Depends(current_user)):
    need(user, "users")
    with owner_tx() as tx:
        return tx.all("""SELECT u.user_id, u.email, u.full_name, u.role, u.is_active,
                           array_agg(o.company_name ORDER BY o.company_name) FILTER (WHERE o.company_name IS NOT NULL) operators
                         FROM users u LEFT JOIN operator_memberships m USING (user_id) LEFT JOIN operators o USING (operator_id)
                         GROUP BY u.user_id ORDER BY u.role, u.email""")


class UserIn(BaseModel):
    email: str = Field(min_length=5, max_length=255)
    full_name: str = Field(min_length=2, max_length=150)
    role: Literal["admin", "analyst", "engineer", "approver", "tester"]
    operator_ids: list[UUID] = []
    temporary_password: str


class UserPatch(BaseModel):
    role: Literal["admin", "analyst", "engineer", "approver", "tester"] | None = None
    is_active: bool | None = None
    operator_ids: list[UUID] | None = None


def _set_memberships(tx, user_id, operator_ids):
    tx.run("DELETE FROM operator_memberships WHERE user_id = %(u)s", {"u": user_id})
    for op in operator_ids:
        tx.run("INSERT INTO operator_memberships(user_id, operator_id) VALUES (%(u)s, %(o)s)", {"u": user_id, "o": op})


@app.post("/api/users", status_code=201)
def create_user(body: UserIn, user: dict = Depends(current_user)):
    need(user, "users")
    problem = check_password_policy(body.temporary_password)
    if problem:
        raise HTTPException(422, problem)
    with owner_tx() as tx:
        if tx.one("SELECT 1 FROM users WHERE email = %(e)s", {"e": body.email.lower()}):
            raise HTTPException(409, "an account with that email exists")
        known = {r["operator_id"] for r in tx.all("SELECT operator_id FROM operators")}
        if any(o not in known for o in body.operator_ids):
            raise HTTPException(422, "unknown operator")
        row = tx.one("""INSERT INTO users(email, full_name, password_hash, role) VALUES (%(e)s, %(n)s, %(p)s, %(r)s)
                        RETURNING user_id""", {"e": body.email.lower(), "n": body.full_name,
                                               "p": hash_password(body.temporary_password), "r": body.role})
        _set_memberships(tx, row["user_id"], body.operator_ids)
        tx.audit(user["email"], "user.created", "user", row["user_id"],
                 {"email": body.email.lower(), "role": body.role, "operators": [str(o) for o in body.operator_ids]})
    return {"user_id": str(row["user_id"])}


@app.patch("/api/users/{user_id}")
def update_user(user_id: UUID, body: UserPatch, user: dict = Depends(current_user)):
    need(user, "users")
    if str(user_id) == str(user["user_id"]) and (body.is_active is False or (body.role and body.role != "admin")):
        raise HTTPException(409, "you cannot deactivate or demote your own account")
    with owner_tx() as tx:
        target = tx.one("SELECT * FROM users WHERE user_id = %(u)s", {"u": user_id})
        if not target:
            raise HTTPException(404, "not found")
        if body.role is not None:
            tx.run("UPDATE users SET role = %(r)s WHERE user_id = %(u)s", {"r": body.role, "u": user_id})
        if body.is_active is not None:
            tx.run("UPDATE users SET is_active = %(a)s WHERE user_id = %(u)s", {"a": body.is_active, "u": user_id})
        if body.operator_ids is not None:
            _set_memberships(tx, user_id, body.operator_ids)
        tx.audit(user["email"], "user.updated", "user", user_id, body.model_dump(mode="json", exclude_none=True))
    return {"ok": True}


class PasswordIn(BaseModel):
    current_password: str
    new_password: str


@app.post("/api/me/password")
def change_password(body: PasswordIn, user: dict = Depends(current_user)):
    if settings.env != "production" and user["role"] != "admin" and user["email"].endswith("@paf-cps.demo"):
        # Demo sign-ins are shared with invited testers; one person must not lock the others out.
        raise HTTPException(403, "demo sign-ins are shared, so their password can only be changed by the project owner")
    problem = check_password_policy(body.new_password)
    if problem:
        raise HTTPException(422, problem)
    with owner_tx() as tx:
        row = tx.one("SELECT password_hash FROM users WHERE user_id = %(u)s", {"u": user["user_id"]})
        ok = verify_password(body.current_password, row["password_hash"])
        if ok:
            tx.run("UPDATE users SET password_hash = %(p)s WHERE user_id = %(u)s",
                   {"p": hash_password(body.new_password), "u": user["user_id"]})
            tx.audit(user["email"], "user.password_changed", "user", user["user_id"], {})
    if not ok:
        raise HTTPException(403, "current password is wrong")
    return {"ok": True}


@app.get("/api/security-events")
def security_events(user: dict = Depends(current_user)):
    need(user, "users")
    with owner_tx() as tx:
        return tx.all("""SELECT s.*, u.email FROM security_events s LEFT JOIN users u USING (user_id)
                         ORDER BY created_at DESC LIMIT 100""")


# --------------------------------------------------------- static frontend
if settings.frontend_dist.exists():
    app.mount("/assets", StaticFiles(directory=settings.frontend_dist / "assets"), name="assets")

    @app.get("/{path:path}", include_in_schema=False)
    def spa(path: str):
        target = settings.frontend_dist / path
        if path and target.is_file():
            return FileResponse(target)
        return FileResponse(settings.frontend_dist / "index.html")
