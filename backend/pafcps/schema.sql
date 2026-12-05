-- PAF-CPS v0.x schema. Applied by the owner role; the API connects as pafcps_app,
-- which is subject to row-level security on every tenant table.
CREATE EXTENSION IF NOT EXISTS pgcrypto;

DO $$ BEGIN
  IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'pafcps_app') THEN
    CREATE ROLE pafcps_app LOGIN PASSWORD 'pafcps_app' NOSUPERUSER NOBYPASSRLS;
  END IF;
END $$;

-- Tenant scope for the current transaction: comma-separated operator UUIDs.
CREATE OR REPLACE FUNCTION app_scope() RETURNS uuid[] LANGUAGE sql STABLE AS $$
  SELECT coalesce(string_to_array(nullif(current_setting('app.operator_ids', true), ''), ',')::uuid[], '{}'::uuid[])
$$;

-- ---------------------------------------------------------------- M1 registry
CREATE TABLE operators (
  operator_id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
  company_name VARCHAR(255) NOT NULL UNIQUE,
  region_zone VARCHAR(100),
  compliance_tier VARCHAR(50),
  registered_at TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE TABLE users (
  user_id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
  email VARCHAR(255) NOT NULL UNIQUE,
  full_name VARCHAR(150) NOT NULL,
  password_hash TEXT NOT NULL,
  role VARCHAR(20) NOT NULL CHECK (role IN ('admin','analyst','engineer','approver','tester')),
  is_active BOOLEAN NOT NULL DEFAULT TRUE,
  created_at TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE TABLE operator_memberships (
  user_id UUID NOT NULL REFERENCES users(user_id) ON DELETE CASCADE,
  operator_id UUID NOT NULL REFERENCES operators(operator_id) ON DELETE CASCADE,
  PRIMARY KEY (user_id, operator_id)
);

CREATE TABLE grid_assets (
  asset_id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
  operator_id UUID NOT NULL REFERENCES operators(operator_id) ON DELETE CASCADE,
  asset_name VARCHAR(120) NOT NULL,
  asset_type VARCHAR(60) NOT NULL CHECK (asset_type IN ('BESS_INVERTER','SCADA_GATEWAY','SUBSTATION_RTU')),
  capacity_mwh NUMERIC(12,3),
  rated_power_kw NUMERIC(12,3),
  scada_protocol VARCHAR(50),
  firmware_version VARCHAR(80),
  is_active BOOLEAN NOT NULL DEFAULT TRUE,
  UNIQUE (asset_id, operator_id),
  UNIQUE (operator_id, asset_name)
);

-- ------------------------------------------------- safety envelopes + models
CREATE TABLE safety_envelopes (
  envelope_id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
  asset_type VARCHAR(60) NOT NULL,
  envelope_version VARCHAR(40) NOT NULL,
  rule_name VARCHAR(120) NOT NULL,
  rule_expression TEXT NOT NULL,
  severity VARCHAR(20) NOT NULL CHECK (severity IN ('low','medium','high','critical')),
  description TEXT NOT NULL,
  engineering_basis TEXT NOT NULL,
  status VARCHAR(20) NOT NULL DEFAULT 'draft' CHECK (status IN ('draft','approved','retired')),
  supersedes_id UUID REFERENCES safety_envelopes(envelope_id),
  created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
  UNIQUE (asset_type, envelope_version, rule_name)
);

CREATE TABLE model_registry (
  model_id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
  model_version VARCHAR(60) UNIQUE NOT NULL,
  model_type VARCHAR(80) NOT NULL,
  artifact_sha256 CHAR(64) NOT NULL,
  feature_schema_version VARCHAR(40) NOT NULL,
  parameters JSONB NOT NULL,
  metrics JSONB NOT NULL DEFAULT '{}'::jsonb,
  validation_status VARCHAR(30) NOT NULL DEFAULT 'DRAFT'
    CHECK (validation_status IN ('DRAFT','CANDIDATE','APPROVED','REJECTED','RETIRED')),
  is_active BOOLEAN NOT NULL DEFAULT FALSE,
  parent_model_id UUID REFERENCES model_registry(model_id),
  created_at TIMESTAMPTZ NOT NULL DEFAULT now()
);
CREATE UNIQUE INDEX one_active_model ON model_registry(is_active) WHERE is_active;

-- ---------------------------------------------------------- M2 ingestion
CREATE TABLE ingestion_runs (
  run_id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
  operator_id UUID NOT NULL REFERENCES operators(operator_id),
  source_name VARCHAR(255) NOT NULL,
  source_sha256 CHAR(64) NOT NULL,
  row_count INT NOT NULL DEFAULT 0,
  accepted_count INT NOT NULL DEFAULT 0,
  rejected_count INT NOT NULL DEFAULT 0,
  created_by UUID REFERENCES users(user_id),
  created_at TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE TABLE telemetry_inbound_logs (
  log_id BIGSERIAL PRIMARY KEY,
  operator_id UUID NOT NULL,
  asset_id UUID NOT NULL,
  observed_at TIMESTAMPTZ NOT NULL,
  voltage_v NUMERIC(10,3),
  current_a NUMERIC(10,3),
  power_kw NUMERIC(12,3),
  temperature_c NUMERIC(7,3),
  state_of_charge_pct NUMERIC(6,3),
  network_packet_count BIGINT,
  unauthorized_api_attempts INT DEFAULT 0,
  command_count INT DEFAULT 0,
  latency_ms INT,
  system_status_code VARCHAR(20),
  operating_state VARCHAR(20),
  data_quality_flags TEXT[] NOT NULL DEFAULT '{}',
  source_hash CHAR(64),
  ingestion_run_id UUID REFERENCES ingestion_runs(run_id),
  FOREIGN KEY (asset_id, operator_id) REFERENCES grid_assets(asset_id, operator_id) ON DELETE CASCADE
);
CREATE INDEX idx_telemetry_asset_time ON telemetry_inbound_logs(asset_id, observed_at DESC);

CREATE TABLE data_quality_issues (
  issue_id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
  operator_id UUID NOT NULL REFERENCES operators(operator_id),
  asset_id UUID REFERENCES grid_assets(asset_id),
  ingestion_run_id UUID REFERENCES ingestion_runs(run_id),
  observed_at TIMESTAMPTZ,
  issue_type VARCHAR(60) NOT NULL,
  detail TEXT NOT NULL,
  created_at TIMESTAMPTZ NOT NULL DEFAULT now()
);

-- Analyst-confirmed labels: imported incident history plus anomaly reviews.
-- They never leave the tenant; federated training reads them in tenant scope.
CREATE TABLE training_labels (
  label_id BIGSERIAL PRIMARY KEY,
  operator_id UUID NOT NULL,
  asset_id UUID NOT NULL,
  window_start TIMESTAMPTZ NOT NULL,
  window_end TIMESTAMPTZ NOT NULL,
  label SMALLINT NOT NULL CHECK (label IN (0, 1)),
  source VARCHAR(40) NOT NULL,
  created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
  FOREIGN KEY (asset_id, operator_id) REFERENCES grid_assets(asset_id, operator_id) ON DELETE CASCADE
);

-- ------------------------------------------------------------ cases (M4)
CREATE TABLE cases (
  case_id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
  operator_id UUID NOT NULL REFERENCES operators(operator_id),
  title VARCHAR(255) NOT NULL,
  status VARCHAR(30) NOT NULL DEFAULT 'open' CHECK (status IN
    ('open','investigating','awaiting_decision','decided','action_recorded','closed')),
  priority VARCHAR(20) NOT NULL,
  assigned_to UUID REFERENCES users(user_id),
  reopen_count INT NOT NULL DEFAULT 0,
  created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
  updated_at TIMESTAMPTZ NOT NULL DEFAULT now(),
  closed_at TIMESTAMPTZ
);

-- ----------------------------------------------------------- M3 anomalies
CREATE TABLE anomalies_detected (
  anomaly_id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
  operator_id UUID NOT NULL REFERENCES operators(operator_id),
  asset_id UUID NOT NULL REFERENCES grid_assets(asset_id),
  model_id UUID REFERENCES model_registry(model_id),
  envelope_version VARCHAR(40),
  ingestion_run_id UUID REFERENCES ingestion_runs(run_id),
  detected_at TIMESTAMPTZ NOT NULL DEFAULT now(),
  window_start TIMESTAMPTZ NOT NULL,
  window_end TIMESTAMPTZ NOT NULL,
  anomaly_class VARCHAR(30) NOT NULL CHECK (anomaly_class IN ('CYBER_PHYSICAL','PHYSICAL','CYBER','DATA_QUALITY','BEHAVIORAL')),
  anomaly_type VARCHAR(120) NOT NULL,
  confidence_score NUMERIC(6,5),
  uncertainty NUMERIC(6,5),
  baseline_score NUMERIC(10,4),
  model_score NUMERIC(6,5),
  physics_law_violated TEXT,
  rule_trace JSONB NOT NULL DEFAULT '[]'::jsonb,
  cyber_indicators JSONB NOT NULL DEFAULT '{}'::jsonb,
  xai_explanation_text TEXT NOT NULL,
  severity VARCHAR(20) NOT NULL CHECK (severity IN ('low','medium','high','critical')),
  human_review_status VARCHAR(30) NOT NULL DEFAULT 'PENDING'
    CHECK (human_review_status IN ('PENDING','CONFIRMED','DISMISSED')),
  case_id UUID REFERENCES cases(case_id)
);
CREATE INDEX idx_anom_asset_time ON anomalies_detected(asset_id, window_start DESC);
CREATE INDEX idx_anom_sev_status ON anomalies_detected(severity, human_review_status);

-- ------------------------------------------------------- M5 digital twin
CREATE TABLE mitigation_catalog (
  mitigation_id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
  asset_type VARCHAR(60) NOT NULL,
  code VARCHAR(60) NOT NULL,
  name VARCHAR(150) NOT NULL,
  description TEXT NOT NULL,
  twin_effect JSONB NOT NULL,
  UNIQUE (asset_type, code)
);

CREATE TABLE digital_twin_sims (
  simulation_id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
  operator_id UUID NOT NULL REFERENCES operators(operator_id),
  anomaly_id UUID NOT NULL REFERENCES anomalies_detected(anomaly_id) ON DELETE CASCADE,
  mitigation_id UUID REFERENCES mitigation_catalog(mitigation_id),
  simulator_version VARCHAR(60) NOT NULL,
  mitigation_action TEXT NOT NULL,
  assumptions_json JSONB NOT NULL DEFAULT '{}'::jsonb,
  initial_state JSONB NOT NULL,
  trajectory JSONB NOT NULL,
  simulation_result VARCHAR(20) NOT NULL CHECK (simulation_result IN ('STABLE','UNSAFE','INCONCLUSIVE')),
  violated_constraints JSONB NOT NULL DEFAULT '[]'::jsonb,
  is_safe_to_recommend BOOLEAN NOT NULL DEFAULT FALSE,
  runtime_ms INT,
  executed_at TIMESTAMPTZ NOT NULL DEFAULT now(),
  CHECK (NOT is_safe_to_recommend OR simulation_result = 'STABLE')
);

-- ------------------------------------------------------ case workflow
CREATE TABLE case_tasks (
  task_id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
  operator_id UUID NOT NULL REFERENCES operators(operator_id),
  case_id UUID NOT NULL REFERENCES cases(case_id) ON DELETE CASCADE,
  title VARCHAR(255) NOT NULL,
  assigned_to UUID REFERENCES users(user_id),
  status VARCHAR(20) NOT NULL DEFAULT 'open' CHECK (status IN ('open','done')),
  created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
  completed_at TIMESTAMPTZ
);

CREATE TABLE case_events (
  event_id BIGSERIAL PRIMARY KEY,
  operator_id UUID NOT NULL REFERENCES operators(operator_id),
  case_id UUID NOT NULL REFERENCES cases(case_id) ON DELETE CASCADE,
  actor_id UUID REFERENCES users(user_id),
  event_type VARCHAR(60) NOT NULL,
  detail JSONB NOT NULL DEFAULT '{}'::jsonb,
  created_at TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE TABLE review_decisions (
  decision_id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
  operator_id UUID REFERENCES operators(operator_id),
  entity_type VARCHAR(40) NOT NULL,
  entity_id UUID NOT NULL,
  decision VARCHAR(20) NOT NULL CHECK (decision IN ('approve','reject')),
  rationale TEXT NOT NULL,
  decided_by UUID NOT NULL REFERENCES users(user_id),
  decided_at TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE TABLE action_records (
  action_id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
  operator_id UUID NOT NULL REFERENCES operators(operator_id),
  case_id UUID NOT NULL REFERENCES cases(case_id) ON DELETE CASCADE,
  simulation_id UUID REFERENCES digital_twin_sims(simulation_id),
  description TEXT NOT NULL,
  performed_by VARCHAR(150) NOT NULL,
  performed_at TIMESTAMPTZ NOT NULL,
  recorded_by UUID NOT NULL REFERENCES users(user_id),
  recorded_at TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE TABLE verification_checks (
  check_id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
  operator_id UUID NOT NULL REFERENCES operators(operator_id),
  case_id UUID NOT NULL REFERENCES cases(case_id) ON DELETE CASCADE,
  method VARCHAR(60) NOT NULL,
  passed BOOLEAN NOT NULL,
  detail JSONB NOT NULL DEFAULT '{}'::jsonb,
  checked_by UUID NOT NULL REFERENCES users(user_id),
  checked_at TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE TABLE notifications (
  notification_id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
  user_id UUID NOT NULL REFERENCES users(user_id) ON DELETE CASCADE,
  operator_id UUID REFERENCES operators(operator_id),
  kind VARCHAR(40) NOT NULL,
  message TEXT NOT NULL,
  entity_type VARCHAR(40),
  entity_id UUID,
  created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
  read_at TIMESTAMPTZ
);

-- -------------------------------------------------- M6 federated learning
CREATE TABLE federated_participants (
  participant_id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
  operator_id UUID NOT NULL UNIQUE REFERENCES operators(operator_id),
  credential_fingerprint CHAR(64) NOT NULL,
  agreement_ref VARCHAR(120) NOT NULL,
  status VARCHAR(20) NOT NULL DEFAULT 'active' CHECK (status IN ('active','suspended')),
  enrolled_at TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE TABLE federated_rounds (
  round_id SERIAL PRIMARY KEY,
  base_model_id UUID NOT NULL REFERENCES model_registry(model_id),
  candidate_model_id UUID REFERENCES model_registry(model_id),
  status VARCHAR(20) NOT NULL DEFAULT 'running' CHECK (status IN ('running','completed','failed')),
  aggregation_method VARCHAR(60) NOT NULL,
  mode VARCHAR(20) NOT NULL DEFAULT 'screened' CHECK (mode IN ('screened','secure')),
  clip_norm NUMERIC(10,4) NOT NULL,
  participant_count INT NOT NULL DEFAULT 0,
  accepted_updates INT NOT NULL DEFAULT 0,
  rejected_updates INT NOT NULL DEFAULT 0,
  metrics JSONB NOT NULL DEFAULT '{}'::jsonb,
  started_by UUID REFERENCES users(user_id),
  started_at TIMESTAMPTZ NOT NULL DEFAULT now(),
  completed_at TIMESTAMPTZ
);

CREATE TABLE federated_updates (
  update_id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
  round_id INT NOT NULL REFERENCES federated_rounds(round_id) ON DELETE CASCADE,
  participant_id UUID NOT NULL REFERENCES federated_participants(participant_id),
  n_samples INT NOT NULL,
  update_norm NUMERIC(12,5),
  clipped BOOLEAN NOT NULL DEFAULT FALSE,
  status VARCHAR(20) NOT NULL CHECK (status IN ('ACCEPTED','QUARANTINED','MASKED')),
  reason TEXT,
  update_sha256 CHAR(64) NOT NULL,
  received_at TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE TABLE model_promotions (
  promotion_id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
  model_id UUID NOT NULL REFERENCES model_registry(model_id),
  previous_model_id UUID REFERENCES model_registry(model_id),
  action VARCHAR(20) NOT NULL CHECK (action IN ('PROMOTE','ROLLBACK')),
  approved_by UUID NOT NULL REFERENCES users(user_id),
  rationale TEXT NOT NULL,
  created_at TIMESTAMPTZ NOT NULL DEFAULT now()
);

-- ---------------------------------------------------- M7 evidence vault
CREATE TABLE evidence_audit_trail (
  audit_id BIGSERIAL PRIMARY KEY,
  operator_id UUID REFERENCES operators(operator_id),
  actor VARCHAR(255) NOT NULL,
  action VARCHAR(80) NOT NULL,
  entity_type VARCHAR(60) NOT NULL,
  entity_id TEXT NOT NULL,
  payload JSONB NOT NULL DEFAULT '{}'::jsonb,
  created_at TIMESTAMPTZ NOT NULL DEFAULT clock_timestamp(),
  prev_hash CHAR(64) NOT NULL,
  entry_hash CHAR(64) NOT NULL
);

CREATE TABLE evidence_packages (
  package_id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
  operator_id UUID NOT NULL REFERENCES operators(operator_id),
  case_id UUID NOT NULL REFERENCES cases(case_id),
  manifest_sha256 CHAR(64) NOT NULL,
  storage_key TEXT NOT NULL,
  created_by UUID NOT NULL REFERENCES users(user_id),
  created_at TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE TABLE security_events (
  event_id BIGSERIAL PRIMARY KEY,
  user_id UUID REFERENCES users(user_id),
  event_type VARCHAR(60) NOT NULL,
  detail JSONB NOT NULL DEFAULT '{}'::jsonb,
  created_at TIMESTAMPTZ NOT NULL DEFAULT now()
);

-- Hash chain: each entry commits to the previous one. Runs as owner so the
-- chain head is visible regardless of the caller's tenant scope.
CREATE OR REPLACE FUNCTION audit_chain() RETURNS trigger LANGUAGE plpgsql SECURITY DEFINER AS $$
DECLARE last_hash CHAR(64);
BEGIN
  PERFORM pg_advisory_xact_lock(424242);
  SELECT entry_hash INTO last_hash FROM evidence_audit_trail ORDER BY audit_id DESC LIMIT 1;
  NEW.prev_hash := coalesce(last_hash, repeat('0', 64));
  NEW.created_at := clock_timestamp();
  NEW.entry_hash := encode(digest(
      NEW.prev_hash || '|' || coalesce(NEW.operator_id::text, '') || '|' || NEW.actor || '|' ||
      NEW.action || '|' || NEW.entity_type || '|' || NEW.entity_id || '|' || NEW.payload::text || '|' ||
      to_char(NEW.created_at AT TIME ZONE 'UTC', 'YYYY-MM-DD"T"HH24:MI:SS.US'), 'sha256'), 'hex');
  RETURN NEW;
END $$;
CREATE TRIGGER trg_audit_chain BEFORE INSERT ON evidence_audit_trail FOR EACH ROW EXECUTE FUNCTION audit_chain();

CREATE OR REPLACE FUNCTION audit_immutable() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN RAISE EXCEPTION 'evidence_audit_trail is append-only'; END $$;
CREATE TRIGGER trg_audit_no_update BEFORE UPDATE OR DELETE ON evidence_audit_trail
  FOR EACH ROW EXECUTE FUNCTION audit_immutable();

-- Chain verification runs as owner so it can see every entry.
CREATE OR REPLACE FUNCTION verify_audit_chain() RETURNS TABLE(entries BIGINT, first_bad BIGINT) LANGUAGE plpgsql SECURITY DEFINER AS $$
DECLARE r RECORD; expected CHAR(64) := repeat('0', 64); n BIGINT := 0; recomputed CHAR(64);
BEGIN
  FOR r IN SELECT * FROM evidence_audit_trail ORDER BY audit_id LOOP
    n := n + 1;
    recomputed := encode(digest(
      r.prev_hash || '|' || coalesce(r.operator_id::text, '') || '|' || r.actor || '|' ||
      r.action || '|' || r.entity_type || '|' || r.entity_id || '|' || r.payload::text || '|' ||
      to_char(r.created_at AT TIME ZONE 'UTC', 'YYYY-MM-DD"T"HH24:MI:SS.US'), 'sha256'), 'hex');
    IF r.prev_hash <> expected OR r.entry_hash <> recomputed THEN
      entries := n; first_bad := r.audit_id; RETURN NEXT; RETURN;
    END IF;
    expected := r.entry_hash;
  END LOOP;
  entries := n; first_bad := NULL; RETURN NEXT;
END $$;

-- ---------------------------------------------------- row-level security
-- The API connects as pafcps_app, which never owns a table, so ENABLE subjects it to every policy.
-- The owner role (schema setup, seeding, sign-in, federation coordinator) keeps full access; it is
-- not FORCEd, so this also works on managed PostgreSQL where the owner is not a superuser.
DO $$
DECLARE t TEXT;
BEGIN
  FOREACH t IN ARRAY ARRAY['grid_assets','ingestion_runs','telemetry_inbound_logs','data_quality_issues','training_labels',
      'cases','anomalies_detected','digital_twin_sims','case_tasks','case_events','action_records',
      'verification_checks','evidence_packages']
  LOOP
    EXECUTE format('ALTER TABLE %I ENABLE ROW LEVEL SECURITY', t);
    EXECUTE format('CREATE POLICY tenant_scope ON %I USING (operator_id = ANY(app_scope())) WITH CHECK (operator_id = ANY(app_scope()))', t);
  END LOOP;
END $$;

ALTER TABLE operators ENABLE ROW LEVEL SECURITY;
CREATE POLICY tenant_scope ON operators USING (operator_id = ANY(app_scope()));

-- Global decisions (rules, models) have operator_id NULL and are visible to all.
ALTER TABLE review_decisions ENABLE ROW LEVEL SECURITY;
CREATE POLICY tenant_scope ON review_decisions
  USING (operator_id IS NULL OR operator_id = ANY(app_scope()))
  WITH CHECK (operator_id IS NULL OR operator_id = ANY(app_scope()));

ALTER TABLE evidence_audit_trail ENABLE ROW LEVEL SECURITY;
CREATE POLICY read_scope ON evidence_audit_trail FOR SELECT
  USING (operator_id IS NULL OR operator_id = ANY(app_scope()));
CREATE POLICY insert_scope ON evidence_audit_trail FOR INSERT
  WITH CHECK (operator_id IS NULL OR operator_id = ANY(app_scope()));

GRANT USAGE ON SCHEMA public TO pafcps_app;
GRANT SELECT, INSERT, UPDATE ON ALL TABLES IN SCHEMA public TO pafcps_app;
GRANT DELETE ON operator_memberships, notifications TO pafcps_app;
REVOKE UPDATE ON evidence_audit_trail, security_events, federated_updates, model_promotions FROM pafcps_app;
GRANT USAGE, SELECT ON ALL SEQUENCES IN SCHEMA public TO pafcps_app;
GRANT EXECUTE ON FUNCTION verify_audit_chain() TO pafcps_app;
