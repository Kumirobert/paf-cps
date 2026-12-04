"""Seeded synthetic BESS telemetry with labeled events.

Physics here is deliberately NOT the digital twin's model (pafcps/twin.py): the
generator uses a nonlinear open-circuit voltage, temperature-dependent
resistance, a diurnal ambient and sensor noise, so the twin is not validated
against itself. All data is synthetic; no real operator telemetry is used.

Outputs (in data/):
  operators.json                  operator and asset registry for seeding
  history_<op>.csv, labels_<op>.csv   4 days of labeled history per operator
  incident_<op>.csv               1 demo day per operator with scripted events
  benchmark.csv                   operator-independent labeled set (row labels)
"""
from __future__ import annotations

import argparse
import csv
import json
import math
import random
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from pathlib import Path

FIELDS = ["asset_name", "observed_at", "voltage_v", "current_a", "power_kw", "temperature_c",
          "state_of_charge_pct", "network_packet_count", "unauthorized_api_attempts", "command_count",
          "latency_ms", "system_status_code"]


@dataclass
class Event:
    kind: str            # command_abuse | stealth | cooling_failure | network_spike | sensor_dropout
    start: datetime
    minutes: int

    @property
    def end(self) -> datetime:
        return self.start + timedelta(minutes=self.minutes)

    @property
    def label(self) -> int | None:
        return {"command_abuse": 1, "stealth": 1, "cooling_failure": 1, "subtle_command": 1,
                "network_spike": 0, "grid_response": 0, "maintenance": 0}.get(self.kind)

    def window(self) -> tuple[datetime, datetime]:
        """Labeled window includes the cyber lead-in for attacks."""
        lead = {"command_abuse": 15, "stealth": 10, "subtle_command": 10}.get(self.kind, 0)
        return self.start - timedelta(minutes=lead), self.end


@dataclass
class AssetProfile:
    name: str
    rated_kw: float
    capacity_mwh: float
    ambient_c: float
    packets: float
    events: list[Event] = field(default_factory=list)


def scheduled_power(t: datetime, rated: float, soc: float) -> float:
    """Positive = discharge, negative = charge."""
    h = t.hour + t.minute / 60
    if soc > 93.5:                                        # EMS rebalances an over-full rack
        return 0.2 * rated
    if 1 <= h < 5 and soc < 92:
        return -0.7 * rated
    if 17 <= h < 21 and soc > 10:
        return 0.8 * rated
    return 0.0


def simulate(asset: AssetProfile, start: datetime, minutes: int, rng: random.Random, soc0: float = 55.0):
    soc, temp = soc0, asset.ambient_c + 4
    power_prev = 0.0
    reg = 0.0
    rows = []
    for i in range(minutes):
        t = start + timedelta(minutes=i)
        active = [e for e in asset.events if e.window()[0] <= t < e.end]
        kinds = {e.kind for e in active if e.start <= t < e.end}
        lead = {e.kind for e in active if t < e.start}

        reg = max(-0.03, min(0.03, reg + rng.gauss(0, 0.004)))
        target = scheduled_power(t, asset.rated_kw, soc) + reg * asset.rated_kw
        if soc >= 94:                                     # EMS never charges near full
            target = max(target, 0.0)
        if "command_abuse" in kinds:
            target = -1.3 * asset.rated_kw
        elif "stealth" in kinds:
            target = -1.12 * asset.rated_kw
        elif "subtle_command" in kinds:
            target = -1.03 * asset.rated_kw              # just inside the 105 % limit
        elif "grid_response" in kinds:
            target = 0.95 * asset.rated_kw               # legitimate fast frequency response
        # EMS ramp limiting applies to scheduled moves, not to injected or fast-response setpoints
        if not kinds & {"command_abuse", "stealth", "grid_response"}:
            step = 0.4 * asset.rated_kw
            target = max(power_prev - step, min(power_prev + step, target))
        power = target
        power_prev = power

        soc = max(0.0, min(100.0, soc - power / 60 / (asset.capacity_mwh * 1000) * 100))

        amb = asset.ambient_c + 4 * math.sin((t.hour + t.minute / 60 - 9) / 24 * 2 * math.pi)
        k = 0.035
        extra = 0.0
        if "cooling_failure" in kinds:
            k, extra = 0.004, 0.55
        if power < 0 and soc > 95:                        # overcharge heating, scales with charge current
            extra += 1.25 * (1 + (soc - 95) / 2) * min(1.0, abs(power) / asset.rated_kw / 0.5)
        joule = 0.3 * (power / asset.rated_kw) ** 2
        temp += joule + extra - k * (temp - amb) + rng.gauss(0, 0.04)

        ocv = 715 + 185 * (soc / 100) ** 0.8 + 8 * math.tanh((soc - 50) / 10)
        r = 0.018 * (1 + 0.012 * (25 - temp))
        current = power * 1000 / ocv
        voltage = ocv - current * r + rng.gauss(0, 0.6)
        current = power * 1000 / voltage

        packets = rng.gauss(asset.packets, asset.packets * 0.05)
        latency = rng.gauss(24, 3)
        unauth = 1 if rng.random() < 0.002 else 0
        commands = 1 if abs(target - scheduled_power(t - timedelta(minutes=1), asset.rated_kw, soc)) > 0.3 * asset.rated_kw and rng.random() < 0.5 else (1 if rng.random() < 0.02 else 0)
        if "network_spike" in kinds:
            packets *= rng.uniform(3.5, 5.0)
            latency *= rng.uniform(2.5, 3.5)
        if "command_abuse" in lead or "command_abuse" in kinds:
            if "command_abuse" in lead:
                unauth = rng.randint(3, 12)
                packets *= 1.3
            commands = rng.randint(8, 25) if (t >= next(e.start for e in active if e.kind == "command_abuse") - timedelta(minutes=3)) else commands
        if "stealth" in lead or "stealth" in kinds:
            if "stealth" in lead:
                unauth = rng.choice([0, 1, 2])
            commands = rng.randint(3, 6) if "stealth" in lead else commands
        if "subtle_command" in lead or "subtle_command" in kinds:
            unauth = rng.choice([0, 0, 1]) if "subtle_command" in lead else unauth
            commands = rng.randint(1, 3)
        if "grid_response" in kinds and t == next(e.start for e in active if e.kind == "grid_response"):
            commands = 1
        if "maintenance" in kinds:
            commands = rng.randint(6, 10)

        row = {
            "asset_name": asset.name,
            "observed_at": t.isoformat().replace("+00:00", "Z"),
            "voltage_v": round(voltage, 2), "current_a": round(current, 2), "power_kw": round(power, 2),
            "temperature_c": round(temp, 3), "state_of_charge_pct": round(soc, 3),
            "network_packet_count": int(packets), "unauthorized_api_attempts": unauth,
            "command_count": commands, "latency_ms": int(latency), "system_status_code": "OK",
        }
        if "sensor_dropout" in kinds:
            row["temperature_c"] = ""
            row["voltage_v"] = ""
            row["system_status_code"] = "SENSOR_TIMEOUT"
        rows.append(row)
    return rows


OPERATORS = [
    {"key": "gulf", "company_name": "Gulf Coast Storage (synthetic)", "region_zone": "TX-South",
     "compliance_tier": "NERC CIP Medium", "rated_kw": 2000, "capacity_mwh": 8, "ambient_c": 29,
     "packets": 1200, "history_attack": "command_abuse"},
    {"key": "prairie", "company_name": "Prairie Grid Storage (synthetic)", "region_zone": "MISO-North",
     "compliance_tier": "NERC CIP Low", "rated_kw": 1500, "capacity_mwh": 6, "ambient_c": 16,
     "packets": 900, "history_attack": "cooling_failure"},
    {"key": "mountain", "company_name": "Mountain West Storage (synthetic)", "region_zone": "WECC-Mountain",
     "compliance_tier": "NERC CIP Low", "rated_kw": 1000, "capacity_mwh": 4, "ambient_c": 21,
     "packets": 700, "history_attack": "stealth"},
]

HISTORY_START = datetime(2026, 11, 26, tzinfo=timezone.utc)
INCIDENT_START = datetime(2026, 12, 1, tzinfo=timezone.utc)


def at(day: datetime, hh: int, mm: int, add_days: int = 0) -> datetime:
    return day + timedelta(days=add_days, hours=hh, minutes=mm)


def write_csv(path: Path, rows: list[dict], fields: list[str]) -> None:
    with path.open("w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=fields)
        w.writeheader()
        w.writerows(rows)


def history_events(kind: str, rng: random.Random, asset_idx: int) -> list[Event]:
    events = []
    for d in range(4):
        if (d + asset_idx) % 2 == 0:
            if kind == "cooling_failure":
                events.append(Event(kind, at(HISTORY_START, rng.choice([13, 18, 19]), rng.randint(0, 40), d), rng.randint(40, 70)))
            else:
                events.append(Event(kind, at(HISTORY_START, 5, rng.randint(5, 20), d), rng.randint(15, 25)))
        if (d + asset_idx) % 3 == 1:
            events.append(Event("network_spike", at(HISTORY_START, rng.randint(9, 15), rng.randint(0, 50), d), rng.randint(8, 14)))
    return events


def labels_for(asset: AssetProfile) -> list[dict]:
    out = []
    for e in asset.events:
        if e.label is None:
            continue
        s, t = e.window()
        out.append({"asset_name": asset.name, "window_start": s.isoformat().replace("+00:00", "Z"),
                    "window_end": t.isoformat().replace("+00:00", "Z"), "label": e.label, "event_kind": e.kind})
    return out


def main(out_dir: Path, seed: int) -> None:
    out_dir.mkdir(parents=True, exist_ok=True)
    rng = random.Random(seed)
    registry = []
    for op in OPERATORS:
        assets = [
            {"asset_name": f"BESS-{op['key'][0].upper()}{i}", "asset_type": "BESS_INVERTER",
             "rated_power_kw": op["rated_kw"], "capacity_mwh": op["capacity_mwh"], "scada_protocol": "Modbus/TCP",
             "firmware_version": "INV-4.2.1"} for i in (1, 2)
        ] + [
            {"asset_name": f"GW-{op['key'][0].upper()}1", "asset_type": "SCADA_GATEWAY", "rated_power_kw": None,
             "capacity_mwh": None, "scada_protocol": "DNP3", "firmware_version": "GW-2.8.0"},
            {"asset_name": f"RTU-{op['key'][0].upper()}1", "asset_type": "SUBSTATION_RTU", "rated_power_kw": None,
             "capacity_mwh": None, "scada_protocol": "IEC 61850", "firmware_version": "RTU-7.1.3"},
        ]
        registry.append({k: op[k] for k in ("key", "company_name", "region_zone", "compliance_tier")} | {"assets": assets})

        hist_rows, hist_labels, inc_rows, inc_labels = [], [], [], []
        for idx, a in enumerate(assets[:2]):
            prof = AssetProfile(a["asset_name"], op["rated_kw"], op["capacity_mwh"], op["ambient_c"], op["packets"])
            prof.events = history_events(op["history_attack"], rng, idx)
            prof.events.append(Event("sensor_dropout", at(HISTORY_START, 10, 30, 2 + idx), 12))
            hist_rows += simulate(prof, HISTORY_START, 4 * 24 * 60, rng)
            hist_labels += labels_for(prof)

            inc = AssetProfile(a["asset_name"], op["rated_kw"], op["capacity_mwh"], op["ambient_c"], op["packets"])
            if idx == 1:
                main_kind = {"gulf": "command_abuse", "prairie": "cooling_failure", "mountain": "stealth"}[op["key"]]
                start = at(INCIDENT_START, 18, 10) if main_kind == "cooling_failure" else at(INCIDENT_START, 5, 10)
                inc.events.append(Event(main_kind, start, 25 if main_kind != "cooling_failure" else 60))
                inc.events.append(Event("sensor_dropout", at(INCIDENT_START, 15, 0), 12))
            else:
                inc.events.append(Event("network_spike", at(INCIDENT_START, 12, 0), 10))
            inc_rows += simulate(inc, INCIDENT_START, 24 * 60, rng)
            inc_labels += labels_for(inc)

        write_csv(out_dir / f"history_{op['key']}.csv", hist_rows, FIELDS)
        write_csv(out_dir / f"labels_{op['key']}.csv", hist_labels,
                  ["asset_name", "window_start", "window_end", "label", "event_kind"])
        write_csv(out_dir / f"incident_{op['key']}.csv", inc_rows, FIELDS)
        write_csv(out_dir / f"labels_incident_{op['key']}.csv", inc_labels,
                  ["asset_name", "window_start", "window_end", "label", "event_kind"])

    (out_dir / "operators.json").write_text(json.dumps(registry, indent=2))

    # Benchmark: independent seed, all event kinds on every profile, row-level labels.
    # Event list is written too, so validation can score detection per event.
    brng = random.Random(seed + 1000)
    bench, bench_events = [], []
    for j, (rated, cap, amb, pk) in enumerate([(1800, 7, 25, 1000), (1200, 5, 12, 800), (2500, 10, 33, 1500)]):
        for split, day0 in (("train", datetime(2026, 10, 1, tzinfo=timezone.utc)), ("test", datetime(2026, 10, 10, tzinfo=timezone.utc))):
            prof = AssetProfile(f"BENCH-{j}", rated, cap, amb, pk)
            for d in range(3):
                prof.events += [
                    Event(["command_abuse", "stealth", "cooling_failure"][(d + j) % 3],
                          at(day0, 5 if (d + j) % 3 != 2 else 18, brng.randint(5, 25), d), brng.randint(15, 45)),
                    Event("network_spike", at(day0, brng.randint(9, 11), brng.randint(0, 50), d), brng.randint(8, 14)),
                    # harder cases: an attack that stays inside every limit, and two benign look-alikes
                    Event(["subtle_command", "grid_response", "maintenance"][(d + j) % 3],
                          at(day0, brng.randint(13, 15), brng.randint(0, 40), d), brng.randint(12, 20)),
                ]
            bench_events += [{"asset_name": prof.name, "split": split, "event_kind": e.kind, "label": e.label,
                              "event_start": e.start.isoformat().replace("+00:00", "Z"),
                              "window_start": e.window()[0].isoformat().replace("+00:00", "Z"),
                              "window_end": e.end.isoformat().replace("+00:00", "Z")} for e in prof.events]
            for r in simulate(prof, day0, 3 * 24 * 60, brng):
                t = datetime.fromisoformat(r["observed_at"].replace("Z", "+00:00"))
                lab = 0
                for e in prof.events:
                    s, en = e.window()
                    if e.label == 1 and s <= t < en:
                        lab = 1
                bench.append(r | {"rated_power_kw": rated, "capacity_mwh": cap, "split": split, "label": lab})
    write_csv(out_dir / "benchmark.csv", bench, FIELDS + ["rated_power_kw", "capacity_mwh", "split", "label"])
    write_csv(out_dir / "benchmark_events.csv", bench_events,
              ["asset_name", "split", "event_kind", "label", "event_start", "window_start", "window_end"])
    print(f"wrote synthetic data to {out_dir}")


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("--out", type=Path, default=Path(__file__).resolve().parents[1] / "data")
    p.add_argument("--seed", type=int, default=20261207)
    a = p.parse_args()
    main(a.out, a.seed)
