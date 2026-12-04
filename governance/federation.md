# Federated learning governance (v1.0 candidate, draft for product-owner approval)

| Control | Implemented in v0.9 | Where |
| --- | --- | --- |
| Participant enrollment with credential fingerprint and agreement reference | Yes (demo agreement) | `federated_participants` |
| Raw telemetry stays in tenant scope during local training | Yes, enforced by row-level security | `federation.local_train` |
| Non-finite update rejection | Yes | `federation.run_round` |
| Magnitude screen (over 5x median norm quarantined) | Yes | same |
| Direction screen (against participant median quarantined) | Yes, with 3 or more participants | same |
| Clipping to norm 1.0 | Yes | same |
| Sample-weighted averaging (FedAvg) | Yes | same |
| Benchmark validation before promotion | Yes | `federation.promote` |
| Human promotion with rationale | Yes | API + UI |
| Rollback to any previously approved model | Yes | `federation.rollback` |
| Secure aggregation (pairwise X25519 masks, client-side clipping) | Yes, per round ("secure" mode) | `participant.py`, `federation._secure_sum` |
| Aggregate bound check in secure mode | Yes: discards the round if a participant did not clip | `federation._secure_sum` |
| Participants as separate services | Yes, one per operator, token-authenticated | `participant.py`, `docker-compose.yml` |
| Dropout recovery in secure mode | **No**: a missing participant discards the round | planned |
| Naming the faulty participant in secure mode | **No**: by design the coordinator cannot see single updates; use screened mode to investigate | |
| Differential privacy | **No** | only if the threat model justifies it |
| Participants on separate databases | **No**: separate services share one database with row-level security | planned for pilot |

Choosing a mode: **secure** when operators require that no one, including the platform operator, sees their update; **screened** when a round needs per-participant investigation.

Privacy statement to use: raw operational telemetry stays with each participant. In secure mode the coordinator sees only the combined update, never an individual one. Combined updates can still carry some information about local data, and keys are per round without dropout recovery.
