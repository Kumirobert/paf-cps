# Testing PAF-CPS

Thank you for testing PAF-CPS. It is a prototype that watches battery energy storage systems, links breaches of physical safety limits to the cyber activity around them, tests possible responses in a battery model before anyone acts, and keeps a tamper-evident record of what people decided.

**Before you start:** everything runs on synthetic data from three made-up operators. PAF-CPS only recommends and records. It has no way to send commands to equipment. A full pass through this guide takes about 60 to 90 minutes.

## 1. Open it

**If Robert sent you a web address,** open it and click **Sign in to the workspace**. There's nothing to install. Skip to section 2.

**If you are running your own copy,** use one of these two options.

### Option A: in your browser, nothing to install

1. Sign in to GitHub (a free account is enough).
2. Open **https://codespaces.new/Kumirobert/paf-cps** and click **Create codespace**.
3. Wait about 5 to 8 minutes the first time. The codespace builds and starts PAF-CPS, then runs a health check in the terminal that should end with **`0 failed`**.
4. A browser tab opens on PAF-CPS. If it doesn't, open the **Ports** tab at the bottom, find port **8000**, and click the globe icon.

GitHub's free plan includes monthly codespace hours, and this test uses about two of them. Stop the codespace when you finish: on github.com go to **Your codespaces**, open the **…** menu, and choose **Stop codespace**.

### Option B: on your own computer

You need [Docker Desktop](https://www.docker.com/products/docker-desktop/) (Windows, Mac or Linux) and Git.

```bash
git clone https://github.com/Kumirobert/paf-cps.git
cd paf-cps
docker compose up --build
```

Wait for the line `Application startup complete`, then open **http://localhost:8000**.

To start over with fresh data, run `docker compose down -v`, then `docker compose up --build`.

## 2. Sign in

Sign in with the **username and password Robert gave you**, normally the username **`tester`**. That account can try every workflow across all three operators, but it cannot manage other accounts.

Robert may also give you role accounts with the same password, so you can see what each person sees:

| Username | Who it is | Sees |
| --- | --- | --- |
| `analyst.gulf` | Security analyst | Gulf Coast only |
| `approver.gulf` | Shift supervisor, approves responses | Gulf Coast only |
| `analyst.prairie` | Security analyst | Prairie Grid only |
| `engineer` | OT engineer, drafts safety rules | All operators |

## 3. Test scenarios

Work through them in order, because later ones use the case from earlier ones. For each one, note **Pass**, **Fail** or **Unclear**, plus anything that confused you. The [test report form](https://github.com/Kumirobert/paf-cps/issues/new?template=test-report.yml) has the same list.

### T1. Home page and sign-in
1. Open the home page. Scroll to the bottom and back.
2. Click **Sign in to the workspace** and sign in as **tester**.

**Expected:** the home page shows the incident replay chart, the response test chart and the results charts without errors. A wrong password shows an error. The right one opens the Overview.

### T2. Overview and alerts
1. Look at the Overview, then open **Alerts**.

**Expected:** 9 alerts across three operators. Gulf Coast and Mountain West each have a **critical** cyber-physical alert. Prairie Grid has a **high** physical alert.

### T3. Read the Gulf Coast alert
1. Open the critical alert on **BESS-G2** (Gulf Coast).

**Expected:** a plain-language explanation of which safety limits broke and by how much, the rule trace, and the unauthorized access and command activity in the same window.

### T4. Work the case as the analyst
1. Open **My work**, then the Gulf Coast case.
2. Use **Assign to…** to assign it to yourself. Add a task, then mark it **Done**.
3. Look at the four tested responses, then click **Submit for decision**.

**Expected:** two responses are **STABLE** and two are **UNSAFE**, each with the reason. After submitting, the status is *Awaiting decision*.

### T5. Decide as the supervisor
1. Go back to **My work**. The case should now be listed under *Decisions waiting on you*.
2. Try to approve an **UNSAFE** response.
3. Write a short rationale and approve a **STABLE** one with **Approve as recommendation**.

**Expected:** the button is disabled for UNSAFE responses. Approving a STABLE one moves the case to *Decided*.

### T6. Record, verify, close and export
1. Use **Record action** to note what site staff did. For example: "Switched BESS-G2 to local safe mode", done by "Site staff". For **Performed at (UTC)**, enter **1 December 2026, 05:36**, the incident morning. The demo's readings end that night, so a later date has nothing to verify against.
2. Click **Verify with follow-up telemetry**.
3. Write a short summary and click **Close case**. (Signed in as `analyst.gulf`, you would not see this button: closing is the supervisor's decision.)
4. Click **Export package**, then **Download**.

**Expected:** verification passes on the follow-up readings, and the case closes. The downloaded zip contains the readings, rule trace, simulations and decisions, plus a `manifest.json` listing every file with its SHA-256 hash. If verification says *inconclusive*, check the date you entered: record the action again with the right time and verify again.

### T7. Operator isolation (needs the `analyst.prairie` sign-in)
1. Sign in as **analyst.prairie**. Look at Alerts and Cases.
2. Paste the address of the Gulf Coast case (from T4) into the browser.

If you only have the `tester` sign-in, mark this one *Skipped*.

**Expected:** only Prairie Grid data is visible, and the Gulf Coast case cannot be opened.

### T8. A fault that is not an attack
1. Signed in as **tester** again, open the Prairie Grid case (cooling failure on BESS-P2).

**Expected:** it is classed as physical with no cyber activity. All four tested responses are **UNSAFE**, because no cyber response fixes a cooling failure. The case is for the site's maintenance team.

### T9. Sensor dropout
1. Open **Alerts** and find a data-quality alert at 15:00 on 1 December 2026, the incident day.

**Expected:** it is a data-quality alert, and detection says it abstained rather than guessing.

### T10. Federated learning
1. Open **Federated learning**. Choose **Secure** and click **Run a round**.
2. Choose **Screened**, tick **include a faulty participant**, and run another round.
3. Promote the candidate from step 1 with a rationale, then use **Roll back to this** on the previous model.

**Expected:** step 1 completes with all three operators and reports the F1 change. Step 2 quarantines the faulty participant. Promotion and rollback both appear in the history.

### T11. Safety rules
1. Open **Safety rules** and add a rule with **Save draft**.
2. Approve it with a rationale.

**Expected:** a new rule starts as a *draft* and does nothing until someone with approval rights signs it off. (Signed in as `engineer`, you can draft but not approve.)

### T12. Audit trail and validation
1. Open **Evidence & audit** and check the integrity result.
2. Open **Validation** and click **Run lab check now**.

**Expected:** the audit chain is reported intact, and every action you took appears in it. The lab check finishes in under a minute and reports detection results without changing any data.

### T13. Phone
1. Open PAF-CPS on a phone, or narrow your browser window to phone width.

**Expected:** the menu is hidden behind the button in the top-left corner and opens when tapped. The pages are readable without zooming.

## 4. Known limitations

Please don't report these as bugs. They are documented and planned:

- All data is synthetic, and the safety rule thresholds are placeholders awaiting engineering references.
- The battery model is simplified: constant resistance, one thermal node, a 30-minute horizon.
- All participants run on one machine and share one database, protected by row-level security.
- No multi-factor sign-in, no two-person approval, and no write-once evidence storage yet.
- Maintenance and fast grid responses raise *medium* alerts. These never open a case.

## 5. Send your results

Choose whichever is easiest:

- **Test report form:** [open a test report](https://github.com/Kumirobert/paf-cps/issues/new?template=test-report.yml) and fill in a result for each scenario.
- **Single bug:** [report a bug](https://github.com/Kumirobert/paf-cps/issues/new?template=bug-report.yml) with the steps, what you expected and what happened. A screenshot helps.
- **By email:** copy section 3 into an email and mark each scenario.

Please include how you ran it (codespace or own computer), your browser, and the output of `python3 scripts/smoke_test.py` if anything looked wrong.
