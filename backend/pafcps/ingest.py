"""M2 ingestion: CSV/JSON telemetry imports and manual entry, with provenance and
data-quality checks. Live protocol connections are out of scope by design."""
from __future__ import annotations

import csv
import hashlib
import io
import json
from datetime import datetime, timedelta

from .db import PgArray, Tx
from .detection import detect_run
from .features import operating_state

NUMERIC = ["voltage_v", "current_a", "power_kw", "temperature_c", "state_of_charge_pct", "latency_ms"]
INTEGER = ["network_packet_count", "unauthorized_api_attempts", "command_count"]
REQUIRED_COLUMNS = {"asset_name", "observed_at"}
BOUNDS = {"temperature_c": (-40, 200), "state_of_charge_pct": (0, 100), "voltage_v": (0, 2000)}


class ImportError_(ValueError):
    pass


def parse_ts(s: str) -> datetime:
    ts = datetime.fromisoformat(s.strip().replace("Z", "+00:00"))
    if ts.tzinfo is None:
        raise ValueError("timestamp lacks a timezone")
    return ts


def read_records(filename: str, content: bytes) -> list[dict]:
    text = content.decode("utf-8-sig")
    if filename.lower().endswith(".json"):
        data = json.loads(text)
        if not isinstance(data, list):
            raise ImportError_("JSON import must be a list of readings")
        return data
    reader = csv.DictReader(io.StringIO(text))
    missing = REQUIRED_COLUMNS - set(reader.fieldnames or [])
    if missing:
        raise ImportError_(f"missing required columns: {', '.join(sorted(missing))}")
    return list(reader)


def import_telemetry(tx: Tx, operator_id, user_id, actor: str, filename: str, content: bytes,
                     run_detection: bool = True) -> dict:
    sha = hashlib.sha256(content).hexdigest()
    records = read_records(filename, content)
    assets = {a["asset_name"]: a for a in tx.all("SELECT asset_id, asset_name FROM grid_assets WHERE operator_id = %(op)s",
                                                 {"op": operator_id})}
    run = tx.one("""INSERT INTO ingestion_runs(operator_id, source_name, source_sha256, row_count, created_by)
                    VALUES (%(op)s, %(n)s, %(h)s, %(c)s, %(u)s) RETURNING run_id""",
                 {"op": operator_id, "n": filename, "h": sha, "c": len(records), "u": user_id})
    run_id = run["run_id"]
    accepted, rejected, issues = [], 0, []
    last_seen: dict[str, datetime] = {}
    for i, rec in enumerate(records, start=2):
        name = (rec.get("asset_name") or "").strip()
        asset = assets.get(name)
        if asset is None:
            rejected += 1
            issues.append({"asset_id": None, "t": None, "type": "unknown_asset", "d": f"line {i}: asset '{name}' is not registered for this operator"})
            continue
        try:
            ts = parse_ts(str(rec["observed_at"]))
        except Exception as exc:  # noqa: BLE001
            rejected += 1
            issues.append({"asset_id": asset["asset_id"], "t": None, "type": "bad_timestamp", "d": f"line {i}: {exc}"})
            continue
        row = {"operator_id": operator_id, "asset_id": asset["asset_id"], "observed_at": ts,
               "system_status_code": (rec.get("system_status_code") or None), "source_hash": sha, "run": run_id}
        flags = []
        for k in NUMERIC + INTEGER:
            v = rec.get(k)
            if v in (None, ""):
                row[k] = None
                if k in NUMERIC[:5]:
                    flags.append(f"missing:{k}")
                continue
            try:
                row[k] = int(float(v)) if k in INTEGER else float(v)
            except ValueError:
                row[k] = None
                flags.append(f"unparseable:{k}")
        for k, (lo, hi) in BOUNDS.items():
            if row.get(k) is not None and not lo <= row[k] <= hi:
                flags.append(f"out_of_sensor_range:{k}")
                row[k] = None
        prev = last_seen.get(name)
        if prev is not None:
            if ts <= prev:
                flags.append("non_increasing_timestamp")
            elif ts - prev > timedelta(minutes=5):
                issues.append({"asset_id": asset["asset_id"], "t": ts, "type": "timestamp_gap",
                               "d": f"{name}: {int((ts - prev).total_seconds() // 60)} minute gap before {ts.isoformat()}"})
        last_seen[name] = ts
        row["operating_state"] = operating_state(row.get("power_kw"))
        row["flags"] = PgArray(flags)
        accepted.append(row)

    tx.many("""INSERT INTO telemetry_inbound_logs(operator_id, asset_id, observed_at, voltage_v, current_a, power_kw,
                 temperature_c, state_of_charge_pct, network_packet_count, unauthorized_api_attempts, command_count,
                 latency_ms, system_status_code, operating_state, data_quality_flags, source_hash, ingestion_run_id)
               VALUES (%(operator_id)s, %(asset_id)s, %(observed_at)s, %(voltage_v)s, %(current_a)s, %(power_kw)s,
                 %(temperature_c)s, %(state_of_charge_pct)s, %(network_packet_count)s, %(unauthorized_api_attempts)s,
                 %(command_count)s, %(latency_ms)s, %(system_status_code)s, %(operating_state)s, %(flags)s,
                 %(source_hash)s, %(run)s)""", accepted)
    for it in issues:
        tx.run("""INSERT INTO data_quality_issues(operator_id, asset_id, ingestion_run_id, observed_at, issue_type, detail)
                  VALUES (%(op)s, %(a)s, %(r)s, %(t)s, %(ty)s, %(d)s)""",
               {"op": operator_id, "a": it["asset_id"], "r": run_id, "t": it["t"], "ty": it["type"], "d": it["d"]})
    tx.run("UPDATE ingestion_runs SET accepted_count = %(a)s, rejected_count = %(r)s WHERE run_id = %(id)s",
           {"a": len(accepted), "r": rejected, "id": run_id})
    tx.audit(actor, "telemetry.imported", "ingestion_run", run_id,
             {"source": filename, "sha256": sha, "accepted": len(accepted), "rejected": rejected}, operator_id)
    result = {"run_id": str(run_id), "source_sha256": sha, "rows": len(records), "accepted": len(accepted),
              "rejected": rejected, "issues": len(issues)}
    if run_detection and accepted:
        result["detection"] = detect_run(tx, operator_id, run_id, actor)
    return result


def import_labels(tx: Tx, operator_id, actor: str, filename: str, content: bytes) -> dict:
    """Analyst-confirmed incident history. Stays inside the tenant."""
    assets = {a["asset_name"]: a["asset_id"] for a in tx.all(
        "SELECT asset_id, asset_name FROM grid_assets WHERE operator_id = %(op)s", {"op": operator_id})}
    rows = []
    for rec in csv.DictReader(io.StringIO(content.decode("utf-8-sig"))):
        if rec["asset_name"] not in assets:
            raise ImportError_(f"unknown asset {rec['asset_name']}")
        rows.append({"op": operator_id, "a": assets[rec["asset_name"]], "s": parse_ts(rec["window_start"]),
                     "e": parse_ts(rec["window_end"]), "l": int(rec["label"])})
    tx.many("""INSERT INTO training_labels(operator_id, asset_id, window_start, window_end, label, source)
               VALUES (%(op)s, %(a)s, %(s)s, %(e)s, %(l)s, 'imported_history')""", rows)
    tx.audit(actor, "labels.imported", "training_labels", filename,
             {"count": len(rows), "sha256": hashlib.sha256(content).hexdigest()}, operator_id)
    return {"labels": len(rows)}
