-- Forward only. Requires reviewed 001; stop on errors, never blindly rerun.
-- Private integration records; no runtime roles, grants, RLS or native authority.
BEGIN;
SET LOCAL synchronous_commit = on;
SET LOCAL TIME ZONE 'UTC';
DO $$ BEGIN
    IF NOT EXISTS (SELECT FROM bioplatform_integration.migration_versions
        WHERE migration_id='001_integration_events_effects'
        AND contract_version='bioplatform.common.v1') THEN
        RAISE EXCEPTION 'reviewed 001 prerequisite missing';
    END IF;
END $$;
CREATE TABLE bioplatform_integration.dispatch_attempts (
    attempt_id uuid PRIMARY KEY,
    tenant_id text NOT NULL,
    intent_id uuid NOT NULL,
    authorized_version bigint NOT NULL CHECK (authorized_version >= 0),
    dispatch_version bigint NOT NULL CHECK (dispatch_version = authorized_version + 1),
    operation_type text NOT NULL,
    idempotency_key text NOT NULL,
    payload_sha256 text NOT NULL CHECK (payload_sha256 ~ '^[0-9a-f]{64}$'),
    procedure_version text NOT NULL,
    authorization_ref text NOT NULL,
    authorization_expires_at timestamptz,
    state text NOT NULL CHECK (state IN ('dispatched','outcome_unknown','confirmed','failed_confirmed','reconciled')),
    current_version bigint NOT NULL CHECK (current_version >= dispatch_version),
    reserved_at timestamptz NOT NULL DEFAULT clock_timestamp(),
    UNIQUE (tenant_id,intent_id,attempt_id),
    UNIQUE (tenant_id,intent_id,dispatch_version),
    FOREIGN KEY (tenant_id,intent_id)
        REFERENCES bioplatform_integration.effect_intents (tenant_id,intent_id)
);
CREATE TABLE bioplatform_integration.dispatch_heads (
    tenant_id text NOT NULL,
    intent_id uuid NOT NULL,
    active_attempt_id uuid NOT NULL,
    effect_version bigint NOT NULL CHECK (effect_version >= 0),
    PRIMARY KEY (tenant_id,intent_id),
    FOREIGN KEY (tenant_id,intent_id,active_attempt_id)
        REFERENCES bioplatform_integration.dispatch_attempts (tenant_id,intent_id,attempt_id)
);
-- The immutable v1 receipt fields remain unchanged. This forward unique key
-- permits a sidecar FK to bind the receipt's full persisted context/version.
ALTER TABLE bioplatform_integration.execution_receipts
    ADD CONSTRAINT execution_receipts_attempt_binding
    UNIQUE (receipt_id,tenant_id,intent_id,intent_version);
CREATE TABLE bioplatform_integration.attempt_receipts (
    receipt_id uuid PRIMARY KEY,
    tenant_id text NOT NULL,
    intent_id uuid NOT NULL,
    attempt_id uuid NOT NULL,
    intent_version bigint NOT NULL CHECK (intent_version >= 0),
    UNIQUE (tenant_id,intent_id,attempt_id,intent_version),
    FOREIGN KEY (tenant_id,intent_id,attempt_id)
        REFERENCES bioplatform_integration.dispatch_attempts (tenant_id,intent_id,attempt_id),
    FOREIGN KEY (receipt_id,tenant_id,intent_id,intent_version)
        REFERENCES bioplatform_integration.execution_receipts
        (receipt_id,tenant_id,intent_id,intent_version)
);
REVOKE ALL ON bioplatform_integration.dispatch_attempts,
    bioplatform_integration.dispatch_heads, bioplatform_integration.attempt_receipts FROM PUBLIC;
INSERT INTO bioplatform_integration.migration_versions (migration_id,contract_version)
VALUES ('002_dispatch_attempt_ledger','bioplatform.attempt-ledger.v1');
COMMIT;
