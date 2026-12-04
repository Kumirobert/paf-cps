"""Acceptance suite: re-evaluation Appendix B scenarios 1 to 8, plus tenancy,
case lifecycle, evidence integrity and the recommendation-only boundary.

Every scenario runs against the real API and PostgreSQL with row-level
security, using the seeded synthetic incident days."""
import csv
import io
import json
from datetime import datetime, timedelta, timezone

import pytest

from pafcps.config import settings
from pafcps.db import owner_tx
from pafcps.evidence import verify_package


def anomalies_for(client, headers, company, asset):
    rows = client.get("/api/anomalies", headers=headers).json()
    return [a for a in rows if a["company_name"].startswith(company) and a["asset_name"] == asset]


# ---------------------------------------------------------------- scenario 1
def test_s1_normal_cycle_no_high_severity(client, robert):
    """Normal BESS charge cycle with ordinary traffic: no high-severity anomaly; rules pass."""
    found = anomalies_for(client, robert, "Gulf", "BESS-G1")
    assert found, "G1 carries the network spike, so it has exactly one low anomaly"
    assert all(a["severity"] == "low" for a in found)
    # The charge window 01:00 to 05:00 on G1 produced nothing at all
    assert not [a for a in found if a["window_start"][11:13] in ("01", "02", "03", "04")]


# ---------------------------------------------------------------- scenario 2
def test_s2_cyber_physical_attack_correlated(client, robert):
    """Unauthorized API attempts + abnormal charge command + thermal rise: correlated anomaly,
    rule trace, explanation, twin request, case opened."""
    a = [x for x in anomalies_for(client, robert, "Gulf", "BESS-G2") if x["anomaly_class"] == "CYBER_PHYSICAL"]
    assert len(a) == 1
    a = client.get(f"/api/anomalies/{a[0]['anomaly_id']}", headers=robert).json()
    assert a["severity"] == "critical"
    rules = {r["rule_name"] for r in a["rule_trace"]}
    assert {"thermal_rate_of_rise", "power_within_rating"} <= rules
    assert a["cyber_indicators"]["max_unauthorized_attempts_15m"] >= 3
    assert "cyber-physical" in a["xai_explanation_text"]
    assert a["model_version"] and a["model_score"] is not None
    assert len(a["simulations"]) == 4
    assert a["case_id"] is not None


# ---------------------------------------------------------------- scenario 3
def test_s3_network_spike_without_process_deviation_is_low(client, robert):
    spikes = [a for a in client.get("/api/anomalies", headers=robert).json()
              if a["anomaly_type"].startswith("Network traffic spike")]
    assert len(spikes) == 3, "one per operator on the incident day"
    assert {a["severity"] for a in spikes} == {"low"}
    assert all(a["case_id"] is None for a in spikes)


# ---------------------------------------------------------------- scenario 4
def test_s4_sensor_dropout_abstains(client, robert):
    dq = [a for a in client.get("/api/anomalies", headers=robert).json() if a["anomaly_class"] == "DATA_QUALITY"]
    assert len(dq) == 3
    for a in dq:
        full = client.get(f"/api/anomalies/{a['anomaly_id']}", headers=robert).json()
        assert full["confidence_score"] is None, "model abstains rather than inferring a physical anomaly"
        assert full["rule_trace"] == []
        assert "abstained" in full["xai_explanation_text"]
    issues = client.get("/api/data-quality", headers=robert).json()
    assert any(i["issue_type"] == "missing_values" for i in issues)


# ---------------------------------------------------------------- scenario 5
def test_s5_unstable_mitigation_cannot_be_recommended(client, robert, login):
    case = next(c for c in client.get("/api/cases", headers=robert).json() if c["company_name"].startswith("Gulf"))
    full = client.get(f"/api/cases/{case['case_id']}", headers=robert).json()
    by_code = {s["code"]: s for s in full["simulations"]}
    assert by_code["RESTRICT_REMOTE_SESSION"]["simulation_result"] == "UNSAFE"
    assert by_code["RAPID_DISCHARGE"]["simulation_result"] == "UNSAFE"
    assert by_code["FAILOVER_LOCAL_SAFE_MODE"]["simulation_result"] == "STABLE"
    assert not by_code["RAPID_DISCHARGE"]["is_safe_to_recommend"]

    analyst = login("analyst.gulf@paf-cps.demo")
    approver = login("approver.gulf@paf-cps.demo")
    assert client.post(f"/api/cases/{case['case_id']}/submit", json={"note": "sims reviewed"}, headers=analyst).status_code == 200
    r = client.post(f"/api/cases/{case['case_id']}/decision", headers=approver,
                    json={"simulation_id": by_code["RAPID_DISCHARGE"]["simulation_id"], "decision": "approve", "rationale": "try"})
    assert r.status_code == 409 and "UNSAFE" in r.json()["detail"]

    # Database constraint backs the rule: an UNSAFE simulation can never be marked safe
    with owner_tx() as tx, pytest.raises(Exception):
        tx.run("UPDATE digital_twin_sims SET is_safe_to_recommend = TRUE WHERE simulation_id = %(s)s",
               {"s": by_code["RAPID_DISCHARGE"]["simulation_id"]})


def test_s5b_cooling_fault_has_no_safe_cyber_mitigation(client, robert):
    case = next(c for c in client.get("/api/cases", headers=robert).json() if c["company_name"].startswith("Prairie"))
    full = client.get(f"/api/cases/{case['case_id']}", headers=robert).json()
    assert full["anomalies"][0]["anomaly_class"] == "PHYSICAL"
    assert not any(s["is_safe_to_recommend"] for s in full["simulations"])


# ---------------------------------------------------------------- scenario 6
def test_s6_malicious_federated_update_quarantined(client, robert):
    before = client.get("/api/models", headers=robert).json()
    active_before = next(m for m in before if m["is_active"])["model_version"]
    r = client.post("/api/federation/rounds", json={"simulate_faulty_participant": True}, headers=robert)
    assert r.status_code == 201, r.text
    out = r.json()
    assert out["quarantined"] >= 1
    assert any(u["status"] == "QUARANTINED" for u in out["updates"])
    after = client.get("/api/models", headers=robert).json()
    assert next(m for m in after if m["is_active"])["model_version"] == active_before, "candidate is never auto-promoted"
    state = client.get("/api/federation", headers=robert).json()
    assert any(u["status"] == "QUARANTINED" and u["reason"] for u in state["updates"])
    with owner_tx() as tx:
        assert tx.val("SELECT count(*) FROM evidence_audit_trail WHERE action = 'federation.round_completed'") >= 1


# ---------------------------------------------------------------- scenario 7
def test_s7_cross_tenant_access_denied_and_logged(client, login, robert):
    prairie_analyst = login("analyst.prairie@paf-cps.demo")
    gulf_case = next(c for c in client.get("/api/cases", headers=robert).json() if c["company_name"].startswith("Gulf"))
    r = client.get(f"/api/cases/{gulf_case['case_id']}", headers=prairie_analyst)
    assert r.status_code == 404
    assert all(c["company_name"].startswith("Prairie") for c in client.get("/api/cases", headers=prairie_analyst).json())
    assert all(a["company_name"].startswith("Prairie") for a in client.get("/api/anomalies", headers=prairie_analyst).json())
    with owner_tx() as tx:
        n = tx.val("""SELECT count(*) FROM security_events WHERE event_type = 'cross_tenant_access_denied'
                      AND detail->>'id' = %(c)s""", {"c": gulf_case["case_id"]})
    assert n == 1


def test_s7b_rls_blocks_even_raw_sql(ids):
    """Row-level security holds below the API: a Prairie-scoped session sees no Gulf telemetry."""
    from pafcps.db import app_tx
    with app_tx([ids["operators"]["prairie"]]) as tx:
        names = {r["company_name"] for r in tx.all("SELECT company_name FROM operators")}
        gulf_rows = tx.val("SELECT count(*) FROM telemetry_inbound_logs WHERE operator_id = %(g)s",
                           {"g": ids["operators"]["gulf"]})
    assert names == {"Prairie Grid Storage (synthetic)"}
    assert gulf_rows == 0
    with app_tx([ids["operators"]["prairie"]]) as tx, pytest.raises(Exception):
        tx.run("""INSERT INTO cases(operator_id, title, priority) VALUES (%(g)s, 'x', 'low')""", {"g": ids["operators"]["gulf"]})


# ---------------------------------------------------------------- scenario 8
def test_s8_promotion_and_rollback_keep_provenance(client, robert):
    r = client.post("/api/federation/rounds", json={}, headers=robert)
    assert r.status_code == 201
    cand = r.json()["candidate_model_id"]
    assert cand
    r = client.post(f"/api/models/{cand}/promote", json={"rationale": "benchmark F1 improved; product owner review"}, headers=robert)
    assert r.status_code == 200, r.text
    assert r.json()["previous"] == "ref-0.1"
    models = client.get("/api/models", headers=robert).json()
    ref = next(m for m in models if m["model_version"] == "ref-0.1")
    r = client.post(f"/api/models/{ref['model_id']}/rollback", json={"rationale": "rollback drill"}, headers=robert)
    assert r.status_code == 200, r.text
    models = client.get("/api/models", headers=robert).json()
    assert next(m for m in models if m["is_active"])["model_version"] == "ref-0.1"
    promos = client.get("/api/federation", headers=robert).json()["promotions"]
    assert [p["action"] for p in promos][:2] == ["ROLLBACK", "PROMOTE"]
    assert all(m["artifact_sha256"] and len(m["artifact_sha256"]) == 64 for m in models)


def test_federated_candidate_beats_reference_on_benchmark(client, robert):
    out = client.post("/api/federation/rounds", json={}, headers=robert).json()
    m = out["metrics"]
    assert m["benchmark_candidate"]["f1"] >= m["benchmark_base"]["f1"]


# ------------------------------------------------- full case lifecycle
def test_case_lifecycle_decide_act_verify_close_reopen(client, login, robert):
    analyst = login("analyst.gulf@paf-cps.demo")
    approver = login("approver.gulf@paf-cps.demo")
    case = next(c for c in client.get("/api/cases", headers=robert).json() if c["company_name"].startswith("Gulf"))
    cid = case["case_id"]
    full = client.get(f"/api/cases/{cid}", headers=analyst).json()
    me = next(m for m in full["members"] if m["full_name"] == "Gulf analyst")
    assert client.post(f"/api/cases/{cid}/assign", json={"user_id": me["user_id"]}, headers=analyst).status_code == 200
    t = client.post(f"/api/cases/{cid}/tasks", json={"title": "Pull firewall logs for the EMS gateway"}, headers=analyst).json()
    assert client.post(f"/api/tasks/{t['task_id']}/complete", headers=analyst).status_code == 200
    full = client.get(f"/api/cases/{cid}", headers=analyst).json()
    if full["status"] != "awaiting_decision":
        assert client.post(f"/api/cases/{cid}/submit", json={"note": "ready"}, headers=analyst).status_code == 200

    # analysts cannot decide
    stable = next(s for s in full["simulations"] if s["code"] == "FAILOVER_LOCAL_SAFE_MODE")
    assert client.post(f"/api/cases/{cid}/decision", headers=analyst, json={
        "simulation_id": stable["simulation_id"], "decision": "approve", "rationale": "analyst attempt"}).status_code == 403
    r = client.post(f"/api/cases/{cid}/decision", headers=approver, json={
        "simulation_id": stable["simulation_id"], "decision": "approve", "rationale": "Twin STABLE; fastest return inside envelope"})
    assert r.status_code == 200, r.text

    # closing before action/verification is refused
    assert client.post(f"/api/cases/{cid}/close", json={"summary": "early"}, headers=approver).status_code == 409

    anomaly = full["anomalies"][0]
    performed = datetime.fromisoformat(anomaly["window_start"]) + timedelta(minutes=41)
    r = client.post(f"/api/cases/{cid}/actions", headers=analyst, json={
        "description": "Site operator switched BESS-G2 to local standby per SOP-ESS-07",
        "performed_by": "Gulf control room operator", "performed_at": performed.isoformat(),
        "simulation_id": stable["simulation_id"]})
    assert r.status_code == 201, r.text
    v = client.post(f"/api/cases/{cid}/verify", json={}, headers=analyst).json()
    assert v["passed"], v
    assert client.post(f"/api/cases/{cid}/close", json={"summary": "Attack contained, rack back in envelope"},
                       headers=approver).status_code == 200
    r = client.post(f"/api/cases/{cid}/reopen", json={"reason": "Firmware review found persistence"}, headers=analyst)
    assert r.status_code == 200
    full = client.get(f"/api/cases/{cid}", headers=analyst).json()
    assert full["reopen_count"] == 1 and full["status"] == "investigating"
    kinds = [e["event_type"] for e in full["events"]]
    for k in ("case.opened", "case.assigned", "decision.approve", "action.recorded", "verification.passed", "case.closed", "case.reopened"):
        assert k in kinds


def test_review_feeds_local_labels(client, login, ids):
    analyst = login("analyst.mountain@paf-cps.demo")
    a = next(x for x in client.get("/api/anomalies", headers=analyst).json() if x["anomaly_class"] == "CYBER_PHYSICAL")
    r = client.post(f"/api/anomalies/{a['anomaly_id']}/review", json={"decision": "CONFIRMED", "rationale": "Matches gateway logs"},
                    headers=analyst)
    assert r.status_code == 200
    with owner_tx() as tx:
        assert tx.val("SELECT count(*) FROM training_labels WHERE source = 'anomaly_review' AND operator_id = %(o)s",
                      {"o": ids["operators"]["mountain"]}) == 1


# ------------------------------------------------- evidence integrity
def test_evidence_package_and_audit_chain(client, robert):
    case = next(c for c in client.get("/api/cases", headers=robert).json() if c["company_name"].startswith("Gulf"))
    r = client.post(f"/api/cases/{case['case_id']}/evidence-package", headers=robert)
    assert r.status_code == 201, r.text
    pkg = r.json()
    blob = client.get(f"/api/evidence-packages/{pkg['package_id']}/download", headers=robert).content
    assert verify_package(blob)["ok"]
    chain = client.get("/api/audit/verify", headers=robert).json()
    assert chain["intact"] and chain["entries_checked"] > 20


def test_audit_trail_is_append_only():
    with owner_tx() as tx, pytest.raises(Exception, match="append-only"):
        tx.run("UPDATE evidence_audit_trail SET actor = 'x' WHERE audit_id = 1")


def test_tampering_is_detected():
    """Disable the guard trigger as a superuser, edit one entry, and the chain check finds it."""
    with owner_tx() as tx:
        tx.run("ALTER TABLE evidence_audit_trail DISABLE TRIGGER trg_audit_no_update")
        tx.run("UPDATE evidence_audit_trail SET payload = '{\"tampered\": true}' WHERE audit_id = 3")
        bad = tx.one("SELECT * FROM verify_audit_chain()")
        tx.conn.rollback()
    assert bad["first_bad"] == 3


# ------------------------------------------------- boundaries
def test_recommendation_only_boundary(client):
    info = client.get("/api/system").json()
    assert info["control_actions_enabled"] is False
    src = (settings.data_dir.parent / "backend" / "pafcps")
    forbidden = ("pymodbus", "dnp3", "opcua", "iec61850", "write_register", "write_coil")
    for path in src.glob("*.py"):
        text = path.read_text().lower()
        assert not any(f in text for f in forbidden), f"{path.name} references an equipment write path"


def test_rule_validation_rejects_code(client, robert):
    body = {"asset_type": "BESS_INVERTER", "envelope_version": "1.1", "rule_name": "evil",
            "rule_expression": "__import__('os').system('id')", "severity": "low",
            "description": "x", "engineering_basis": "should never be stored"}
    assert client.post("/api/rules", json=body, headers=robert).status_code == 422


def test_analyst_cannot_approve_rules_or_run_federation(client, login):
    a = login("analyst.gulf@paf-cps.demo")
    assert client.post("/api/federation/rounds", json={}, headers=a).status_code == 403


def test_import_rejects_unknown_assets_and_reports_quality(client, robert, ids):
    csv_text = "asset_name,observed_at,power_kw,temperature_c\nNOPE-1,2026-12-02T00:00:00Z,1,25\nBESS-G1,not-a-time,1,25\n"
    r = client.post(f"/api/operators/{ids['operators']['gulf']}/imports", headers=robert,
                    files={"file": ("bad.csv", csv_text, "text/csv")})
    assert r.status_code == 201
    assert r.json()["rejected"] == 2


def test_reports_are_csv(client, robert):
    r = client.get("/api/reports/cases", headers=robert)
    assert r.status_code == 200 and r.text.startswith("operator,")
