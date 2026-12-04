# PAF-CPS administrator guide

## Two ways to install

| | Demo | Production |
| --- | --- | --- |
| `PAFCPS_ENV` | `demo` (default) | `production` |
| Data | 3 synthetic operators, 4 days of history, 1 incident day each | none |
| Accounts | 7 demo accounts including `tester`; passwords from `PAFCPS_DEMO_PASSWORD` and `PAFCPS_OWNER_PASSWORD` (local default `paf-cps-demo`) | one admin from your settings |
| Safety rules | approved by "demo seed (not a human approval)" | loaded as drafts; detection waits for approval |
| Secrets | development defaults allowed | refuses to start with development secrets |

## Demo

```bash
docker compose up --build        # http://localhost:8000
```

## Production

1. Copy `.env.example` to `.env` and set every value. Generate secrets with
   `python3 -c "import secrets; print(secrets.token_urlsafe(48))"`.
   `PAFCPS_SECRET_KEY` must be 32+ characters; database passwords must not be the development ones.
2. `docker compose up -d --build`. The first start applies the schema, creates the admin, loads the rules as drafts and the reference model.
3. Sign in as the admin. In **Administration**: register operators (with a data-use agreement reference if they join federated learning), add people, and give each person their operators.
4. In **Safety rules**, replace each placeholder engineering basis with a datasheet or site-procedure reference, then approve. Until then, detection raises no rule-based alerts.
5. Put the service behind a TLS-terminating reverse proxy (for example Caddy or nginx). PAF-CPS itself serves plain HTTP on port 8000.

## Federated participants

Each operator's training runs in its own service (`participant-gulf`, `participant-mountain`, `participant-prairie` in the demo Compose file). The coordinator finds them through `PAFCPS_PARTICIPANTS` (`Company name=http://host:port;...`) and authenticates with `PAFCPS_FEDERATION_TOKEN`. For a new operator, add a service with `PAFCPS_PARTICIPANT_OPERATOR` set to its exact company name, and add it to `PAFCPS_PARTICIPANTS`.

In this release the participant services share the coordinator's database, isolated by row-level security. A deployment where operators keep their own database needs each participant pointed at that operator's database. That is not built yet.

## Backups

- Database: `docker compose exec db pg_dump -U postgres pafcps > pafcps-$(date +%F).sql`
- Evidence packages: the `objects` volume (`/var/pafcps/objects`).
- The audit log is append-only. Run **Evidence and audit** in the app, or `SELECT * FROM verify_audit_chain()`, after any restore to confirm the chain is intact.

## Security notes

- Sign-in locks after 5 failures in 15 minutes per email. Lockouts and cross-operator access attempts appear under **Administration → Sign-in and access events**.
- Deactivating an account takes effect on its next request.
- Admins cannot deactivate or demote their own account.
- Tokens last 12 hours (`PAFCPS_TOKEN_TTL_S`).

## Validation

`make validate` resets the database to the demo, runs the acceptance suite, and writes `docs/validation/validation-report.md` and `validation-results.json`. Rerun it after any change to rules, detection, the twin or the data.
