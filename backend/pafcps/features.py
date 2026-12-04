"""Cyber-physical feature construction (feature schema v1).

One feature vector per telemetry row, built from the asset's ordered series.
Used identically by detection, local federated training and benchmark validation.
"""
from __future__ import annotations

import math
from datetime import datetime
from statistics import median
from typing import Iterable

FEATURE_SCHEMA_VERSION = "v1"
FEATURE_NAMES = [
    "d_temperature_c_per_min",   # thermal rate of rise
    "abs_power_frac",            # |power| / rating
    "abs_d_power_frac_per_min",  # ramp as a fraction of rating
    "soc_frac",                  # state of charge 0..1
    "log_unauth_15m",            # unauthorized API attempts, trailing 15 min
    "log_commands_15m",          # control commands, trailing 15 min
    "packet_ratio",              # packets vs the asset's median
    "temp_over_25",              # temperature above 25 C
]
TRAILING_MIN = 15


def _f(v):
    if v is None or v == "":
        return None
    return float(v)


def operating_state(power_kw: float | None) -> str | None:
    if power_kw is None:
        return None
    if power_kw < -0.02 * 1000:
        return "charging"
    if power_kw > 0.02 * 1000:
        return "discharging"
    return "idle"


def enrich(rows: list[dict], rated_power_kw: float | None, capacity_mwh: float | None,
           packet_median: float | None = None) -> list[dict]:
    """Return rows (sorted by time) with derived rates, trailing cyber sums and features.

    `rows` need: observed_at (datetime), the telemetry fields. Missing inputs give
    None features, which downstream treats as abstain.
    """
    rows = sorted(rows, key=lambda r: r["observed_at"])
    pk = [float(r["network_packet_count"]) for r in rows if r.get("network_packet_count") not in (None, "")]
    pmed = packet_median or (median(pk) if pk else None)
    out = []
    window: list[tuple[datetime, int, int]] = []
    prev = None
    for r in rows:
        e = dict(r)
        for k in ("voltage_v", "current_a", "power_kw", "temperature_c", "state_of_charge_pct", "latency_ms"):
            e[k] = _f(r.get(k))
        for k in ("network_packet_count", "unauthorized_api_attempts", "command_count"):
            v = _f(r.get(k))
            e[k] = int(v) if v is not None else None
        e["rated_power_kw"] = rated_power_kw
        e["capacity_mwh"] = capacity_mwh
        e["operating_state"] = operating_state(e["power_kw"])
        dt_min = None
        if prev is not None:
            dt_min = (e["observed_at"] - prev["observed_at"]).total_seconds() / 60
        for k in ("temperature_c", "power_kw", "state_of_charge_pct"):
            dk = f"d_{k}_per_min"
            if prev is not None and dt_min and 0 < dt_min <= 5 and e[k] is not None and prev[k] is not None:
                e[dk] = (e[k] - prev[k]) / dt_min
            else:
                e[dk] = None
        window.append((e["observed_at"], e["unauthorized_api_attempts"] or 0, e["command_count"] or 0))
        while (e["observed_at"] - window[0][0]).total_seconds() > TRAILING_MIN * 60:
            window.pop(0)
        e["unauth_15m"] = sum(w[1] for w in window)
        e["commands_15m"] = sum(w[2] for w in window)
        e["packet_ratio"] = (e["network_packet_count"] / pmed) if (pmed and e["network_packet_count"] is not None) else None
        e["features"] = vector(e)
        out.append(e)
        prev = e
    return out


def vector(e: dict) -> list[float] | None:
    rated = e.get("rated_power_kw")
    need = [e.get("d_temperature_c_per_min"), e.get("power_kw"), e.get("d_power_kw_per_min"),
            e.get("state_of_charge_pct"), e.get("temperature_c"), e.get("packet_ratio"), rated]
    if any(v is None for v in need) or not rated:
        return None
    return [
        e["d_temperature_c_per_min"],
        abs(e["power_kw"]) / rated,
        abs(e["d_power_kw_per_min"]) / rated,
        e["state_of_charge_pct"] / 100,
        math.log1p(e["unauth_15m"]),
        math.log1p(e["commands_15m"]),
        e["packet_ratio"],
        e["temperature_c"] - 25,
    ]


def matrix(rows: Iterable[dict]) -> tuple[list[list[float]], list[int]]:
    X, idx = [], []
    for i, r in enumerate(rows):
        if r.get("features") is not None:
            X.append(r["features"])
            idx.append(i)
    return X, idx
