# PAF-CPS threat model (v1.0 candidate)

Draft for product-owner approval and for the independent security reviewer. Scope: the PAF-CPS application, its database, participant services and evidence store. Out of scope: the operators' OT networks, which PAF-CPS never connects to.

## What we protect

| Asset | Why it matters |
| --- | --- |
| Operator telemetry and alerts | Confidential operational data; reveals plant behavior and weaknesses |
| Safety rules and models | Wrong rules or a poisoned model hide real incidents or raise false ones |
| Decisions, actions, audit log | The record that a human authorized each response; legal and evidentiary value |
| Evidence packages | Must be shown complete and unaltered |
| Credentials and tokens | Lead to all of the above |

## Trust boundaries

1. Browser to API (bearer token over HTTPS at the proxy).
2. API to database, as a role without row-level-security bypass; every request scoped to the user's operators.
3. Coordinator to participant services (shared federation token).
4. PAF-CPS to equipment: **no connection exists**. The system holds no write path to equipment, and a test fails the build if one appears.

## Threats and controls

| Threat | Control in v1.0 | Remaining risk |
| --- | --- | --- |
| One operator reads another's data | PostgreSQL row-level security on every tenant table; tested below the API; cross-tenant attempts return 404 and are logged | A bug in scope assignment at sign-in; covered by tests, not formally verified |
| Stolen or guessed password | 12+ character policy, PBKDF2-SHA256 (200,000 iterations), lockout after 5 failures | No multi-factor authentication or SSO yet |
| Stolen token | HMAC-signed, 12-hour expiry, deactivation effective immediately | No per-token revocation list |
| Malicious import (injection, oversized file) | Parameterized SQL only; 50 MB limit; values parsed and range-checked; rule expressions parsed with a whitelist (no code execution) | CSV formula injection if exported reports are opened in a spreadsheet |
| Tampered audit log | Hash chain over every entry; update and delete blocked by trigger; verification in the app | A database superuser can disable triggers; detection relies on chain verification |
| Altered evidence package | SHA-256 per file plus manifest hash recorded in the database | Package storage is not write-once |
| Poisoned federated update | Screened mode: per-update quarantine. Secure mode: client-side clipping plus aggregate bound check discards the round. Both: benchmark gate before a human can promote | Secure mode cannot name the faulty participant; subtle poisoning within the clip bound is not detected |
| Coordinator learns an operator's update | Secure mode: pairwise X25519 masks; only the sum is visible | No dropout recovery; updates are unauthenticated beyond the shared token |
| Unsafe response recommended | Only STABLE twin results can be approved; database constraint enforces it; humans act under site procedures | The twin is simplified and not field-validated |
| Unapproved rule takes effect | Detection uses approved rules only; approvals recorded with rationale | One admin can draft and approve; no two-person rule |
| Development secrets in production | `PAFCPS_ENV=production` refuses to start with them | Secrets live in environment variables, not a vault |
| Browser attacks (XSS, clickjacking) | React escaping; Content-Security-Policy; frame denial; no third-party scripts or fonts | Token stored in session storage is readable by any script that runs |

## Open items for the security reviewer

1. Multi-factor authentication and SSO.
2. Two-person approval for rules and model promotion.
3. Write-once storage for evidence packages.
4. Authenticated participant keys and dropout recovery for secure aggregation.
5. Per-operator databases for participant services.
