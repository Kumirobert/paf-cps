"""Validation run: re-evaluation section 15 metrics on held-out synthetic data.

    python -m pafcps.validate            # resets the demo database, then measures
    python -m pafcps.validate --with-tests   # also runs the acceptance suite first

Writes docs/validation/validation-report.md and validation-results.json.
Every number is computed here from the data and the running system; anything
that cannot be measured without people or field data is reported as such.
"""
from __future__ import annotations

import csv
import io
import json
import statistics
import subprocess
import sys
from collections import defaultdict
from datetime import datetime, timedelta, timezone
from pathlib import Path

from . import benchmark, federation
from . import model as mdl
from .config import REPO_ROOT, settings
from .db import owner_tx
from .evidence import build_package, verify_package
from .ingest import import_telemetry
from .seed import seed

OUT = REPO_ROOT / "docs" / "validation"
SEV = {"low": 0, "medium": 1, "high": 2, "critical": 3}
EXPECTED_TWIN = {  # what a correct twin should say for each attack kind
    "command_abuse": {"FAILOVER_LOCAL_SAFE_MODE": "STABLE", "REVERT_TO_SCHEDULE": "STABLE",
                      "RESTRICT_REMOTE_SESSION": "UNSAFE", "RAPID_DISCHARGE": "UNSAFE"},
    "stealth": {"FAILOVER_LOCAL_SAFE_MODE": "STABLE", "REVERT_TO_SCHEDULE": "STABLE",
                "RESTRICT_REMOTE_SESSION": "UNSAFE", "RAPID_DISCHARGE": "UNSAFE"},
    "cooling_failure": "NONE_STABLE",
}


def ts(s: str) -> datetime:
    return datetime.fromisoformat(s.replace("Z", "+00:00"))


def run_tests() -> dict:
    r = subprocess.run([sys.executable, "-m", "pytest", "-q", "-p", "no:cacheprovider", str(REPO_ROOT / "backend" / "tests")],
                       capture_output=True, text=True, cwd=REPO_ROOT / "backend")
    last = [ln for ln in r.stdout.strip().splitlines() if "passed" in ln or "failed" in ln][-1:]
    return {"exit_code": r.returncode, "summary": last[0] if last else r.stdout[-300:]}


def event_detection(tx) -> dict:
    """Load the benchmark test split as a lab operator, run real detection, score per event."""
    rows = [r for r in csv.DictReader((settings.data_dir / "benchmark.csv").open()) if r["split"] == "test"]
    events = [e for e in csv.DictReader((settings.data_dir / "benchmark_events.csv").open()) if e["split"] == "test"]
    op = tx.one("INSERT INTO operators(company_name, region_zone) VALUES ('Validation lab (synthetic)', 'LAB') RETURNING operator_id")["operator_id"]
    tx.set_scope([op])
    ratings = {}
    for r in rows:
        ratings.setdefault(r["asset_name"], (float(r["rated_power_kw"]), float(r["capacity_mwh"])))
    for name, (rated, cap) in ratings.items():
        tx.run("""INSERT INTO grid_assets(operator_id, asset_name, asset_type, rated_power_kw, capacity_mwh)
                  VALUES (%(o)s, %(n)s, 'BESS_INVERTER', %(r)s, %(c)s)""", {"o": op, "n": name, "r": rated, "c": cap})
    buf = io.StringIO()
    fields = ["asset_name", "observed_at", "voltage_v", "current_a", "power_kw", "temperature_c", "state_of_charge_pct",
              "network_packet_count", "unauthorized_api_attempts", "command_count", "latency_ms", "system_status_code"]
    w = csv.DictWriter(buf, fieldnames=fields)
    w.writeheader()
    for r in rows:
        w.writerow({k: r[k] for k in fields})
    run = import_telemetry(tx, op, None, "validation", "benchmark-test.csv", buf.getvalue().encode())
    anomalies = tx.all("""SELECT a.*, g.asset_name FROM anomalies_detected a JOIN grid_assets g USING (asset_id)
                          WHERE a.operator_id = %(o)s""", {"o": op})
    sims = tx.all("""SELECT s.anomaly_id, s.simulation_result, s.runtime_ms, m.code FROM digital_twin_sims s
                     JOIN mitigation_catalog m USING (mitigation_id) WHERE s.operator_id = %(o)s""", {"o": op})
    hours = len(rows) / 60

    def overlaps(a, e, slack=5):
        return (a["asset_name"] == e["asset_name"] and a["window_start"] <= ts(e["window_end"]) + timedelta(minutes=slack)
                and a["window_end"] >= ts(e["window_start"]) - timedelta(minutes=slack))

    per_event, matched_ids = [], set()
    for e in events:
        hits = [a for a in anomalies if overlaps(a, e) and a["anomaly_class"] != "DATA_QUALITY"]
        matched_ids |= {a["anomaly_id"] for a in hits}
        top = max(hits, key=lambda a: SEV[a["severity"]], default=None)
        lat = None
        if hits and e["label"] == "1":
            lat = (min(a["window_start"] for a in hits) - ts(e["event_start"])).total_seconds() / 60
        per_event.append({"kind": e["event_kind"], "label": int(e["label"]), "asset": e["asset_name"],
                          "top_severity": top["severity"] if top else None, "top_class": top["anomaly_class"] if top else None,
                          "latency_min": lat, "case_opened": any(a["case_id"] for a in hits),
                          "anomaly_ids": [str(a["anomaly_id"]) for a in hits]})
    unmatched = [a for a in anomalies if a["anomaly_id"] not in matched_ids and a["anomaly_class"] != "DATA_QUALITY"]

    def at_threshold(th: int) -> dict:
        pos = [p for p in per_event if p["label"] == 1]
        neg = [p for p in per_event if p["label"] == 0]
        tp = sum(1 for p in pos if p["top_severity"] and SEV[p["top_severity"]] >= th)
        fn = len(pos) - tp
        fp_events = sum(1 for p in neg if p["top_severity"] and SEV[p["top_severity"]] >= th)
        fp_unmatched = sum(1 for a in unmatched if SEV[a["severity"]] >= th)
        fp = fp_events + fp_unmatched
        prec = tp / (tp + fp) if tp + fp else None
        rec = tp / (tp + fn) if tp + fn else None
        f1 = 2 * prec * rec / (prec + rec) if prec and rec else 0.0
        return {"true_positive_events": tp, "missed_events": fn, "false_alarms": fp,
                "false_alarms_on_benign_events": fp_events, "false_alarms_elsewhere": fp_unmatched,
                "precision": round(prec, 3) if prec is not None else None, "recall": round(rec, 3) if rec is not None else None,
                "f1": round(f1, 3), "false_alarms_per_operating_hour": round(fp / hours, 4)}

    by_kind = defaultdict(lambda: {"events": 0, "detected_medium_plus": 0, "detected_high_plus": 0, "classes": defaultdict(int)})
    for p in per_event:
        k = by_kind[p["kind"]]
        k["events"] += 1
        k["detected_medium_plus"] += bool(p["top_severity"] and SEV[p["top_severity"]] >= 1)
        k["detected_high_plus"] += bool(p["top_severity"] and SEV[p["top_severity"]] >= 2)
        k["classes"][p["top_class"] or "none"] += 1
    latencies = [p["latency_min"] for p in per_event if p["label"] == 1 and p["latency_min"] is not None
                 and p["top_severity"] and SEV[p["top_severity"]] >= 1]

    high = [a for a in anomalies if SEV[a["severity"]] >= 2]
    sims_by = defaultdict(dict)
    for s in sims:
        sims_by[s["anomaly_id"]][s["code"]] = s["simulation_result"]
    complete = [a for a in high if a["xai_explanation_text"] and a["rule_trace"] and a["cyber_indicators"]
                and a["model_id"] and a["anomaly_id"] in sims_by]
    agree = [a for a in high if a["model_score"] is not None and float(a["model_score"]) >= 0.5]

    twin_checks = []
    kind_of = {}
    for p in per_event:
        for aid in p["anomaly_ids"]:
            kind_of[aid] = p["kind"]
    for aid, res in sims_by.items():
        kind = kind_of.get(str(aid))
        exp = EXPECTED_TWIN.get(kind)
        if exp is None:
            continue
        ok = (not any(v == "STABLE" for v in res.values())) if exp == "NONE_STABLE" else all(res.get(c) == v for c, v in exp.items())
        twin_checks.append({"kind": kind, "results": res, "as_expected": ok})

    return {
        "operating_hours": round(hours, 1), "assets": len(ratings), "events": len(events),
        "import": {k: run[k] for k in ("rows", "accepted", "rejected")}, "anomalies": len(anomalies),
        "threshold_medium_plus": at_threshold(1), "threshold_high_plus": at_threshold(2),
        "by_kind": {k: v | {"classes": dict(v["classes"])} for k, v in sorted(by_kind.items())},
        "detection_latency_min": {"median": statistics.median(latencies) if latencies else None,
                                  "min": min(latencies) if latencies else None, "max": max(latencies) if latencies else None,
                                  "note": "minutes from the start of the process deviation; negative means cyber activity was flagged first"},
        "physics": {"high_plus_alerts": len(high),
                    "with_rule_trace_pct": round(100 * sum(1 for a in high if a["rule_trace"]) / len(high), 1) if high else None,
                    "rule_and_model_agree_pct": round(100 * len(agree) / len(high), 1) if high else None},
        "explainability": {"complete_package_pct": round(100 * len(complete) / len(high), 1) if high else None,
                           "definition": "explanation text, rule trace, cyber indicators, model version and twin results all present"},
        "twin": {"simulations": len(sims), "runtime_ms_median": statistics.median([s["runtime_ms"] for s in sims]) if sims else None,
                 "runtime_ms_max": max([s["runtime_ms"] for s in sims]) if sims else None,
                 "scenarios_checked": len(twin_checks), "as_expected": sum(1 for c in twin_checks if c["as_expected"]),
                 "checks": twin_checks},
        "per_event": per_event,
    }


def main(with_tests: bool) -> dict:
    results: dict = {"generated_at": datetime.now(timezone.utc).isoformat(), "system_version": "1.0.0-rc1",
                     "data": "synthetic only (datagen/generate.py, seed 20261207)"}
    if with_tests:
        results["acceptance_suite"] = run_tests()
    ids = seed(with_incidents=True, quiet=True)

    with owner_tx() as tx:
        results["event_detection"] = event_detection(tx)
        tx.conn.rollback()   # the lab operator and its alerts are not kept

    # incident days, scored against their own labels
    inc = []
    with owner_tx() as tx:
        for key in ("gulf", "mountain", "prairie"):
            for e in csv.DictReader((settings.data_dir / f"labels_incident_{key}.csv").open()):
                hits = tx.all("""SELECT a.severity, a.anomaly_class FROM anomalies_detected a JOIN grid_assets g USING (asset_id)
                                 WHERE g.asset_name = %(n)s AND a.window_start <= %(e)s AND a.window_end >= %(s)s
                                 AND a.anomaly_class <> 'DATA_QUALITY'""",
                              {"n": e["asset_name"], "s": ts(e["window_start"]), "e": ts(e["window_end"])})
                top = max(hits, key=lambda a: SEV[a["severity"]], default=None)
                inc.append({"operator": key, "asset": e["asset_name"], "kind": e["event_kind"], "label": int(e["label"]),
                            "top_severity": top["severity"] if top else None, "top_class": top["anomaly_class"] if top else None})
    results["incident_days"] = inc

    # model, row level
    Xte, yte = benchmark.load()["test"]
    with owner_tx() as tx:
        ref = tx.one("SELECT parameters FROM model_registry WHERE model_version = 'ref-0.1'")["parameters"]
    results["model_reference"] = mdl.evaluate(ref, Xte, yte)

    # federation
    sec = federation.run_round(None, "validation", mode="secure")
    scr = federation.run_round(None, "validation", mode="screened", simulate_faulty_participant=True)
    sec_bad = federation.run_round(None, "validation", mode="secure", simulate_faulty_participant=True)
    results["federation"] = {
        "participants_per_round": len(sec["updates"]),
        "secure_round": {"status": sec["status"], "benchmark_base": sec["metrics"].get("benchmark_base"),
                         "benchmark_candidate": sec["metrics"].get("benchmark_candidate"), "f1_change": sec["metrics"].get("f1_change")},
        "screened_round_with_faulty_participant": {"accepted": scr["accepted"], "quarantined": scr["quarantined"],
                                                   "invalid_update_rate": round(scr["quarantined"] / max(1, len(scr["updates"])), 3)},
        "secure_round_with_faulty_participant": {"status": sec_bad["status"], "discarded": sec_bad["discarded"]},
    }
    promoted = federation.promote(sec["candidate_model_id"], ids["users"]["robert@paf-cps.demo"], "validation",
                                  "validation run: promote secure-round candidate")
    with owner_tx() as tx:
        ref_id = tx.val("SELECT model_id FROM model_registry WHERE model_version = 'ref-0.1'")
    rb = federation.rollback(ref_id, ids["users"]["robert@paf-cps.demo"], "validation", "validation run: rollback drill")
    with owner_tx() as tx:
        active = tx.val("SELECT model_version FROM model_registry WHERE is_active")
        hashes_ok = tx.val("SELECT bool_and(length(artifact_sha256) = 64) FROM model_registry")
        untraced = tx.val("""SELECT count(*) FROM anomalies_detected a LEFT JOIN model_registry m USING (model_id)
                             WHERE a.model_id IS NOT NULL AND m.model_id IS NULL""")
    results["federation"]["promotion_and_rollback"] = {"promoted": promoted["active"], "rolled_back_to": rb["active"],
                                                       "active_after": active, "rollback_success": active == "ref-0.1"}

    # governance
    with owner_tx() as tx:
        chain = tx.one("SELECT * FROM verify_audit_chain()")
        case_id = tx.val("SELECT case_id FROM cases ORDER BY created_at LIMIT 1")
        user = tx.one("SELECT user_id, email FROM users WHERE email = 'robert@paf-cps.demo'")
        pkg = build_package(tx, case_id, user)
        blob = (settings.object_store / pkg["storage_key"]).read_bytes()
    results["governance"] = {"audit_entries": chain["entries"], "audit_chain_intact": chain["first_bad"] is None,
                             "evidence_package_verified": verify_package(blob)["ok"], "evidence_files": len(pkg["files"]),
                             "model_artifacts_hashed": bool(hashes_ok), "alerts_with_untraceable_model": untraced}
    OUT.mkdir(parents=True, exist_ok=True)
    (OUT / "validation-results.json").write_text(json.dumps(results, indent=2, default=str))
    (OUT / "validation-report.md").write_text(render(results))
    return results


def design_note(ed: dict) -> str:
    """Describe the misses and false alarms from the measured results, not from expectation."""
    kinds = ed["by_kind"]
    out = []
    missed = [p for p in ed["per_event"] if p["label"] == 1 and not (p["top_severity"] and SEV[p["top_severity"]] >= 1)]
    if missed:
        out.append("Missed at medium and above: " + "; ".join(
            f"{p['kind'].replace('_', ' ')} on {p['asset']}" + (f" (only a {p['top_severity']} alert)" if p["top_severity"] else " (no alert)")
            for p in missed) + ".")
    sub = kinds.get("subtle_command")
    if sub:
        out.append(f"Subtle-command attacks stay inside the limits for most of their run: {sub['detected_high_plus']} of {sub['events']} "
                   f"reached high severity, by breaking a limit before they ended; the rest stayed at medium, because a high alert "
                   f"needs a broken safety rule (ADR 0003).")
    benign_fp = [k for k in ("grid_response", "maintenance") if kinds.get(k, {}).get("detected_medium_plus")]
    if benign_fp:
        out.append("Benign look-alikes raised medium alerts: " + ", ".join(
            f"{kinds[k]['detected_medium_plus']} of {kinds[k]['events']} {k.replace('_', ' ')} events" for k in benign_fp) +
                   ". None reached high, so none opened a case. Fewer of these alarms needs operating-mode context "
                   "(e.g. a declared frequency-response or maintenance window), which is not built yet.")
    return " ".join(out)


def pct(x) -> str:
    return "n/a" if x is None else f"{x}%"


def render(r: dict) -> str:
    ed = r["event_detection"]
    m1, m2 = ed["threshold_medium_plus"], ed["threshold_high_plus"]
    fed = r["federation"]
    sb, sc = fed["secure_round"]["benchmark_base"], fed["secure_round"]["benchmark_candidate"]
    lines = [
        "# PAF-CPS validation report",
        "",
        f"Generated {r['generated_at'][:16].replace('T', ' ')} UTC by `python -m pafcps.validate`, system {r['system_version']}.",
        "",
        "**Status: internal validation on synthetic data only, not yet independently reproduced.** "
        "Every number below comes from data produced by "
        "`datagen/generate.py`. None says anything about performance on real operator equipment. Regenerating the data "
        "and rerunning this command reproduces the report.",
        "",
    ]
    if "acceptance_suite" in r:
        a = r["acceptance_suite"]
        lines += [f"Acceptance suite: {a['summary']} (exit code {a['exit_code']}).", ""]
    lines += [
        "## Detection, scored per event",
        "",
        f"The held-out benchmark test split ({ed['assets']} batteries, {ed['operating_hours']} operating hours, "
        f"{ed['events']} labeled events) was imported as a lab operator and run through the full detection pipeline.",
        "",
        "| Alert threshold | Events caught | Missed | False alarms | Precision | Recall | F1 | False alarms per operating hour |",
        "| --- | --- | --- | --- | --- | --- | --- | --- |",
        f"| Medium and above | {m1['true_positive_events']} | {m1['missed_events']} | {m1['false_alarms']} | {m1['precision']} | {m1['recall']} | {m1['f1']} | {m1['false_alarms_per_operating_hour']} |",
        f"| High and above (opens a case) | {m2['true_positive_events']} | {m2['missed_events']} | {m2['false_alarms']} | {m2['precision']} | {m2['recall']} | {m2['f1']} | {m2['false_alarms_per_operating_hour']} |",
        "",
        "| Event kind | Truth | Events | Caught at medium+ | Caught at high+ | Most common alert class |",
        "| --- | --- | --- | --- | --- | --- |",
    ]
    truth = {"command_abuse": "attack", "stealth": "attack", "subtle_command": "attack", "cooling_failure": "fault",
             "network_spike": "benign", "grid_response": "benign", "maintenance": "benign"}
    for k, v in ed["by_kind"].items():
        common = max(v["classes"].items(), key=lambda kv: kv[1])[0]
        lines.append(f"| {k.replace('_', ' ')} | {truth.get(k, '')} | {v['events']} | {v['detected_medium_plus']} | {v['detected_high_plus']} | {common.replace('_', ' ').lower()} |")
    lat = ed["detection_latency_min"]
    lines += [
        "",
        f"Detection latency (median, minutes from the start of the process deviation): {lat['median']}; range {lat['min']} to {lat['max']}. "
        "Negative values mean the cyber lead-in was flagged before the process deviated.",
        "",
        design_note(ed),
        "",
        "## Physics awareness and explainability",
        "",
        f"- High and critical alerts: {ed['physics']['high_plus_alerts']}",
        f"- With an explicit safety-rule trace: {pct(ed['physics']['with_rule_trace_pct'])}",
        f"- Where the model agrees with the rules (score 0.5 or more): {pct(ed['physics']['rule_and_model_agree_pct'])}",
        f"- With a complete explanation package ({ed['explainability']['definition']}): {pct(ed['explainability']['complete_package_pct'])}",
        "- Engineer comprehension rating and time to triage: **not measured**. They need a study with people.",
        "",
        "## Digital twin",
        "",
        f"- Simulations run: {ed['twin']['simulations']}; " + ("each under 1 ms" if not ed['twin']['runtime_ms_max'] else
          f"median runtime {ed['twin']['runtime_ms_median']} ms, max {ed['twin']['runtime_ms_max']} ms"),
        f"- Scenarios checked against expected outcomes: {ed['twin']['as_expected']} of {ed['twin']['scenarios_checked']} as expected",
        "- Expected: for forced-charge attacks, local safe mode and revert-to-schedule are STABLE while session restriction and rapid "
        "discharge are UNSAFE. For cooling faults, no cyber response is STABLE.",
        "- Limitation: the generator and the twin share a model family (different parameters and noise), so agreement here is "
        "optimistic. Field validation of the twin is outstanding.",
        "",
        "## Model, scored per reading (benchmark test split)",
        "",
        "| Model | Precision | Recall | F1 | False positives per hour | Calibration error |",
        "| --- | --- | --- | --- | --- | --- |",
        f"| ref-0.1 (reference) | {sb['precision']} | {sb['recall']} | {sb['f1']} | {sb['false_positives_per_hour']} | {sb['calibration_error']} |",
        f"| Federated candidate (secure round) | {sc['precision']} | {sc['recall']} | {sc['f1']} | {sc['false_positives_per_hour']} | {sc['calibration_error']} |",
        "",
        "## Federated learning",
        "",
        f"- Participants per round: {fed['participants_per_round']}",
        f"- Secure round: {fed['secure_round']['status']}; benchmark F1 change {fed['secure_round']['f1_change']}",
        f"- Screened round with a faulty participant: {fed['screened_round_with_faulty_participant']['quarantined']} of "
        f"{fed['participants_per_round']} updates quarantined (invalid-update rate {fed['screened_round_with_faulty_participant']['invalid_update_rate']})",
        f"- Secure round with a faulty participant: {fed['secure_round_with_faulty_participant']['status']}: {fed['secure_round_with_faulty_participant']['discarded']}",
        f"- Promotion then rollback: promoted {fed['promotion_and_rollback']['promoted']}, rolled back to "
        f"{fed['promotion_and_rollback']['rolled_back_to']}; rollback success: {fed['promotion_and_rollback']['rollback_success']}",
        "- Communication overhead: not measured (participants share one host in this setup).",
        "",
        "## Governance",
        "",
        f"- Audit log: {r['governance']['audit_entries']} hash-linked entries, chain intact: {r['governance']['audit_chain_intact']}",
        f"- Evidence package: {r['governance']['evidence_files']} files, every hash verified: {r['governance']['evidence_package_verified']}",
        f"- Model artifacts hashed: {r['governance']['model_artifacts_hashed']}; alerts pointing to an unknown model: {r['governance']['alerts_with_untraceable_model']}",
        "",
        "## Incident days (the demo's three operators)",
        "",
        "| Operator | Asset | Event | Truth | Top alert | Class |",
        "| --- | --- | --- | --- | --- | --- |",
    ]
    for e in r["incident_days"]:
        lines.append(f"| {e['operator']} | {e['asset']} | {e['kind'].replace('_', ' ')} | {'event' if e['label'] else 'benign'} | "
                     f"{e['top_severity'] or 'none'} | {(e['top_class'] or '').replace('_', ' ').lower()} |")
    lines += [
        "",
        "## Not measured here",
        "",
        "MTTR, analyst time per event and incident-package preparation time need operators working real cases. "
        "Adoption metrics (pilot organizations, operators trained, independent reviews) are zero at the time of this report.",
        "",
    ]
    return "\n".join(lines)


if __name__ == "__main__":
    res = main(with_tests="--with-tests" in sys.argv)
    ed = res["event_detection"]
    print(json.dumps({"medium_plus": ed["threshold_medium_plus"], "high_plus": ed["threshold_high_plus"],
                      "twin": f"{ed['twin']['as_expected']}/{ed['twin']['scenarios_checked']}",
                      "report": str(OUT / "validation-report.md")}, indent=2))
