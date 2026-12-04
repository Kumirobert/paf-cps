#!/usr/bin/env python3
"""End-to-end smoke test against a running PAF-CPS demo.

Usage:  python3 scripts/smoke_test.py [BASE_URL] [--federation]
        BASE_URL defaults to http://localhost:8000.
        --federation also runs one secure federated round through the participant services
        (it adds a round to the demo's history, so testers normally leave it off).

Standard library only, so a tester can run it without installing anything. Exit code 0 means every check passed.
"""
from __future__ import annotations

import json
import os
import sys
import time
import urllib.error
import urllib.request

BASE = next((a for a in sys.argv[1:] if not a.startswith("--")), "http://localhost:8000").rstrip("/")
RUN_FEDERATION = "--federation" in sys.argv
PASSWORD = os.getenv("PAFCPS_DEMO_PASSWORD") or "paf-cps-demo"
OWNER_PASSWORD = os.getenv("PAFCPS_OWNER_PASSWORD") or PASSWORD
results: list[tuple[bool, str]] = []


def call(method: str, path: str, token: str | None = None, body: dict | None = None, raw: bool = False):
    req = urllib.request.Request(BASE + path, method=method, data=json.dumps(body).encode() if body is not None else None)
    req.add_header("Content-Type", "application/json")
    if token:
        req.add_header("Authorization", f"Bearer {token}")
    with urllib.request.urlopen(req, timeout=180) as r:
        data = r.read()
        return data.decode() if raw else json.loads(data or b"null")


def check(name: str, fn) -> None:
    try:
        detail = fn()
        results.append((True, name + (f": {detail}" if detail else "")))
    except Exception as exc:  # noqa: BLE001 - every failure is reported, none stops the run
        msg = exc.read().decode()[:200] if isinstance(exc, urllib.error.HTTPError) else str(exc)
        results.append((False, f"{name}: {msg}"))


def login(email: str) -> str:
    pw = OWNER_PASSWORD if email.startswith("robert") else PASSWORD
    return call("POST", "/api/auth/login", body={"email": email, "password": pw})["token"]


def wait_until_up() -> None:
    for _ in range(90):
        try:
            call("GET", "/api/system")
            return
        except Exception:  # noqa: BLE001
            time.sleep(2)
    raise SystemExit(f"PAF-CPS did not answer at {BASE} within 3 minutes")


def main() -> int:
    wait_until_up()
    state: dict = {}

    def system():
        s = call("GET", "/api/system")
        assert s["control_actions_enabled"] is False, "control actions must stay disabled"
        return f"version {s['version']}, {s['env']} mode, {s['data']}"
    check("API answers and cannot send commands to equipment", system)

    def pages():
        html = call("GET", "/", raw=True)
        assert '<div id="root">' in html, "frontend not served"
        return "home page and app shell served"
    check("Web interface is served", pages)

    def admin_login():
        state["admin"] = login("robert@paf-cps.demo")
    check("Product owner can sign in", admin_login)

    def tester_login():
        tok = login("tester")
        me = call("GET", "/api/me", tok)
        assert me["role"] == "tester" and "users" not in me["permissions"], me
        return "signed in by username; cannot manage accounts"
    check("Invited tester can sign in with a username", tester_login)

    def bad_login():
        try:
            call("POST", "/api/auth/login", body={"email": "robert@paf-cps.demo", "password": "wrong-password"})
        except urllib.error.HTTPError as exc:
            assert exc.code == 401, f"expected 401, got {exc.code}"
            return "rejected with 401"
        raise AssertionError("a wrong password was accepted")
    check("Wrong password is rejected", bad_login)

    def alerts():
        rows = call("GET", "/api/anomalies", state["admin"])
        crit = [a for a in rows if a.get("severity") == "critical"]
        assert crit, "no critical alert in the demo data"
        return f"{len(rows)} alerts, {len(crit)} critical"
    check("Demo alerts are present", alerts)

    def cases():
        rows = call("GET", "/api/cases", state["admin"])
        assert any("Gulf Coast" in c["company_name"] for c in rows), "no Gulf Coast case"
        state["gulf_case"] = next(c["case_id"] for c in rows if "Gulf Coast" in c["company_name"])
        return f"{len(rows)} cases"
    check("Cases were opened from the alerts", cases)

    def case_detail():
        c = call("GET", f"/api/cases/{state['gulf_case']}", state["admin"])
        sims = c.get("simulations") or c.get("twin") or []
        results_ = sorted({s.get("simulation_result") for s in sims})
        assert "STABLE" in results_ and "UNSAFE" in results_, f"expected STABLE and UNSAFE responses, got {results_}"
        return "battery model marked responses STABLE and UNSAFE"
    check("Gulf Coast case has tested responses", case_detail)

    def isolation():
        tok = login("analyst.prairie@paf-cps.demo")
        rows = call("GET", "/api/cases", tok)
        others = [c["company_name"] for c in rows if "Prairie" not in c["company_name"]]
        assert not others, f"Prairie analyst can see {others}"
        return f"sees {len(rows)} Prairie case(s) and nothing else"
    check("An operator's analyst sees only their own operator", isolation)

    def my_work():
        tok = login("approver.gulf@paf-cps.demo")
        w = call("GET", "/api/my-work", tok)
        return f"{w['total']} item(s) waiting for the Gulf supervisor"
    check("My work page loads", my_work)

    def audit():
        v = call("GET", "/api/audit/verify", state["admin"])
        assert v["intact"], f"audit chain broken at entry {v['first_bad_entry']}"
        return f"{v['entries_checked']} entries, chain intact"
    check("Audit trail is intact", audit)

    def docs():
        g = call("GET", "/api/guide", state["admin"], raw=True)
        r = call("GET", "/api/validation", state["admin"])
        assert g.startswith("#") and r["report"], "guide or validation report missing"
        return "guide and validation report available"
    check("Guide and validation pages have content", docs)

    if RUN_FEDERATION:
        def federation():
            r = call("POST", "/api/federation/rounds", state["admin"], {"mode": "secure"})
            assert r["accepted"] >= 2 and not r["discarded"], f"round {r['status']}: {r['discarded']}"
            return f"round {r['round_id']} {r['status']}, {r['accepted']} participants, F1 change {r['metrics'].get('f1_change')}"
        check("Secure federated round runs through the participant services", federation)

    print(f"\nPAF-CPS smoke test against {BASE}\n")
    for ok, name in results:
        print(f"  {'PASS' if ok else 'FAIL'}  {name}")
    failed = sum(not ok for ok, _ in results)
    print(f"\n{len(results) - failed} passed, {failed} failed")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
