"""My work, Validation and Guide endpoints."""
from pafcps.db import owner_tx


def test_my_work_shows_role_specific_queues(client, login):
    analyst = client.get("/api/my-work", headers=login("analyst.gulf@paf-cps.demo")).json()
    approver = client.get("/api/my-work", headers=login("approver.gulf@paf-cps.demo")).json()
    prairie = client.get("/api/my-work", headers=login("analyst.prairie@paf-cps.demo")).json()
    assert analyst["decisions_waiting"] == [], "analysts do not decide"
    assert all(a["company_name"].startswith("Gulf") for a in analyst["alerts_to_review"])
    assert all(c["company_name"].startswith("Prairie") for c in prairie["unassigned_cases"]), "scoped to own operator"
    assert isinstance(approver["decisions_waiting"], list)


def test_validation_lab_check_leaves_no_trace(client, robert, login):
    with owner_tx() as tx:
        before = tx.val("SELECT count(*) FROM anomalies_detected")
        ops_before = tx.val("SELECT count(*) FROM operators")
    r = client.post("/api/validation/lab-check", headers=robert)
    assert r.status_code == 200, r.text
    out = r.json()
    assert out["event_detection"]["events"] == 27
    assert out["event_detection"]["threshold_high_plus"]["true_positive_events"] >= 1
    with owner_tx() as tx:
        assert tx.val("SELECT count(*) FROM anomalies_detected") == before
        assert tx.val("SELECT count(*) FROM operators") == ops_before
        assert tx.val("SELECT count(*) FROM evidence_audit_trail WHERE action = 'validation.lab_check'") >= 1
        chain = tx.one("SELECT * FROM verify_audit_chain()")
    assert chain["first_bad"] is None
    assert client.post("/api/validation/lab-check", headers=login("analyst.gulf@paf-cps.demo")).status_code == 403


def test_validation_report_and_guide(client, robert):
    rep = client.get("/api/validation", headers=robert).json()["report"]
    assert rep is None or "event_detection" in rep
    g = client.get("/api/guide", headers=robert)
    assert g.status_code == 200 and g.text.startswith("# PAF-CPS user guide")
