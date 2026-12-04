# ADR 0002: Tenant isolation with PostgreSQL row-level security

**Status:** proposed, awaiting product-owner approval.

**Decision.** The API connects as `pafcps_app`, a role without BYPASSRLS. Each request sets `app.operator_ids` for its transaction; a policy on every tenant table limits reads and writes to those operators. Global records (rules, models, federation) carry no operator.

**Why.** An application-layer filter can be forgotten in one query. A database policy cannot, and it can be tested directly (`test_s7b_rls_blocks_even_raw_sql`).

**Consequences.** `COPY` is unavailable on RLS tables, so imports use batched inserts. Cross-tenant reads return 404 and are logged as security events.
