"""M4 case workflow: assignment, tasks, decision on simulated options, human-recorded
actions, verification against follow-up telemetry, closure and reopening.

PAF-CPS records what people decided and did. It never performs an action."""
from __future__ import annotations

from datetime import datetime, timedelta

from .db import Tx
from .detection import approved_rules, notify_operator
from .features import enrich

VERIFY_SETTLE = timedelta(minutes=10)
VERIFY_WINDOW = timedelta(minutes=90)
VERIFY_TAIL = timedelta(minutes=15)
MIN_FOLLOWUP_READINGS = 30


class WorkflowError(ValueError):
    pass


def _case(tx: Tx, case_id) -> dict:
    c = tx.one("SELECT * FROM cases WHERE case_id = %(c)s FOR UPDATE", {"c": case_id})
    if c is None:
        raise LookupError("case")
    return c


def _event(tx: Tx, case: dict, actor_id, event_type: str, detail: dict) -> None:
    tx.run("""INSERT INTO case_events(operator_id, case_id, actor_id, event_type, detail)
              VALUES (%(op)s, %(c)s, %(a)s, %(t)s, %(d)s)""",
           {"op": case["operator_id"], "c": case["case_id"], "a": actor_id, "t": event_type, "d": detail})
    tx.run("UPDATE cases SET updated_at = now() WHERE case_id = %(c)s", {"c": case["case_id"]})


def _status(tx: Tx, case: dict, status: str) -> None:
    tx.run("UPDATE cases SET status = %(s)s, updated_at = now() WHERE case_id = %(c)s",
           {"s": status, "c": case["case_id"]})


def assign(tx: Tx, case_id, assignee_id, user: dict) -> dict:
    c = _case(tx, case_id)
    if c["status"] == "closed":
        raise WorkflowError("reopen the case before assigning it")
    member = tx.one("""SELECT u.full_name FROM operator_memberships m JOIN users u USING (user_id)
                       WHERE m.user_id = %(u)s AND m.operator_id = %(op)s AND u.is_active""",
                    {"u": assignee_id, "op": c["operator_id"]})
    if member is None:
        raise WorkflowError("assignee must be an active member of this operator")
    tx.run("UPDATE cases SET assigned_to = %(u)s WHERE case_id = %(c)s", {"u": assignee_id, "c": case_id})
    if c["status"] == "open":
        _status(tx, c, "investigating")
    _event(tx, c, user["user_id"], "case.assigned", {"assignee": member["full_name"]})
    tx.run("""INSERT INTO notifications(user_id, operator_id, kind, message, entity_type, entity_id)
              VALUES (%(u)s, %(op)s, 'case.assigned', %(m)s, 'case', %(c)s)""",
           {"u": assignee_id, "op": c["operator_id"], "m": f"You were assigned: {c['title']}", "c": case_id})
    tx.audit(user["email"], "case.assigned", "case", case_id, {"assignee": member["full_name"]}, c["operator_id"])
    return {"status": "investigating" if c["status"] == "open" else c["status"]}


def add_task(tx: Tx, case_id, title: str, assignee_id, user: dict) -> dict:
    c = _case(tx, case_id)
    t = tx.one("""INSERT INTO case_tasks(operator_id, case_id, title, assigned_to) VALUES (%(op)s, %(c)s, %(t)s, %(u)s)
                  RETURNING task_id""", {"op": c["operator_id"], "c": case_id, "t": title, "u": assignee_id})
    _event(tx, c, user["user_id"], "task.added", {"title": title})
    return {"task_id": str(t["task_id"])}


def complete_task(tx: Tx, task_id, user: dict) -> dict:
    t = tx.one("UPDATE case_tasks SET status = 'done', completed_at = now() WHERE task_id = %(t)s AND status = 'open' RETURNING case_id, title",
               {"t": task_id})
    if t is None:
        raise LookupError("task")
    c = _case(tx, t["case_id"])
    _event(tx, c, user["user_id"], "task.completed", {"title": t["title"]})
    return {"done": True}


def submit_for_decision(tx: Tx, case_id, note: str, user: dict) -> dict:
    c = _case(tx, case_id)
    if c["status"] not in ("open", "investigating"):
        raise WorkflowError(f"cannot submit for decision from status {c['status']}")
    _status(tx, c, "awaiting_decision")
    _event(tx, c, user["user_id"], "case.submitted_for_decision", {"note": note})
    tx.run("""INSERT INTO notifications(user_id, operator_id, kind, message, entity_type, entity_id)
              SELECT m.user_id, %(op)s, 'decision.requested', %(msg)s, 'case', %(c)s
              FROM operator_memberships m JOIN users u USING (user_id)
              WHERE m.operator_id = %(op)s AND u.role IN ('approver','admin','tester') AND u.is_active""",
           {"op": c["operator_id"], "msg": f"Decision requested: {c['title']}", "c": case_id})
    tx.audit(user["email"], "case.submitted_for_decision", "case", case_id, {"note": note}, c["operator_id"])
    return {"status": "awaiting_decision"}


def decide(tx: Tx, case_id, simulation_id, decision: str, rationale: str, user: dict) -> dict:
    c = _case(tx, case_id)
    if c["status"] != "awaiting_decision":
        raise WorkflowError("the case must be submitted for decision first")
    sim = tx.one("""SELECT s.*, m.name FROM digital_twin_sims s JOIN anomalies_detected a USING (anomaly_id)
                    LEFT JOIN mitigation_catalog m USING (mitigation_id)
                    WHERE s.simulation_id = %(s)s AND a.case_id = %(c)s""", {"s": simulation_id, "c": case_id})
    if sim is None:
        raise WorkflowError("simulation does not belong to this case")
    if decision == "approve" and not sim["is_safe_to_recommend"]:
        raise WorkflowError(f"{sim['simulation_result']} simulation cannot be approved for recommendation")
    tx.run("""INSERT INTO review_decisions(operator_id, entity_type, entity_id, decision, rationale, decided_by)
              VALUES (%(op)s, 'simulation', %(s)s, %(d)s, %(r)s, %(u)s)""",
           {"op": c["operator_id"], "s": simulation_id, "d": decision, "r": rationale, "u": user["user_id"]})
    _status(tx, c, "decided" if decision == "approve" else "investigating")
    _event(tx, c, user["user_id"], f"decision.{decision}", {"option": sim["name"], "rationale": rationale,
                                                            "simulation_id": str(simulation_id)})
    tx.audit(user["email"], f"decision.{decision}", "simulation", simulation_id,
             {"case_id": str(case_id), "option": sim["name"], "rationale": rationale}, c["operator_id"])
    if c["assigned_to"]:
        tx.run("""INSERT INTO notifications(user_id, operator_id, kind, message, entity_type, entity_id)
                  VALUES (%(u)s, %(op)s, 'decision.made', %(m)s, 'case', %(c)s)""",
               {"u": c["assigned_to"], "op": c["operator_id"], "c": case_id,
                "m": f"{decision.title()}d: {sim['name']} for {c['title']}"})
    return {"status": "decided" if decision == "approve" else "investigating"}


def record_action(tx: Tx, case_id, description: str, performed_by: str, performed_at: datetime,
                  simulation_id, user: dict) -> dict:
    c = _case(tx, case_id)
    if c["status"] not in ("decided", "action_recorded"):
        raise WorkflowError("record an action only after a decision")
    a = tx.one("""INSERT INTO action_records(operator_id, case_id, simulation_id, description, performed_by, performed_at, recorded_by)
                  VALUES (%(op)s, %(c)s, %(s)s, %(d)s, %(p)s, %(t)s, %(u)s) RETURNING action_id""",
               {"op": c["operator_id"], "c": case_id, "s": simulation_id, "d": description, "p": performed_by,
                "t": performed_at, "u": user["user_id"]})
    _status(tx, c, "action_recorded")
    _event(tx, c, user["user_id"], "action.recorded", {"description": description, "performed_by": performed_by,
                                                      "performed_at": performed_at.isoformat()})
    tx.audit(user["email"], "action.recorded", "case", case_id,
             {"description": description, "performed_by": performed_by, "performed_at": performed_at.isoformat(),
              "note": "performed by site staff under site procedures; recorded, not executed, by PAF-CPS"},
             c["operator_id"])
    return {"action_id": str(a["action_id"]), "status": "action_recorded"}


def verify(tx: Tx, case_id, user: dict, method: str = "telemetry_followup", note: str | None = None) -> dict:
    c = _case(tx, case_id)
    action = tx.one("SELECT * FROM action_records WHERE case_id = %(c)s ORDER BY performed_at DESC LIMIT 1", {"c": case_id})
    if action is None:
        raise WorkflowError("there is no recorded action to verify")
    if method == "manual":
        if user["role"] not in ("approver", "admin", "tester"):
            raise WorkflowError("manual verification requires an approver")
        if not note:
            raise WorkflowError("manual verification needs a note describing the evidence")
        detail, passed = {"note": note}, True
    else:
        an = tx.one("SELECT * FROM anomalies_detected WHERE case_id = %(c)s ORDER BY detected_at LIMIT 1", {"c": case_id})
        asset = tx.one("SELECT * FROM grid_assets WHERE asset_id = %(a)s", {"a": an["asset_id"]})
        start = action["performed_at"] + VERIFY_SETTLE
        end = action["performed_at"] + VERIFY_WINDOW
        rows = tx.all("""SELECT * FROM telemetry_inbound_logs WHERE asset_id = %(a)s
                         AND observed_at BETWEEN %(s)s - interval '5 minutes' AND %(e)s ORDER BY observed_at""",
                      {"a": asset["asset_id"], "s": start, "e": end})
        enriched = [e for e in enrich(rows, float(asset["rated_power_kw"]), float(asset["capacity_mwh"]))
                    if e["observed_at"] >= start]
        rules = approved_rules(tx, asset["asset_type"])
        if len(enriched) < MIN_FOLLOWUP_READINGS:
            detail = {"readings": len(enriched), "required": MIN_FOLLOWUP_READINGS,
                      "result": "inconclusive: not enough follow-up telemetry yet"}
            passed = False
        else:
            tail_start = enriched[-1]["observed_at"] - VERIFY_TAIL
            tail = [e for e in enriched if e["observed_at"] >= tail_start]
            viol = sorted({r.rule_name for e in tail for r in rules if r.check(e) is False})
            missing = sum(1 for e in tail if e["temperature_c"] is None)
            passed = not viol and missing == 0
            detail = {"window_start": start.isoformat(), "window_end": enriched[-1]["observed_at"].isoformat(),
                      "readings": len(enriched), "final_15_min_violations": viol, "final_15_min_missing": missing,
                      "final_temperature_c": tail[-1]["temperature_c"], "final_soc_pct": tail[-1]["state_of_charge_pct"]}
    tx.run("""INSERT INTO verification_checks(operator_id, case_id, method, passed, detail, checked_by)
              VALUES (%(op)s, %(c)s, %(m)s, %(p)s, %(d)s, %(u)s)""",
           {"op": c["operator_id"], "c": case_id, "m": method, "p": passed, "d": detail, "u": user["user_id"]})
    _event(tx, c, user["user_id"], "verification." + ("passed" if passed else "failed"), {"method": method} | detail)
    tx.audit(user["email"], "verification." + ("passed" if passed else "failed"), "case", case_id,
             {"method": method} | detail, c["operator_id"])
    return {"passed": passed, "detail": detail}


def close(tx: Tx, case_id, summary: str, user: dict) -> dict:
    c = _case(tx, case_id)
    last_action = tx.one("SELECT max(performed_at) t FROM action_records WHERE case_id = %(c)s", {"c": case_id})["t"]
    last_check = tx.one("""SELECT * FROM verification_checks WHERE case_id = %(c)s ORDER BY checked_at DESC LIMIT 1""",
                        {"c": case_id})
    dismissed = tx.one("""SELECT bool_and(human_review_status = 'DISMISSED') d FROM anomalies_detected WHERE case_id = %(c)s""",
                       {"c": case_id})["d"]
    if not dismissed:
        if last_action is None:
            raise WorkflowError("close requires a recorded action and a passed verification (or all anomalies dismissed)")
        if last_check is None or not last_check["passed"] or last_check["checked_at"] < tx.val(
                "SELECT max(recorded_at) FROM action_records WHERE case_id = %(c)s", {"c": case_id}):
            raise WorkflowError("the latest action has no passed verification")
    tx.run("UPDATE cases SET status = 'closed', closed_at = now() WHERE case_id = %(c)s", {"c": case_id})
    _event(tx, c, user["user_id"], "case.closed", {"summary": summary})
    tx.audit(user["email"], "case.closed", "case", case_id, {"summary": summary}, c["operator_id"])
    return {"status": "closed"}


def reopen(tx: Tx, case_id, reason: str, user: dict) -> dict:
    c = _case(tx, case_id)
    if c["status"] != "closed":
        raise WorkflowError("only closed cases can be reopened")
    tx.run("""UPDATE cases SET status = 'investigating', closed_at = NULL, reopen_count = reopen_count + 1
              WHERE case_id = %(c)s""", {"c": case_id})
    _event(tx, c, user["user_id"], "case.reopened", {"reason": reason})
    tx.audit(user["email"], "case.reopened", "case", case_id, {"reason": reason}, c["operator_id"])
    notify_operator(tx, c["operator_id"], "case.reopened", f"Reopened: {c['title']}", "case", case_id)
    return {"status": "investigating"}


def review_anomaly(tx: Tx, anomaly_id, decision: str, rationale: str, user: dict) -> dict:
    a = tx.one("SELECT * FROM anomalies_detected WHERE anomaly_id = %(a)s FOR UPDATE", {"a": anomaly_id})
    if a is None:
        raise LookupError("anomaly")
    if decision not in ("CONFIRMED", "DISMISSED"):
        raise WorkflowError("decision must be CONFIRMED or DISMISSED")
    tx.run("UPDATE anomalies_detected SET human_review_status = %(d)s WHERE anomaly_id = %(a)s",
           {"d": decision, "a": anomaly_id})
    tx.run("""INSERT INTO review_decisions(operator_id, entity_type, entity_id, decision, rationale, decided_by)
              VALUES (%(op)s, 'anomaly', %(a)s, %(d)s, %(r)s, %(u)s)""",
           {"op": a["operator_id"], "a": anomaly_id, "d": "approve" if decision == "CONFIRMED" else "reject",
            "r": rationale, "u": user["user_id"]})
    if a["anomaly_class"] != "DATA_QUALITY":
        # Reviews become local training labels; they never leave the tenant.
        tx.run("""INSERT INTO training_labels(operator_id, asset_id, window_start, window_end, label, source)
                  VALUES (%(op)s, %(as)s, %(s)s, %(e)s, %(l)s, 'anomaly_review')""",
               {"op": a["operator_id"], "as": a["asset_id"], "s": a["window_start"],
                "e": a["window_end"] + timedelta(minutes=1), "l": 1 if decision == "CONFIRMED" else 0})
    if a["case_id"]:
        c = _case(tx, a["case_id"])
        _event(tx, c, user["user_id"], f"anomaly.{decision.lower()}", {"anomaly_id": str(anomaly_id), "rationale": rationale})
    tx.audit(user["email"], f"anomaly.{decision.lower()}", "anomaly", anomaly_id, {"rationale": rationale}, a["operator_id"])
    return {"human_review_status": decision}
