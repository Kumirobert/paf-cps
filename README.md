# PAF-CPS

Physics-Aware Federated Cyber-Physical Security Platform for energy OT/ICS environments, starting with battery energy storage systems (BESS).

**Status: v1.0 release candidate, prototype.** Validated internally on synthetic data; not yet independently reproduced (gate G5). Recommendation-only: PAF-CPS detects, explains, simulates candidate responses and records what people decide and do. It has no code path that sends commands to equipment. Not validated on real operator data; no pilot yet.

| Document | For |
| --- | --- |
| [User guide](docs/user-guide.md) | Analysts, engineers, approvers |
| [Administrator guide](docs/admin-guide.md) | Installing demo or production, participants, backups |
| [Hosting a public demo](docs/hosting.md) | Putting it online for invited testers |
| [Reproduction runbook](docs/runbook-reproduce.md) | Independent reviewers |
| [Validation report](docs/validation/validation-report.md) | Measured results and limits |
| [Threat model](docs/threat-model.md) | Security reviewers |
| [Model card](governance/model_card.md), [Federation governance](governance/federation.md) | Model risk |

## Run it

**Testers: start with [TESTING.md](TESTING.md).** It covers setup, accounts, 13 scenarios with expected results, and how to send feedback.

[![Open in GitHub Codespaces](https://github.com/codespaces/badge.svg)](https://codespaces.new/Kumirobert/paf-cps) runs the whole system in your browser with nothing to install.

On your own machine with Docker:

```bash
docker compose up --build        # then open http://localhost:8000
python3 scripts/smoke_test.py    # 11 end-to-end checks against the running copy
```

On your own machine, sign in with username `robert` (product owner) or `tester` (invited tester). Until you set your own passwords in `.env` (`PAFCPS_OWNER_PASSWORD`, `PAFCPS_DEMO_PASSWORD`), every demo account uses the local development password `paf-cps-demo`. The sign-in page never shows a password.

**To put it online for testers,** follow [docs/hosting.md](docs/hosting.md): free on Render for a testing round (`render.yaml`), or one small server with a one-command install.

Without Docker, against a local PostgreSQL 16:

```bash
pip install -r backend/requirements.txt
make demo          # regenerate data, build frontend, seed, serve on :8000
make acceptance    # run the acceptance suite (resets the database)
```

## What the demo shows

Three synthetic operators each have two BESS inverters, a SCADA gateway and a substation RTU. Every operator has four days of labeled history and one incident day:

| Operator | Incident-day event | Expected result |
| --- | --- | --- |
| Gulf Coast Storage | Unauthorized API burst, forced 130% charge, overcharge heating | Critical cyber-physical alert, case, 2 STABLE and 2 UNSAFE options |
| Prairie Grid Storage | Cooling failure, no cyber activity | High physical alert; the twin finds no safe cyber response |
| Mountain West Storage | Low-volume access, 112% charge | Critical cyber-physical alert, case |
| All three | Network spike at 12:00; sensor dropout at 15:00 | Low cyber warning; data-quality alert with detection abstained |

A typical walk-through: open the Gulf case, assign it, submit for decision, approve a STABLE option as the shift supervisor, record the action site staff took, verify it against follow-up telemetry, close, export the evidence package. Then run a federated round (with and without the faulty-participant test harness), promote the candidate, and roll back.

## Architecture

| Module | Where | What it does |
| --- | --- | --- |
| M1 Registry and tenancy | `schema.sql`, `main.py` | Operators, assets, users, memberships; PostgreSQL row-level security on every tenant table |
| M2 Ingestion | `ingest.py` | CSV/JSON import and manual entry; per-file SHA-256; sensor-range, timestamp and missing-value checks |
| M3 Detection | `rules.py`, `features.py`, `detection.py` | Approved safety-envelope rules, cyber indicators and model score fused per reading, grouped into episodes |
| M4 Triage and cases | `detection.py`, `cases.py` | Explanation text, rule trace, case lifecycle, tasks, notifications |
| M5 Digital twin | `twin.py` | Simplified BESS electrical + thermal model; classifies each catalogued response STABLE, UNSAFE or INCONCLUSIVE |
| M6 Federation | `federation.py`, `participant.py`, `model.py` | Per-operator participant services; secure aggregation with pairwise masks or per-update screening; gated promotion; rollback |
| M7 Evidence vault | `schema.sql`, `evidence.py` | Hash-chained append-only audit trail; case packages with hashed manifests |
| M8 Dashboards | `frontend/` | Role-based views, reports (CSV), notifications |

Stack: Python 3.12, FastAPI, PostgreSQL 16, NumPy, React + TypeScript (Vite), Docker Compose.

## Acceptance tests

`backend/tests/` holds 40 tests: the eight scenarios from Appendix B of the October 2026 re-evaluation, tenant isolation below the API, the full case lifecycle, evidence integrity, audit-chain tamper detection, rule-injection rejection, the recommendation-only boundary, secure aggregation, participant services over HTTP, account administration, lockout, and the production install. `make validate` adds the section 15 metrics on held-out data. In CI, the `compose-smoke` job builds and starts the full Docker Compose stack (database, API, three participant services) and runs `scripts/smoke_test.py`, including a secure federated round over HTTP. The `public-smoke` job starts the hosted setup (Caddy and HTTPS in front, API not published) and checks the tester and owner sign-ins.

## Limitations (read before citing any result)

- **Synthetic data only.** The generator (`datagen/`) uses physics deliberately different from the twin, but both are simplified models. No result here says anything about field performance.
- **Rule thresholds are placeholders.** Each rule's engineering basis must be replaced with a datasheet or site-procedure reference and approved by the product owner. The seed approves them as "demo seed (not a human approval)" so the demo runs; the Safety rules page flags each one.
- **The twin is simplified.** Constant resistance, lumped thermal node, constant ambient, 30-minute horizon. It estimates unexplained heating from recent readings and carries it forward, but it is not validated against field data.
- **Federation runs on one host.** Participants are separate services but share one database (row-level security). Secure aggregation has no dropout recovery; differential privacy is not implemented.
- **Known detection gaps** (see the validation report): a cooling fault that never breaks a limit can be missed; benign fast ramps and maintenance command bursts raise medium alerts until operating-mode context exists.
- **Security still to add:** multi-factor sign-in or SSO, two-person approval for rules and models, write-once evidence storage. TLS comes from your reverse proxy.

## Repository map

```
backend/pafcps/     API and domain modules
backend/tests/      acceptance suite
datagen/            seeded synthetic data generator
data/               generated data (committed for reproducibility)
rules/              safety envelopes and response catalog (product-owner owned)
taxonomy/           anomaly taxonomy
governance/         model card, federation governance
docs/requirements/  product requirements (product-owner owned)
docs/adr/           architecture decision records
```
