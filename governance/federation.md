# Federated learning governance (v0, draft for product-owner approval)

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
| Secure aggregation | **No** | planned |
| Differential privacy | **No** | planned, if justified by threat model |
| Participants on separate infrastructure | **No**, simulated in one deployment | planned for pilot |

Privacy statement to use: raw operational telemetry stays local to each participant; model updates may still carry information about local data, and v0.9 does not cryptographically hide individual updates from the coordinator.
