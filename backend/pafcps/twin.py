"""M5 digital twin: simplified BESS electrical + thermal model.

Model scope (stated so nobody mistakes it for a utility-grade twin):
  * state of charge from power and capacity (coulomb counting)
  * DC voltage = linear open-circuit voltage - I x R (constant R)
  * lumped thermal node: joule heating ~ (P/rating)^2, Newton cooling to a
    constant ambient, plus an overcharge heating term above 95 % SOC
  * attacker assumption: an injected setpoint persists unless the candidate
    mitigation changes it
The twin never actuates anything. Its output is a classification of a
candidate response: STABLE, UNSAFE or INCONCLUSIVE. Only STABLE may be
recommended to a human reviewer.
"""
from __future__ import annotations

import time
from dataclasses import dataclass

SIMULATOR_VERSION = "bess-ecm-lumped-0.3"
HORIZON_MIN = 30
LIMITS = {"temperature_c": 45.0, "temperature_hard_c": 60.0, "soc_min": 5.0, "soc_max": 95.0,
          "power_frac": 1.05, "voltage_min": 700.0, "voltage_max": 950.0}
ASSUMPTIONS = {
    "ambient_c": "taken from the asset's median temperature over the prior day, else 25 C",
    "cooling_coefficient_per_min": 0.03,
    "joule_heating_c_per_min_at_rating": 0.3,
    "overcharge_heating": "1.2 C/min x (1 + (SOC-95)/2) while charging above 95 % SOC",
    "attacker_setpoint": "persists unless the mitigation changes the setpoint",
    "unexplained_heating": "observed minus modeled heating over the prior 5 readings, carried forward unchanged",
    "resolution_min": 1,
    "horizon_min": HORIZON_MIN,
    "fidelity": "simplified; not validated against field data",
}


@dataclass
class TwinState:
    power_kw: float
    soc_pct: float
    temperature_c: float
    voltage_v: float | None
    rated_power_kw: float
    capacity_mwh: float
    ambient_c: float = 25.0
    unexplained_heat_c_per_min: float = 0.0


def _model_dT(p: float, soc: float, temp: float, rated: float, ambient: float) -> float:
    heat = 0.3 * (p / rated) ** 2
    if p < 0 and soc > 95:
        heat += 1.2 * (1 + (soc - 95) / 2) * min(1.0, abs(p) / rated / 0.5)
    return heat - 0.03 * (temp - ambient)


def estimate_unexplained_heat(recent: list[dict], rated: float, ambient: float) -> float:
    """Mean of observed minus modeled temperature change over recent readings.

    A positive residual means heating the twin cannot explain from power and
    SOC (e.g. a cooling fault). It is carried forward unchanged in every
    scenario, because no catalogued cyber mitigation addresses it.
    """
    res = []
    for prev, cur in zip(recent, recent[1:]):
        if None in (prev.get("temperature_c"), cur.get("temperature_c"), prev.get("power_kw"), prev.get("state_of_charge_pct")):
            continue
        dt = (cur["observed_at"] - prev["observed_at"]).total_seconds() / 60
        if not 0 < dt <= 5:
            continue
        observed = (cur["temperature_c"] - prev["temperature_c"]) / dt
        res.append(observed - _model_dT(prev["power_kw"], prev["state_of_charge_pct"], prev["temperature_c"], rated, ambient))
    if len(res) < 3:
        return 0.0
    return max(0.0, round(sum(res) / len(res), 3))


def _schedule_power(state: TwinState) -> float:
    if state.soc_pct > 93.5:
        return 0.2 * state.rated_power_kw
    return 0.0


def simulate(state: TwinState, effect: dict) -> dict:
    t0 = time.perf_counter()
    rated = state.rated_power_kw
    p, soc, temp = state.power_kw, state.soc_pct, state.temperature_c
    traj = []
    violated: set[str] = set()
    mode = effect.get("power_mode", "hold_current")
    ramp = effect.get("ramp_frac_per_min", 1.0) * rated
    for minute in range(1, HORIZON_MIN + 1):
        if mode == "hold_current":
            target = state.power_kw
        elif mode == "schedule":
            target = _schedule_power(TwinState(p, soc, temp, None, rated, state.capacity_mwh))
        elif mode == "zero":
            target = 0.0
        elif mode == "fixed":
            target = effect.get("power_frac", 0.0) * rated
        else:
            raise ValueError(f"unknown power_mode {mode}")
        p = max(p - ramp, min(p + ramp, target))
        soc = max(0.0, min(100.0, soc - p / 60 / (state.capacity_mwh * 1000) * 100))
        temp += _model_dT(p, soc, temp, rated, state.ambient_c) + state.unexplained_heat_c_per_min
        ocv = 720 + 1.9 * soc
        voltage = ocv - (p * 1000 / ocv) * 0.02
        traj.append({"minute": minute, "power_kw": round(p, 1), "soc_pct": round(soc, 2),
                     "temperature_c": round(temp, 2), "voltage_v": round(voltage, 1)})
        if temp > LIMITS["temperature_hard_c"]:
            violated.add("temperature_hard_limit")
        if abs(p) > LIMITS["power_frac"] * rated:
            violated.add("power_within_rating")
        if not LIMITS["voltage_min"] <= voltage <= LIMITS["voltage_max"]:
            violated.add("dc_voltage_band")
        if soc < LIMITS["soc_min"] - 2 or soc > max(99.0, state.soc_pct + 0.5):
            violated.add("soc_extreme")

    end = traj[-1]
    peak = max(x["temperature_c"] for x in traj)
    trend = traj[-1]["temperature_c"] - traj[-6]["temperature_c"]
    if peak > state.temperature_c + 3.0 and peak > LIMITS["temperature_c"]:
        violated.add("temperature_rising_above_limit")
    if end["temperature_c"] > LIMITS["temperature_c"] and trend >= 0:
        violated.add("temperature_not_recovering")

    if violated:
        result = "UNSAFE"
    elif end["temperature_c"] > LIMITS["temperature_c"] or not (LIMITS["soc_min"] <= end["soc_pct"] <= 97):
        result = "INCONCLUSIVE"     # recovering but not back inside the envelope within the horizon
    else:
        result = "STABLE"
    return {
        "simulator_version": SIMULATOR_VERSION,
        "result": result,
        "violated_constraints": sorted(violated),
        "trajectory": traj,
        "summary": {"peak_temperature_c": round(peak, 2), "end_temperature_c": end["temperature_c"],
                    "end_soc_pct": end["soc_pct"], "end_power_kw": end["power_kw"]},
        "runtime_ms": int((time.perf_counter() - t0) * 1000),
    }


def initial_state(row: dict, rated: float, capacity: float, ambient: float,
                  recent: list[dict] | None = None) -> TwinState | None:
    """None when inputs are missing: the simulation is then recorded as INCONCLUSIVE."""
    if row.get("power_kw") is None or row.get("state_of_charge_pct") is None or row.get("temperature_c") is None:
        return None
    return TwinState(float(row["power_kw"]), float(row["state_of_charge_pct"]), float(row["temperature_c"]),
                     float(row["voltage_v"]) if row.get("voltage_v") is not None else None,
                     float(rated), float(capacity), ambient,
                     estimate_unexplained_heat(recent or [], float(rated), ambient))
