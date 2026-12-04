# PAF-CPS user guide

For analysts, engineers, approvers and administrators. PAF-CPS recommends and records; it never sends a command to equipment. Every action you take on site happens under your site's own procedures, and you record it here afterwards.

## Signing in

Your administrator gives you an email address and a temporary password. Sign in, then open **Profile** at the bottom of the sidebar and change the password (12 characters or more). After 5 failed attempts in 15 minutes, sign-in is locked for 15 minutes.

You see only the operators your administrator has given you. Records from other operators are invisible, even by direct link.

## Finding your way around

The menu has four groups. **Workspace**: Overview, My work (everything waiting on you, filtered by your role) and Data imports. **Operations**: Alerts and Cases. **Intelligence**: Federated learning and Validation (the latest validation results; an administrator can rerun the lab check, which leaves no records behind). **Governance**: Evidence & audit, Safety rules, this Guide, and Administration for administrators.

## What each role can do

| Task | Analyst | Engineer | Approver | Admin |
| --- | --- | --- | --- | --- |
| Import telemetry, review alerts, work cases, record actions | yes | yes | yes (no import) | yes |
| Draft safety rules, register assets | | yes | | yes |
| Approve a response, close a case, promote a model | | | yes | yes |
| Approve safety rules, run federated rounds, manage people and operators | | | | yes |

## Getting data in

**Data imports** takes CSV or JSON files with one reading per row: `asset_name`, `observed_at` (ISO 8601 with a time zone), and any of `voltage_v`, `current_a`, `power_kw`, `temperature_c`, `state_of_charge_pct`, `network_packet_count`, `unauthorized_api_attempts`, `command_count`, `latency_ms`, `system_status_code`. Each file is fingerprinted with SHA-256. Rows for unknown assets or with bad timestamps are rejected and listed as data-quality issues. Detection runs as soon as the import finishes.

## Reading an alert

**Alerts** lists everything detected, most severe first. Open one to see:

- **Why this was flagged:** a plain-language explanation naming the rules broken, by how much, the cyber activity around it, the model score and its uncertainty.
- **Telemetry:** the readings around the alert, with the alert window shaded.
- **Rule trace:** each safety rule that broke, its expression, when it first broke and the worst reading.
- **Digital-twin screening:** for high and critical alerts on batteries, four candidate responses simulated 30 minutes ahead. Only STABLE options can be approved. If none is STABLE, the case says so: escalate under your site emergency procedure.

| Class | Meaning |
| --- | --- |
| Cyber-physical | A safety rule broke while unauthorized access or unusual commands were active |
| Physical | A safety rule broke with no cyber indicators, often an equipment fault |
| Cyber | Unauthorized access or unusual commands, no rule broken |
| Data quality | Readings missing; detection held back rather than guess |

Confirm or dismiss each alert with a reason. Your review becomes a training label for your operator only.

## Working a case

High and critical cyber-physical and physical alerts open a case. The steps across the top show where it is.

1. **Assign** an owner and add tasks.
2. **Submit for decision** when the simulations have been reviewed.
3. An **approver** approves one STABLE option as the recommendation, with a rationale, or rejects options.
4. Site staff act under their procedure. **Record the action**: what was done, by whom, and when (UTC).
5. **Verify with follow-up telemetry.** PAF-CPS checks 10 to 90 minutes after the action; it passes when the last 15 minutes are inside every rule. It needs at least 30 follow-up readings.
6. An approver **closes** the case. A closed case can be reopened with a reason.

**Export package** on a case produces a zip of everything about it, with a SHA-256 manifest, for audits or reviewers.

## Federated learning (admins)

**Federated learning** trains a candidate model across operators without moving anyone's readings. Choose **Secure** (the coordinator sees only the combined update) or **Screened** (each update checked and outliers quarantined individually). A candidate never goes live on its own: promote it with a rationale, or reject it. Any previously approved model can be restored with **Roll back to this**.

## Safety rules (admins and engineers)

Engineers draft rules; the product owner approves them with a rationale that cites the engineering basis. Detection uses approved rules only. In a production install every rule starts as a draft.
