-- Candidate for PostgreSQL 16; offline authored, not server-validated.
-- Forward only. Review docs/architecture/POSTGRES-TRANSACTION-CONTRACT.md first.
-- The deployment runner must stop and review any existing owned schema/marker.
-- No IF NOT EXISTS: pre-existing objects must not silently mask schema drift.
BEGIN;
SET LOCAL synchronous_commit = on;
SET LOCAL TIME ZONE 'UTC';

CREATE SCHEMA bioplatform_integration AUTHORIZATION CURRENT_USER;
REVOKE ALL ON SCHEMA bioplatform_integration FROM PUBLIC;

CREATE TABLE bioplatform_integration.migration_versions (
    migration_id text PRIMARY KEY,
    contract_version text NOT NULL,
    applied_at timestamptz NOT NULL DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE bioplatform_integration.source_events (
    tenant_id text NOT NULL
        CHECK (tenant_id ~ '^[A-Za-z0-9][A-Za-z0-9_.:-]{0,127}$'),
    source_system text NOT NULL
        CHECK (source_system <> '' AND source_system = btrim(source_system)),
    source_event_id text NOT NULL
        CHECK (source_event_id <> '' AND source_event_id = btrim(source_event_id)),
    payload jsonb NOT NULL CHECK (jsonb_typeof(payload) = 'object'),
    payload_sha256 text NOT NULL CHECK (payload_sha256 ~ '^[0-9a-f]{64}$'),
    source_refs jsonb NOT NULL DEFAULT '{}'::jsonb
        CHECK (jsonb_typeof(source_refs) = 'object'),
    received_at timestamptz NOT NULL DEFAULT CURRENT_TIMESTAMP,
    state text NOT NULL DEFAULT 'received'
        CHECK (state IN ('received', 'processed', 'rejected')),
    PRIMARY KEY (tenant_id, source_system, source_event_id)
);

CREATE TABLE bioplatform_integration.effect_intents (
    schema text NOT NULL DEFAULT 'bioplatform.effect-intent.v1'
        CHECK (schema = 'bioplatform.effect-intent.v1'),
    intent_id uuid PRIMARY KEY,
    tenant_id text NOT NULL
        CHECK (tenant_id ~ '^[A-Za-z0-9][A-Za-z0-9_.:-]{0,127}$'),
    operation_type text NOT NULL
        CHECK (operation_type ~ '^[a-z][a-z0-9_.-]{0,127}$'),
    idempotency_key text NOT NULL
        CHECK (char_length(idempotency_key) BETWEEN 1 AND 256
            AND idempotency_key = btrim(idempotency_key)
            AND idempotency_key !~ '[[:cntrl:]]'),
    payload jsonb NOT NULL CHECK (jsonb_typeof(payload) = 'object'),
    payload_sha256 text NOT NULL CHECK (payload_sha256 ~ '^[0-9a-f]{64}$'),
    procedure_version text NOT NULL
        CHECK (char_length(procedure_version) BETWEEN 1 AND 128
            AND procedure_version = btrim(procedure_version)),
    created_at timestamptz NOT NULL,
    updated_at timestamptz NOT NULL,
    state text NOT NULL DEFAULT 'prepared'
        CHECK (state IN (
            'prepared', 'validated', 'awaiting_authorization', 'rejected',
            'authorized', 'expired', 'dispatched', 'confirmed',
            'outcome_unknown', 'failed_confirmed', 'reconciled'
        )),
    version bigint NOT NULL DEFAULT 0 CHECK (version >= 0),
    authorization_ref text
        CHECK (authorization_ref IS NULL OR (
            char_length(authorization_ref) BETWEEN 1 AND 256
            AND authorization_ref = btrim(authorization_ref)
        )),
    authorization_expires_at timestamptz,
    CONSTRAINT effect_intents_operation_key
        UNIQUE (tenant_id, operation_type, idempotency_key),
    CONSTRAINT effect_intents_tenant_identity UNIQUE (tenant_id, intent_id),
    CONSTRAINT effect_intents_authorization_reference CHECK (
        state NOT IN ('authorized', 'dispatched', 'confirmed',
            'outcome_unknown', 'failed_confirmed', 'reconciled')
        OR authorization_ref IS NOT NULL
    )
);

CREATE TABLE bioplatform_integration.execution_receipts (
    schema text NOT NULL DEFAULT 'bioplatform.execution-receipt.v1'
        CHECK (schema = 'bioplatform.execution-receipt.v1'),
    receipt_id uuid PRIMARY KEY,
    intent_id uuid NOT NULL,
    tenant_id text NOT NULL,
    intent_version bigint NOT NULL CHECK (intent_version >= 0),
    state text NOT NULL CHECK (state IN (
        'prepared', 'validated', 'awaiting_authorization', 'rejected',
        'authorized', 'expired', 'dispatched', 'confirmed',
        'outcome_unknown', 'failed_confirmed', 'reconciled'
    )),
    occurred_at timestamptz NOT NULL,
    recorded_at timestamptz NOT NULL DEFAULT CURRENT_TIMESTAMP,
    procedure_version text NOT NULL
        CHECK (char_length(procedure_version) BETWEEN 1 AND 128
            AND procedure_version = btrim(procedure_version)),
    implementation_version text NOT NULL
        CHECK (implementation_version <> ''
            AND implementation_version = btrim(implementation_version)),
    version_refs jsonb NOT NULL DEFAULT '{}'::jsonb
        CHECK (jsonb_typeof(version_refs) = 'object'),
    external_refs jsonb NOT NULL DEFAULT '[]'::jsonb
        CHECK (jsonb_typeof(external_refs) = 'array'),
    evidence_refs jsonb NOT NULL DEFAULT '[]'::jsonb
        CHECK (jsonb_typeof(evidence_refs) = 'array'),
    CONSTRAINT execution_receipts_parent_tenant
        FOREIGN KEY (tenant_id, intent_id)
        REFERENCES bioplatform_integration.effect_intents (tenant_id, intent_id)
);

CREATE INDEX execution_receipts_intent_history
    ON bioplatform_integration.execution_receipts (tenant_id, intent_id, intent_version);

-- Runtime roles, RLS/tenant access policy and grants require deployment review.
-- Explicitly remove any PUBLIC access inherited from owner default privileges.
REVOKE ALL ON ALL TABLES IN SCHEMA bioplatform_integration FROM PUBLIC;

INSERT INTO bioplatform_integration.migration_versions (migration_id, contract_version)
VALUES ('001_integration_events_effects', 'bioplatform.common.v1');
COMMIT;
