# Reproducing PAF-CPS from this repository

For an independent reviewer. You need Docker, or Python 3.12, Node 22 and PostgreSQL 16. Nothing here needs network access beyond package registries, and nothing needs help from the developers.

## 1. Run the demo (Docker)

```bash
git clone https://github.com/Kumirobert/paf-cps && cd paf-cps
docker compose up --build
```

Open http://localhost:8000. Expected: the landing page with the Gulf Coast incident chart. Sign in with username `robert`, password `paf-cps-demo` (the local default when `.env` sets no passwords).

Expected in the workspace:

| Where | What you should see |
| --- | --- |
| Overview | 3 open cases (2 critical, 1 high); 9 alerts; audit chain intact |
| Alerts | Critical cyber-physical alerts on BESS-G2 and BESS-M2; high physical on BESS-P2; 3 low network spikes; 3 data-quality dropouts |
| Gulf case | Local safe mode and revert-to-schedule STABLE; restrict session and rapid discharge UNSAFE |
| Prairie case | No STABLE option, with an instruction to escalate |
| Federated learning, Run a round (Secure) | 3 masked updates combined; candidate F1 about 0.66 vs 0.49 |
| Same, with faulty participant | Round discarded: aggregate norm exceeds the clip bound |

## 2. Run the checks (without Docker)

```bash
createdb pafcps
pip install -r backend/requirements.txt
make data            # regenerates data/; `git diff data/` should show nothing
make acceptance      # 39 tests; resets the database
make validate        # writes docs/validation/; compare with the committed report
```

`make data` is deterministic (seed 20261207). The validation report's numbers should match the committed `docs/validation/validation-report.md`, apart from timestamps and runtimes.

## 3. Walk one case end to end

1. Sign in as `analyst.gulf@paf-cps.demo`. Open the Gulf case, assign it to yourself, submit for decision.
2. Sign in as `approver.gulf@paf-cps.demo`. Try to approve **Rapid discharge**: refused because it is UNSAFE. Approve **Fail over to local safe mode**.
3. As the analyst, record the action at 05:36 UTC on Dec 1, 2026, then verify. Expected: passed, with the last 15 minutes inside every rule.
4. As the approver, close the case. Export the evidence package and check the manifest hashes:

```bash
unzip -o paf-cps-evidence-*.zip -d pkg && cd pkg && python3 - <<'EOF'
import hashlib, json
m = json.load(open("manifest.json"))
print(all(hashlib.sha256(open(f, "rb").read()).hexdigest() == h for f, h in m["files"].items()))
EOF
```

Expected output: `True`.

## 4. What to report

Record anything that differs from the expectations above, the commit you checked (`git rev-parse HEAD`), and your environment. Limitations to weigh are listed in the README and in `docs/validation/validation-report.md`.
