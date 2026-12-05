"""M3 physics-aware inference + M4 explanation, run after each import.

Per row: data-quality check, safety-envelope rules, cyber indicators, model
score. Flagged rows are grouped into episodes per asset; each episode becomes
one anomaly with a rule trace, cyber summary, confidence, uncertainty and a
plain-language explanation. High and critical cyber-physical or physical
episodes get digital-twin simulations of every catalogued mitigation and an
investigation case.
"""
from __future__ import annotations

from datetime import datetime, timedelta, timezone
from statistics import median

import numpy as np

from . import model as mdl
from . import twin
from psycopg.types.json import Jsonb

from .db import Tx
from .features import enrich
from .rules import SEVERITY_RANK, compile_rules

CORE_FIELDS = ("voltage_v", "current_a", "power_kw", "temperature_c", "state_of_charge_pct")
GAP = timedelta(minutes=5)
CYBER_UNAUTH_15M = 3
CYBER_COMMANDS_15M = 6
SPIKE_PACKET_RATIO = 2.5
MODEL_ONLY_P = 0.9
PRIORITY = ["CYBER_PHYSICAL", "PHYSICAL", "CYBER", "BEHAVIORAL", "CYBER_SPIKE"]
TYPE_TEXT = {
    "CYBER_PHYSICAL": "Unauthorized command activity with process deviation",
    "PHYSICAL": "Safety-envelope violation without cyber indicators",
    "CYBER": "Unauthorized access pattern without process deviation",
    "CYBER_SPIKE": "Network traffic spike without process deviation",
    "BEHAVIORAL": "Model-detected deviation inside the safety envelope",
    "DATA_QUALITY": "Telemetry dropout: detection abstained",
}


def approved_rules(tx: Tx, asset_type: str):
    rows = tx.all("""SELECT * FROM safety_envelopes WHERE asset_type = %(t)s AND status = 'approved'
                     ORDER BY rule_name""", {"t": asset_type})
    return compile_rules(rows)


def active_model(tx: Tx) -> dict | None:
    return tx.one("SELECT model_id, model_version, parameters FROM model_registry WHERE is_active")


def _fmt(ts) -> str:
    return ts.astimezone(timezone.utc).strftime("%b %d %H:%M UTC")


def _row_eval(e: dict, rules, params: dict | None) -> dict:
    missing = [k for k in CORE_FIELDS if e.get(k) is None]
    res = {"row": e, "missing": missing, "violations": [], "p": None, "kind": None}
    if missing:
        res["kind"] = "DATA_QUALITY"
        return res
    for r in rules:
        ok = r.check(e)
        if ok is False:
            res["violations"].append(r)
    if params is not None and e.get("features") is not None:
        res["p"] = float(mdl.predict_proba(params, np.array([e["features"]]))[0])
    cyber = e["unauth_15m"] >= CYBER_UNAUTH_15M or e["commands_15m"] >= CYBER_COMMANDS_15M
    spike = (e.get("packet_ratio") or 0) >= SPIKE_PACKET_RATIO
    res["cyber"], res["spike"] = cyber, spike
    if res["violations"] and cyber:
        res["kind"] = "CYBER_PHYSICAL"
    elif res["violations"]:
        res["kind"] = "PHYSICAL"
    elif cyber:
        res["kind"] = "CYBER"
    elif spike:
        res["kind"] = "CYBER_SPIKE"
    elif res["p"] is not None and res["p"] >= MODEL_ONLY_P:
        res["kind"] = "BEHAVIORAL"
    return res


def _episodes(evals: list[dict]) -> list[list[dict]]:
    eps: list[list[dict]] = []
    for ev in evals:
        if ev["kind"] is None:
            continue
        dq = ev["kind"] == "DATA_QUALITY"
        if eps:
            last = eps[-1][-1]
            same_family = (last["kind"] == "DATA_QUALITY") == dq
            if same_family and ev["row"]["observed_at"] - last["row"]["observed_at"] <= GAP:
                eps[-1].append(ev)
                continue
        eps.append([ev])
    return eps


def _summarize(ep: list[dict], asset: dict, model_row: dict | None) -> dict:
    rows = [ev["row"] for ev in ep]
    start, end = rows[0]["observed_at"], rows[-1]["observed_at"]
    if ep[0]["kind"] == "DATA_QUALITY":
        fields = sorted({m for ev in ep for m in ev["missing"]})
        text = (f"From {_fmt(start)} to {_fmt(end)}, {asset['asset_name']} reported no values for "
                f"{', '.join(fields)} ({len(rows)} readings). Detection abstained for these readings rather "
                f"than infer a physical anomaly from missing data.")
        return {"anomaly_class": "DATA_QUALITY", "kind": "DATA_QUALITY", "anomaly_type": TYPE_TEXT["DATA_QUALITY"],
                "severity": "low", "confidence": None, "uncertainty": 1.0, "rule_trace": [],
                "cyber": {"missing_fields": fields, "readings": len(rows)}, "text": text,
                "window_start": start, "window_end": end, "p": None, "baseline": None, "physics": None,
                "trigger_row": None}

    kinds = {ev["kind"] for ev in ep}
    any_viol = any(ev["violations"] for ev in ep)
    any_cyber = any(ev.get("cyber") for ev in ep)
    if any_viol and any_cyber:
        kind = "CYBER_PHYSICAL"
    else:
        kind = next(k for k in PRIORITY if k in kinds)

    trace: dict[str, dict] = {}
    for ev in ep:
        for r in ev["violations"]:
            t = trace.setdefault(r.rule_name, {
                "rule_name": r.rule_name, "envelope_id": r.envelope_id, "envelope_version": r.envelope_version,
                "expression": r.expression, "severity": r.severity, "description": r.description,
                "first_violation": ev["row"]["observed_at"].isoformat(), "violating_readings": 0,
                "worst_observed": r.observed(ev["row"])})
            t["violating_readings"] += 1
            obs = r.observed(ev["row"])
            key = next(iter(obs), None)
            if key and obs[key] is not None and t["worst_observed"].get(key) is not None:
                if abs(obs[key]) > abs(t["worst_observed"][key]):
                    t["worst_observed"] = obs
    rule_trace = sorted(trace.values(), key=lambda t: (-SEVERITY_RANK[t["severity"]], t["first_violation"]))

    # Cyber summary: include the 15-minute lead-in carried in the trailing sums
    unauth = max(ev["row"]["unauth_15m"] for ev in ep)
    cmds = max(ev["row"]["commands_15m"] for ev in ep)
    pkt = max((ev["row"].get("packet_ratio") or 0) for ev in ep)
    lat = max((ev["row"].get("latency_ms") or 0) for ev in ep)
    cyber = {"max_unauthorized_attempts_15m": unauth, "max_commands_15m": cmds,
             "max_packet_ratio": round(pkt, 2), "max_latency_ms": lat,
             "first_cyber_indicator": next((ev["row"]["observed_at"].isoformat() for ev in ep if ev.get("cyber")), None)}

    ps = [ev["p"] for ev in ep if ev["p"] is not None]
    p = max(ps) if ps else None
    pm = p or 0.0
    if kind == "CYBER_PHYSICAL":
        sev = "critical" if any(t["severity"] == "critical" for t in rule_trace) else "high"
        conf = 0.6 + 0.2 + 0.2 * pm
        rule_ev = 1.0
    elif kind == "PHYSICAL":
        sev = max((t["severity"] for t in rule_trace), key=lambda s: SEVERITY_RANK[s])
        conf = 0.55 + 0.25 * min(1, len(rule_trace) / 2) + 0.2 * pm
        rule_ev = 1.0
    elif kind == "CYBER":
        sev, conf, rule_ev = "medium", 0.4 + 0.3 * min(1, unauth / 20) + 0.2 * pm, 0.0
    elif kind == "CYBER_SPIKE":
        sev, conf, rule_ev = "low", 0.3 + 0.1 * pm, 0.0
    else:
        sev, conf, rule_ev = "medium", 0.3 + 0.4 * max(0.0, (pm - MODEL_ONLY_P) / (1 - MODEL_ONLY_P)), 0.0
    disagreement = abs(rule_ev - pm) if p is not None else 0.3
    uncertainty = min(1.0, 0.05 + 0.3 * disagreement)

    trigger = next((ev["row"] for ev in ep if ev["violations"]), rows[0])
    rated = asset.get("rated_power_kw")

    parts = [f"From {_fmt(start)} to {_fmt(end)} ({len(rows)} readings), {asset['asset_name']}"]
    if rule_trace:
        bits = []
        for t in rule_trace[:3]:
            obs = ", ".join(f"{k} {round(v, 2)}" for k, v in t["worst_observed"].items() if v is not None and k != "rated_power_kw")
            bits.append(f"'{t['description'].rstrip('.')}' (worst: {obs}; rule {t['expression']})")
        lead = (f" broke {len(rule_trace)} safety-envelope rules, most severe first: " if len(rule_trace) > 1
                else " broke 1 safety-envelope rule: ")
        parts.append(lead + "; ".join(bits) + ("; and others listed in the rule trace." if len(rule_trace) > 3 else "."))
    else:
        parts.append(" stayed inside its safety envelope.")
    if kind in ("CYBER_PHYSICAL", "CYBER"):
        parts.append(f" Cyber activity peaked at {unauth} unauthorized API attempts and {cmds} control commands "
                     f"per 15 minutes, starting {_fmt(datetime.fromisoformat(cyber['first_cyber_indicator']))} "
                     f"(normal: 0 to 2 commands, no unauthorized attempts).")
        if kind == "CYBER_PHYSICAL":
            parts.append(" Cyber activity coinciding with the process deviation is why this is classed cyber-physical.")
    elif kind == "CYBER_SPIKE":
        parts.append(f" Network traffic reached {pkt:.1f}x the asset's median and latency {lat} ms, with no process "
                     f"deviation and no unauthorized access, so severity is kept low.")
    elif kind == "PHYSICAL":
        parts.append(" No unauthorized access or unusual command activity accompanied it, which points to an "
                     "equipment or cooling fault rather than an attack.")
    if p is not None and model_row:
        top = mdl.contributions(model_row["parameters"], trigger["features"]) if trigger.get("features") else []
        drivers = ", ".join(f"{n}" for n, c in top[:3] if c > 0)
        parts.append(f" Model {model_row['model_version']} scored {p:.2f}" + (f" (main drivers: {drivers})." if drivers else "."))
    parts.append(f" Uncertainty {uncertainty:.2f}"
                 + (": rules and model agree." if disagreement < 0.3 else ": rules and model disagree; review both."))

    return {"anomaly_class": "CYBER" if kind == "CYBER_SPIKE" else kind, "kind": kind,
            "anomaly_type": TYPE_TEXT[kind], "severity": sev, "confidence": round(min(conf, 0.99), 4),
            "uncertainty": round(uncertainty, 4), "rule_trace": rule_trace, "cyber": cyber, "text": "".join(parts),
            "window_start": start, "window_end": end, "p": p,
            "physics": rule_trace[0]["description"] if rule_trace else None,
            "baseline": round(pkt, 4), "trigger_row": trigger, "rated": rated}


def run_simulations(tx: Tx, anomaly_id, operator_id, asset: dict, state_row: dict, ambient: float,
                    recent: list[dict] | None = None) -> list[dict]:
    mitigations = tx.all("SELECT * FROM mitigation_catalog WHERE asset_type = %(t)s ORDER BY code",
                         {"t": asset["asset_type"]})
    out = []
    st = twin.initial_state(state_row, asset["rated_power_kw"], asset["capacity_mwh"], ambient, recent) if state_row else None
    for m in mitigations:
        if st is None:
            res = {"simulator_version": twin.SIMULATOR_VERSION, "result": "INCONCLUSIVE",
                   "violated_constraints": ["missing_initial_state"], "trajectory": [], "summary": {}, "runtime_ms": 0}
            init = {}
        else:
            res = twin.simulate(st, m["twin_effect"])
            init = st.__dict__
        row = tx.one("""INSERT INTO digital_twin_sims(operator_id, anomaly_id, mitigation_id, simulator_version,
                          mitigation_action, assumptions_json, initial_state, trajectory, simulation_result,
                          violated_constraints, is_safe_to_recommend, runtime_ms)
                        VALUES (%(op)s, %(a)s, %(m)s, %(v)s, %(act)s, %(as)s, %(init)s, %(tr)s, %(r)s, %(vc)s, %(safe)s, %(rt)s)
                        RETURNING simulation_id, simulation_result""",
                     {"op": operator_id, "a": anomaly_id, "m": m["mitigation_id"], "v": res["simulator_version"],
                      "act": m["name"], "as": twin.ASSUMPTIONS | {"summary": res["summary"]}, "init": init,
                      "tr": Jsonb(res["trajectory"]), "r": res["result"], "vc": Jsonb(res["violated_constraints"]),
                      "safe": res["result"] == "STABLE", "rt": res["runtime_ms"]})
        out.append(row | {"code": m["code"]})
    return out


def notify_operator(tx: Tx, operator_id, kind: str, message: str, entity_type: str, entity_id) -> None:
    tx.run("""INSERT INTO notifications(user_id, operator_id, kind, message, entity_type, entity_id)
              SELECT m.user_id, %(op)s, %(k)s, %(msg)s, %(et)s, %(eid)s FROM operator_memberships m
              JOIN users u ON u.user_id = m.user_id
              WHERE m.operator_id = %(op)s AND u.is_active AND u.role IN ('admin','analyst','approver','engineer','tester')""",
           {"op": operator_id, "k": kind, "msg": message, "et": entity_type, "eid": entity_id})


def detect_run(tx: Tx, operator_id, run_id, actor: str) -> dict:
    params_row = active_model(tx)
    params = params_row["parameters"] if params_row else None
    assets = tx.all("""SELECT DISTINCT a.* FROM grid_assets a JOIN telemetry_inbound_logs t ON t.asset_id = a.asset_id
                       WHERE t.ingestion_run_id = %(r)s""", {"r": run_id})
    summary = {"anomalies": 0, "by_severity": {}, "cases_opened": 0, "simulations": 0, "dq_episodes": 0}
    for asset in assets:
        rules = approved_rules(tx, asset["asset_type"])
        span = tx.one("""SELECT min(observed_at) s, max(observed_at) e FROM telemetry_inbound_logs
                         WHERE ingestion_run_id = %(r)s AND asset_id = %(a)s""", {"r": run_id, "a": asset["asset_id"]})
        rows = tx.all("""SELECT * FROM telemetry_inbound_logs WHERE asset_id = %(a)s
                         AND observed_at BETWEEN %(s)s - interval '20 minutes' AND %(e)s ORDER BY observed_at""",
                      {"a": asset["asset_id"], "s": span["s"], "e": span["e"]})
        prior = tx.one("""SELECT percentile_cont(0.5) WITHIN GROUP (ORDER BY network_packet_count) pk,
                                 percentile_cont(0.5) WITHIN GROUP (ORDER BY temperature_c) tmp
                          FROM telemetry_inbound_logs WHERE asset_id = %(a)s
                          AND observed_at BETWEEN %(s)s - interval '7 days' AND %(s)s""",
                       {"a": asset["asset_id"], "s": span["s"]})
        rated = float(asset["rated_power_kw"]) if asset["rated_power_kw"] is not None else None
        cap = float(asset["capacity_mwh"]) if asset["capacity_mwh"] is not None else None
        enriched = enrich(rows, rated, cap, float(prior["pk"]) if prior and prior["pk"] else None)
        evals = [_row_eval(e, rules, params) for e in enriched if e["observed_at"] >= span["s"]]
        ambient = float(prior["tmp"]) if prior and prior["tmp"] else 25.0
        asset_info = asset | {"rated_power_kw": rated, "capacity_mwh": cap}

        for ep in _episodes(evals):
            s = _summarize(ep, asset_info, params_row)
            if s["kind"] == "DATA_QUALITY":
                summary["dq_episodes"] += 1
                tx.run("""INSERT INTO data_quality_issues(operator_id, asset_id, ingestion_run_id, observed_at, issue_type, detail)
                          VALUES (%(op)s, %(a)s, %(r)s, %(t)s, 'missing_values', %(d)s)""",
                       {"op": operator_id, "a": asset["asset_id"], "r": run_id, "t": s["window_start"], "d": s["text"]})
            envelope_version = s["rule_trace"][0]["envelope_version"] if s["rule_trace"] else (rules[0].envelope_version if rules else None)
            an = tx.one("""INSERT INTO anomalies_detected(operator_id, asset_id, model_id, envelope_version, ingestion_run_id,
                              window_start, window_end, anomaly_class, anomaly_type, confidence_score, uncertainty,
                              baseline_score, model_score, physics_law_violated, rule_trace, cyber_indicators,
                              xai_explanation_text, severity)
                           VALUES (%(op)s, %(a)s, %(m)s, %(ev)s, %(r)s, %(ws)s, %(we)s, %(cls)s, %(typ)s, %(c)s, %(u)s,
                              %(b)s, %(p)s, %(phys)s, %(rt)s, %(cy)s, %(txt)s, %(sev)s)
                           RETURNING anomaly_id""",
                        {"op": operator_id, "a": asset["asset_id"], "m": params_row["model_id"] if params_row and s["p"] is not None else None,
                         "ev": envelope_version, "r": run_id, "ws": s["window_start"], "we": s["window_end"],
                         "cls": s["anomaly_class"], "typ": s["anomaly_type"], "c": s["confidence"], "u": s["uncertainty"],
                         "b": s["baseline"], "p": s["p"], "phys": s["physics"], "rt": Jsonb(s["rule_trace"]),
                         "cy": s["cyber"], "txt": s["text"], "sev": s["severity"]})
            aid = an["anomaly_id"]
            summary["anomalies"] += 1
            summary["by_severity"][s["severity"]] = summary["by_severity"].get(s["severity"], 0) + 1
            tx.audit(actor, "anomaly.detected", "anomaly", aid,
                     {"severity": s["severity"], "class": s["anomaly_class"], "rules": [t["rule_name"] for t in s["rule_trace"]],
                      "model_version": params_row["model_version"] if params_row else None}, operator_id)

            if s["severity"] in ("high", "critical") and s["kind"] in ("CYBER_PHYSICAL", "PHYSICAL") \
                    and asset["asset_type"] == "BESS_INVERTER":
                ti = next(i for i, e in enumerate(enriched) if e["observed_at"] == s["trigger_row"]["observed_at"])
                sims = run_simulations(tx, aid, operator_id, asset_info, s["trigger_row"], ambient,
                                       enriched[max(0, ti - 5):ti + 1])
                summary["simulations"] += len(sims)
                tx.audit(actor, "twin.simulated", "anomaly", aid,
                         {r["code"]: r["simulation_result"] for r in sims}, operator_id)
                case = tx.one("""INSERT INTO cases(operator_id, title, priority) VALUES (%(op)s, %(t)s, %(p)s)
                                 RETURNING case_id""",
                              {"op": operator_id, "t": f"{asset['asset_name']}: {s['anomaly_type']}", "p": s["severity"]})
                tx.run("UPDATE anomalies_detected SET case_id = %(c)s WHERE anomaly_id = %(a)s",
                       {"c": case["case_id"], "a": aid})
                tx.run("""INSERT INTO case_events(operator_id, case_id, event_type, detail)
                          VALUES (%(op)s, %(c)s, 'case.opened', %(d)s)""",
                       {"op": operator_id, "c": case["case_id"], "d": {"anomaly_id": str(aid), "by": "detection"}})
                tx.audit(actor, "case.opened", "case", case["case_id"], {"anomaly_id": str(aid)}, operator_id)
                notify_operator(tx, operator_id, "case.opened",
                                f"{s['severity'].upper()}: {asset['asset_name']} {s['anomaly_type'].lower()}",
                                "case", case["case_id"])
                summary["cases_opened"] += 1
    return summary
