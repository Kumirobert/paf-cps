# PAF-CPS validation report

Generated 2026-12-04 04:23 UTC by `python -m pafcps.validate`, system 1.0.0-rc1.

**Status: internal validation on synthetic data only, not yet independently reproduced.** Every number below comes from data produced by `datagen/generate.py`. None says anything about performance on real operator equipment. Regenerating the data and rerunning this command reproduces the report.

Acceptance suite: 33 passed in 11.10s (exit code 0).

## Detection, scored per event

The held-out benchmark test split (3 batteries, 216.0 operating hours, 27 labeled events) was imported as a lab operator and run through the full detection pipeline.

| Alert threshold | Events caught | Missed | False alarms | Precision | Recall | F1 | False alarms per operating hour |
| --- | --- | --- | --- | --- | --- | --- | --- |
| Medium and above | 11 | 1 | 7 | 0.611 | 0.917 | 0.733 | 0.0324 |
| High and above (opens a case) | 10 | 2 | 1 | 0.909 | 0.833 | 0.87 | 0.0046 |

| Event kind | Truth | Events | Caught at medium+ | Caught at high+ | Most common alert class |
| --- | --- | --- | --- | --- | --- |
| command abuse | attack | 3 | 3 | 3 | cyber physical |
| cooling failure | fault | 3 | 2 | 2 | physical |
| grid response | benign | 3 | 3 | 0 | physical |
| maintenance | benign | 3 | 3 | 0 | cyber |
| network spike | benign | 9 | 0 | 0 | cyber |
| stealth | attack | 3 | 3 | 3 | cyber physical |
| subtle command | attack | 3 | 3 | 2 | cyber physical |

Detection latency (median, minutes from the start of the process deviation): -9.0; range -15.0 to 17.0. Negative values mean the cyber lead-in was flagged before the process deviated.

Missed at medium and above: cooling failure on BENCH-1 (no alert). Subtle-command attacks stay inside the limits for most of their run: 2 of 3 reached high severity, by breaking a limit before they ended; the rest stayed at medium, because a high alert needs a broken safety rule (ADR 0003). Benign look-alikes raised medium alerts: 3 of 3 grid response events, 3 of 3 maintenance events. None reached high, so none opened a case. Fewer of these alarms needs operating-mode context (e.g. a declared frequency-response or maintenance window), which is not built yet.

## Physics awareness and explainability

- High and critical alerts: 11
- With an explicit safety-rule trace: 100.0%
- Where the model agrees with the rules (score 0.5 or more): 90.9%
- With a complete explanation package (explanation text, rule trace, cyber indicators, model version and twin results all present): 100.0%
- Engineer comprehension rating and time to triage: **not measured**. They need a study with people.

## Digital twin

- Simulations run: 44; each under 1 ms
- Scenarios checked against expected outcomes: 8 of 8 as expected
- Expected: for forced-charge attacks, local safe mode and revert-to-schedule are STABLE while session restriction and rapid discharge are UNSAFE. For cooling faults, no cyber response is STABLE.
- Limitation: the generator and the twin share a model family (different parameters and noise), so agreement here is optimistic. Field validation of the twin is outstanding.

## Model, scored per reading (benchmark test split)

| Model | Precision | Recall | F1 | False positives per hour | Calibration error |
| --- | --- | --- | --- | --- | --- |
| ref-0.1 (reference) | 0.3255 | 1.0 | 0.4912 | 4.0009 | 0.3211 |
| Federated candidate (secure round) | 0.4958 | 1.0 | 0.663 | 1.9634 | 0.2244 |

## Federated learning

- Participants per round: 3
- Secure round: completed; benchmark F1 change 0.1718
- Screened round with a faulty participant: 1 of 3 updates quarantined (invalid-update rate 0.333)
- Secure round with a faulty participant: failed: aggregate norm 14.52 exceeds the clip bound 1.0; a participant did not clip; round discarded
- Promotion then rollback: promoted fed-r1, rolled back to ref-0.1; rollback success: True
- Communication overhead: not measured (participants share one host in this setup).

## Governance

- Audit log: 34 hash-linked entries, chain intact: True
- Evidence package: 9 files, every hash verified: True
- Model artifacts hashed: True; alerts pointing to an unknown model: 0

## Incident days (the demo's three operators)

| Operator | Asset | Event | Truth | Top alert | Class |
| --- | --- | --- | --- | --- | --- |
| gulf | BESS-G1 | network spike | benign | low | cyber |
| gulf | BESS-G2 | command abuse | event | critical | cyber physical |
| mountain | BESS-M1 | network spike | benign | low | cyber |
| mountain | BESS-M2 | stealth | event | critical | cyber physical |
| prairie | BESS-P1 | network spike | benign | low | cyber |
| prairie | BESS-P2 | cooling failure | event | high | physical |

## Not measured here

MTTR, analyst time per event and incident-package preparation time need operators working real cases. Adoption metrics (pilot organizations, operators trained, independent reviews) are zero at the time of this report.
