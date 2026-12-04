"""Production install: runs last because it replaces the demo database."""
from pafcps.db import owner_tx
from pafcps.seed import bootstrap_production


def test_production_install_has_no_demo_data_and_draft_rules():
    try:
        bootstrap_production("owner@example.com", "Product Owner", "a-long-admin-passphrase", "app-db-password-strong")
        with owner_tx() as tx:
            assert tx.val("SELECT count(*) FROM operators") == 0
            assert tx.val("SELECT count(*) FROM telemetry_inbound_logs") == 0
            assert tx.val("SELECT count(*) FROM users WHERE is_active") == 1
            assert tx.val("SELECT count(*) FROM safety_envelopes WHERE status = 'approved'") == 0
            assert tx.val("SELECT count(*) FROM safety_envelopes WHERE status = 'draft'") == 6
            assert tx.val("SELECT count(*) FROM model_registry WHERE is_active") == 1
    finally:
        with owner_tx() as tx:
            tx.run("ALTER ROLE pafcps_app PASSWORD 'pafcps_app'")
