# PAF-CPS product requirements (v0.9 draft)

**Owner:** Robert Kumi Adu-Gyamfi. **Status:** draft, awaiting product-owner sign-off (gate G0). Changes to this file require the product owner's approving review.

## Intended use
Decision support for energy operators, security analysts, engineers and managers investigating unusual BESS behavior and access activity. PAF-CPS shows what needs attention, why it was flagged, which responses look safe in a simplified model, who is responsible, and whether the issue was resolved.

## Excluded use
- Sending any command to equipment, directly or indirectly.
- Autonomous response of any kind.
- Use on real operator telemetry before a signed data agreement, de-identification and least-privilege access.
- Safety-instrumented functions or protection schemes.

## Users and permissions
| Role | Can |
| --- | --- |
| Analyst | Import data, review alerts, work cases, record actions, verify, export evidence |
| Engineer | Analyst rights plus register assets and draft safety rules |
| Approver | Review, decide on simulated options, close cases, promote models |
| Admin (product owner) | All of the above plus approve rules, run federated rounds, manage users |

## Requirements carried into v0.9
1. Tenant isolation enforced in the database, tested for every tenant table.
2. Every alert carries a class, severity, confidence, uncertainty, rule trace and a plain-language explanation.
3. Missing inputs make detection abstain, never infer a physical anomaly.
4. Only responses the twin classifies STABLE can be approved as recommendations.
5. A case closes only after a recorded action and a passed verification, or with all alerts dismissed.
6. Every decision, action, rule change and model change is in the hash-chained audit trail.
7. A third party can reproduce the demo and the acceptance suite from this repository alone.

## Open product decisions
- Final anomaly taxonomy thresholds (see `taxonomy/`).
- Engineering basis for each safety rule (see `rules/`).
- Which public BESS/ICS datasets, if any, supplement the synthetic set.
- Pilot partner and data agreement.
