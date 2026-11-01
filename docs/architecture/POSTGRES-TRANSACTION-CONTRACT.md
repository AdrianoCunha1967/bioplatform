# PostgreSQL integration persistence contract

This is a production-intended candidate for PostgreSQL 16, authored offline. No server, driver, SQL parser, migration runner or integration test was run. M04 must qualify the actual database, configuration, ownership, tenant access policy and deployment procedure before installation. Native Paperclip, n8n and ERP schemas are untouched. These tables are integration records, not a workflow or approval engine. Paperclip remains the native authority; n8n performs deterministic activities.

## Forward migration and review

The candidate target is `deploy/migrations/integration/001_integration_events_effects.sql`. Run it once through a reviewed deployment runner that stops on SQL errors and holds the normal deployment lock. It creates the owned `bioplatform_integration` schema and all its objects in one transaction. Its final marker is `migration_versions.migration_id = '001_integration_events_effects'`, with contract version `bioplatform.common.v1`. The reviewed migration artifact SHA-256 must also be retained in deployment evidence; the internal marker alone does not establish its contents.

Before execution, inspect the catalog for the schema and marker under the actual deployment role. A missing schema permits the first installation after review. An existing schema is a stop-and-review condition, not permission to rerun. If the connection is lost during COMMIT, reconnect and inspect both the marker and actual object definitions, constraints, indexes, owner and privileges against the reviewed artifact. A matching marker and reviewed matching definitions establish that this transaction committed; an absent schema establishes that this transaction did not install it. An existing schema without this marker, a mismatched definition, or an unreadable catalog requires investigation. Do not infer drift validation from object names, add `IF NOT EXISTS`, or repeat execution after a timeout. There is no destructive or down migration. Correct an installed defect with a separately reviewed forward migration.

The migration role owns this schema. No runtime role or PUBLIC grants are installed. PUBLIC privileges on this schema and its tables are revoked explicitly. Runtime access, separate tenant isolation/RLS policy, and an INSERT-only receipt role must be reviewed before deployment. The tenant-aware foreign key prevents a receipt from linking to another tenant's intent; it does not restrict which tenant a database role can read or write. The application must not run with the migration owner. Receipt UPDATE/DELETE and source-event deletion are outside this contract.

## Data and protocol mapping

`effect_intents` stores all exact EffectIntent v1 fields, with SQL UUIDs and `timestamptz` for protocol UUID/UTC strings. Export UUIDs as canonical strings and timestamps as UTC ISO8601. `updated_at` and nullable `authorization_expires_at` are storage metadata; omit them when exporting the strict EffectIntent record. `execution_receipts` stores all Receipt v1 fields; omit `intent_version`, `recorded_at` and `version_refs` from the strict protocol export. Callers supply UUIDs; no UUID extension is required. `version_refs` and `source_refs` are optional JSON objects of opaque references. The inbox states `received`, `processed`, `rejected` are local bookkeeping only.

PostgreSQL stores `timestamptz` as an instant, not an original timezone label. Use UTC-aware producer clocks and set the connection timezone to UTC when reading/exporting. UTC representation and clock qualification remain application/deployment responsibilities; SQL cannot recover whether an incoming timestamp string originally declared UTC. Do not infer business ordering or authorization from timestamps alone.

The application validates the canonical domain before binding JSON: object payloads, no floats/duplicate keys/invalid Unicode, JS-safe integers, depth <=32 and canonical UTF-8 <=1 MiB. It explicitly rejects U+0000 in every string value and object key, including nested payloads, and in all textual metadata before canonicalization, hashing or persistence. This application compatibility requirement is part of the corrected code contract, not a SQL validation result. It hashes the project-defined canonical bytes with lowercase SHA-256. JSONB changes textual representation, so never hash `payload::text` or claim RFC 8785 compatibility. SQL checks object shape and digest syntax, not digest equality or the entire canonical domain. Retain original canonical bytes in the approved evidence store if byte-level forensic replay is required. The receipt arrays have SQL container checks; the application checks each `{system,id}` entry and each nonempty evidence string against the strict receipt schema. Store references rather than credentials, secrets or complete financial payloads in receipts. No currency or fiscal rules are defined here.

SQL enforces allowed state membership, nonnegative versions and the syntactic authorization-reference requirement. It does not prove approval authority or enforce transition edges. The trusted runtime independently retrieves and authenticates the native Paperclip decision, verifies its exact intent/tenant/operation/key/payload digest/procedure version binding and current expiry, then applies the state machine with compare-and-swap (CAS). A caller-provided reference or binding is insufficient. Payload, digest, tenant, operation, key, procedure version and creation time are immutable after reservation; a changed payload requires a new intent/key and native decision. Never update a reserved payload to make a duplicate appear equal.

## Durability and acknowledgement

Each state-changing transaction uses explicit `synchronous_commit = on`. Before claiming durable acceptance, M04 must establish `fsync = on`, a suitable WAL/storage persistence chain and the required replication/recovery topology. Async commit or disabled fsync invalidates the intended crash guarantee. `synchronous_commit = on` alone does not promise arbitrary host/storage-loss recovery or replicated durability without a qualified synchronous replica configuration. Confirm COMMIT success before source ACK. An unconfirmed COMMIT is ambiguous and requires reconciliation by the same source identity; it is not a safe basis for ACK or a new external effect.

Persist an inbox event and COMMIT before ACKing it to the source. In a separate later transaction, atomically reserve its effect intent(s) and update the inbox to `processed`. A committed accepted duplicate can be ACKed after its digest is checked. A duplicate identity with a different payload is rejected and escalated according to the source transport's rejection policy; it must not be ACKed as the matching accepted event. A transport-specific rejection/DLQ action needs its own durable evidence policy. An ACK lost after COMMIT may lead to redelivery, which the unique source key handles.

## Parameterized transaction examples

These are logical query examples, **not driver-ready code**. Each block has its own parameter numbering. A future driver must bind values, branch on row counts, validate returned data, propagate transaction errors, and wait for successful COMMIT. No SQL string interpolation, external HTTP or native authorization network call occurs inside a database transaction. Examples assume READ COMMITTED. Retry bounded read/transaction operations on known-safe database conflicts; never turn a database retry into an HTTP retry.

### 1. Accept an inbox event

Bind `$1 tenant_id`, `$2 source_system`, `$3 source_event_id`, `$4 validated payload JSON`, `$5 canonical payload_sha256`, `$6 source_refs JSON object`.

```sql
BEGIN ISOLATION LEVEL READ COMMITTED;
SET LOCAL synchronous_commit = on;
SET LOCAL TIME ZONE 'UTC';
INSERT INTO bioplatform_integration.source_events
    (tenant_id, source_system, source_event_id, payload, payload_sha256, source_refs)
VALUES ($1, $2, $3, $4::jsonb, $5, $6::jsonb)
ON CONFLICT (tenant_id, source_system, source_event_id) DO NOTHING
RETURNING tenant_id, source_system, source_event_id, payload_sha256;
-- If no row returned, issue the following as a SEPARATE SQL command.
SELECT payload_sha256
FROM bioplatform_integration.source_events
WHERE tenant_id = $1 AND source_system = $2 AND source_event_id = $3;
-- Compare the existing digest to $5 in the application; mismatch => ROLLBACK.
COMMIT;
-- ACK only after a matching accepted event and successful COMMIT.
```

The SELECT is conditional on an insert conflict. Under READ COMMITTED, `ON CONFLICT DO NOTHING` can observe a uniqueness conflict with a row that was invisible to that statement's snapshot. A same-statement INSERT/UNION lookup can therefore return no row. The separate SELECT gets a new command snapshot; if it still returns none, do a bounded retry/read with no ACK. Other isolation levels require their own serialization-failure handling. Digest equality is evaluated for the same tenant/source/event identity; different tenants have independent identities.

### 2. Reserve one effect without overwriting a duplicate

Bind `$1 intent_id UUID`, `$2 tenant_id`, `$3 operation_type`, `$4 idempotency_key`, `$5 payload JSON`, `$6 payload_sha256`, `$7 procedure_version`, `$8 created_at UTC instant`, `$9 source_system`, `$10 source_event_id`.

```sql
BEGIN ISOLATION LEVEL READ COMMITTED;
SET LOCAL synchronous_commit = on;
SET LOCAL TIME ZONE 'UTC';
SELECT state
FROM bioplatform_integration.source_events
WHERE tenant_id = $2 AND source_system = $9 AND source_event_id = $10
FOR UPDATE;
-- Require the already committed, accepted inbox row; otherwise ROLLBACK.
INSERT INTO bioplatform_integration.effect_intents
    (intent_id, tenant_id, operation_type, idempotency_key, payload,
     payload_sha256, procedure_version, created_at, updated_at)
VALUES ($1::uuid, $2, $3, $4, $5::jsonb, $6, $7, $8::timestamptz, $8::timestamptz)
ON CONFLICT (tenant_id, operation_type, idempotency_key) DO NOTHING
RETURNING intent_id, payload_sha256, procedure_version, state, version;
-- On conflict only, separate command; compare digest AND procedure version.
SELECT intent_id, payload_sha256, procedure_version, state, version
FROM bioplatform_integration.effect_intents
WHERE tenant_id = $2 AND operation_type = $3 AND idempotency_key = $4;
-- Mismatch/missing intent => ROLLBACK; a match reuses its persisted intent_id.
UPDATE bioplatform_integration.source_events
SET state = 'processed'
WHERE tenant_id = $2 AND source_system = $9 AND source_event_id = $10
    AND state = 'received';
COMMIT;
```

Validate the source row state (`received` or an already `processed` replay), and its input relationship to the immutable intent before reservation. Never process `rejected`. The example assumes one intended effect; for multiple effects reserve the complete set before marking processed. A same UUID colliding with a different operation key is an error, not a successful duplicate. The unique effect identity is `(tenant_id, operation_type, idempotency_key)`; UUID alone does not implement operation deduplication.

### 3. Claim an authorized effect by recording dispatch before HTTP

Retrieve/authenticate the native decision outside this transaction. Bind `$1 tenant_id`, `$2 intent_id`, `$3 expected version`, `$4 exact authorization_ref`, `$5 exact payload_sha256`, `$6 exact procedure_version` from that verified immutable binding. Confirm operation/key against the retrieved intent as well. Authorization acquisition and transitions to `authorized` use the same expected-state/version pattern and require a fresh trusted decision; they are not an API for callers to self-approve.

```sql
BEGIN ISOLATION LEVEL READ COMMITTED;
SET LOCAL synchronous_commit = on;
SET LOCAL TIME ZONE 'UTC';
SELECT intent_id
FROM bioplatform_integration.effect_intents
WHERE tenant_id = $1 AND intent_id = $2::uuid
FOR UPDATE;
-- Require exactly one row and wait for lock acquisition to COMPLETE.
-- Execute the UPDATE below as a SEPARATE subsequent SQL command.
UPDATE bioplatform_integration.effect_intents
SET state = 'dispatched', version = version + 1, updated_at = CURRENT_TIMESTAMP
WHERE tenant_id = $1 AND intent_id = $2::uuid
    AND state = 'authorized' AND version = $3::bigint
    AND authorization_ref = $4 AND payload_sha256 = $5 AND procedure_version = $6
    AND (authorization_expires_at IS NULL
        OR authorization_expires_at > clock_timestamp())
RETURNING intent_id, tenant_id, operation_type, idempotency_key,
    payload, payload_sha256, procedure_version, state, version;
-- Exactly one row is required. Zero rows => ROLLBACK and re-evaluate; no HTTP.
COMMIT;
-- After confirmed COMMIT, recheck native validity/expiry at the HTTP boundary.
-- Only a still-authorized successful claimant may issue one HTTP call.
```

Store any native expiration in `authorization_expires_at` when authorizing; NULL is permitted only when the verified native decision itself has no expiry. First acquire the row lock with `SELECT ... FOR UPDATE` and wait for that command to return. Only then execute the CAS UPDATE as a separate command, evaluating expiry against a new `clock_timestamp()` while already holding the lock. A volatile clock predicate in a single UPDATE is insufficient: it may be evaluated before waiting behind another transaction that only locked the row without changing its tuple. `CURRENT_TIMESTAMP` is also unsuitable for this expiry check because it is fixed at transaction start. The separate command sequence is required, not an optional optimization. The CAS still checks the expected version/state and exact immutable binding, so a stale claimant cannot win twice.

After successful dispatch COMMIT and immediately before HTTP, the trusted runtime must recheck native authority, revocation and expiry outside the database transaction under the integration's reviewed policy. The row lock does not freeze native authorization or prevent expiry between the SQL check and HTTP. If validity is no longer established, issue no HTTP and reconcile the persisted dispatch from evidence without automatic resend. Do not hold a transaction open across HTTP or a native authorization network request. Where supported, send the stable effect idempotency identity to the external provider; its semantics must be qualified separately.

A crash after dispatch COMMIT but before HTTP is deliberately indistinguishable from a crash after the provider acted. A watchdog can classify the persisted dispatch as `outcome_unknown` with a receipt, and reconcile by the same external identity. It must not resend it. Timeout, connection loss, ambiguous non-success responses and unconfirmed provider outcomes become `outcome_unknown`. Reconcile with provider evidence to `confirmed` or `failed_confirmed`; never transition unknown directly to `prepared`/`dispatched`. Only a positively established failure permits `failed_confirmed -> prepared`, a new version, cleared authorization reference/expiry and a fresh validation/authorization cycle. Do not infer confirmed failure from a timeout or generic HTTP status alone.

### 4. Append a receipt and advance state atomically

Bind `$1 tenant_id`, `$2 intent_id`, `$3 expected version`, `$4 expected state`, `$5 target state`, `$6 receipt_id`, `$7 occurred_at UTC`, `$8 implementation_version`, `$9 external_refs JSON array`, `$10 evidence_refs JSON array`, `$11 version_refs JSON object`. The trusted runtime validates the complete receipt before beginning. The target is restricted explicitly below for result/reconciliation recording.

```sql
BEGIN ISOLATION LEVEL READ COMMITTED;
SET LOCAL synchronous_commit = on;
SET LOCAL TIME ZONE 'UTC';
WITH advanced AS (
    UPDATE bioplatform_integration.effect_intents
    SET state = $5, version = version + 1, updated_at = CURRENT_TIMESTAMP
    WHERE tenant_id = $1 AND intent_id = $2::uuid
        AND version = $3::bigint AND state = $4
        AND ((state = 'dispatched' AND $5 IN ('confirmed', 'outcome_unknown'))
          OR (state = 'outcome_unknown' AND $5 IN ('confirmed', 'failed_confirmed'))
          OR (state = 'confirmed' AND $5 = 'reconciled'))
    RETURNING tenant_id, intent_id, version, state, procedure_version
)
INSERT INTO bioplatform_integration.execution_receipts
    (receipt_id, intent_id, tenant_id, intent_version, state, occurred_at,
     procedure_version, implementation_version, external_refs, evidence_refs, version_refs)
SELECT $6::uuid, intent_id, tenant_id, version, state, $7::timestamptz,
    procedure_version, $8, $9::jsonb, $10::jsonb, $11::jsonb
FROM advanced
RETURNING receipt_id, intent_id, tenant_id, intent_version, state;
-- Exactly one receipt required; zero => ROLLBACK and reconcile the current row.
COMMIT;
```

An insertion failure rolls back the state advance. A receipt-ID collision is not silently ignored; after rollback, read the existing receipt and compare its full validated identity/content before treating it as the same completed recording. A missing/ambiguous COMMIT outcome requires read reconciliation by receipt ID and intent/version. Receipt history references the resulting version, not a foreign key to the parent's mutable current version. Parent tenant+intent foreign key remains permanent; version-state equality at creation is achieved by this atomic query. Direct privileged writes can bypass that relation, so runtime role/query design is a deployment gate. No exactly-once claim is made: the database provides local uniqueness and atomicity; the external effect/receipt gap still requires reconciliation.

## Required future PostgreSQL integration verification

Run against the qualified real PostgreSQL version with a real driver, isolated synthetic tenants and explicit cleanup of that disposable test database. These are acceptance cases, not claims of tests already executed:

1. Execute the migration once; inspect actual constraints/owners/privileges/marker. Re-execution must fail and roll back without modifying existing objects. Simulate migration failure before COMMIT and reconnect to prove no partial schema/marker. Inspect recovery after a deliberately ambiguous commit; do not infer success from a timeout.
2. Insert same source identity+digest twice: one row, matching duplicate accepted only after read/commit. Change nested payload+canonical digest with the same identity: rejection, original unchanged. Same source/event in a different tenant must remain independent. Same effect operation/key+digest/procedure returns the persisted UUID; changed digest or procedure rejects. Different tenants/operations must not collide. Different operation identity with a reused UUID must fail.
3. Discriminate every requested DB safeguard: invalid lowercase digest syntax, negative version, scalar/array payload, unknown state, required missing authorization ref and receipt-parent tenant mismatch must fail. Valid referenced authorized states and correctly bound receipts must succeed. Document application-only canonical/receipt-entry checks separately, including explicit rejection of U+0000 in nested string values, object keys and textual metadata before binding; do not call a static or mock check PostgreSQL compatibility proof.
4. With two real connections, hold an uncommitted insert; a competing ON CONFLICT waits. Commit then confirm the loser uses a separate command snapshot to read the winner. Repeat with rollback to prove the waiting insert can win. Exercise the absent same-statement visibility case rather than relying on sequential calls.
5. Race two workers at the same authorized version. Exactly one CAS advances to dispatched. The loser causes no HTTP. Test expired authorization, stale expected version, zero-row updates, wrong tenant and a disallowed unknown-to-retry transition. Add this discriminating expiry-wait case: connection A locks an authorized row with `SELECT ... FOR UPDATE` and makes no tuple update; connection B starts its dispatch sequence before authorization expires and blocks on its initial SELECT FOR UPDATE; A releases the lock only after expiry; B then executes the separate clock-checked CAS UPDATE and must return zero rows, emit no HTTP, and roll back. Instrument the ordering explicitly rather than depending on arbitrary sleeps. Also test the required native-authority recheck immediately before HTTP after dispatch COMMIT. Verify receipt insertion failure/duplicate-ID conflict rolls back the paired state update.
6. Roll back inbox acceptance and prove no source ACK is emitted. Inject process/connection termination before commit, after commit before ACK, and around dispatch commit/HTTP/receipt commit in a future instrumented runtime. Verify accepted inbox redelivery, receipt reconciliation, and unknown outcomes cause no blind resend. An in-memory/mock HTTP test cannot prove PostgreSQL crash durability.
7. Qualify fsync, synchronous_commit, storage/WAL, recovery/replica policy and trusted role permissions; test tenant data access separately from foreign-key integrity. Verify historical receipts cannot be updated/deleted by the receipt-writing runtime. Export timestamps/UUIDs and strict protocol records to prove storage metadata does not leak into `additionalProperties: false` records.

Offline review can check whitespace and read statement text only. It cannot establish SQL parse/execute correctness, concurrency behavior, permission enforcement, crash persistence, native authorization or provider idempotency. No fake grep tests or mock database substitutes are integration proof.

## Reference policy

The coordinator already resolved PostgreSQL 16 documentation; no new queries were made here. See the M06A source policy. Relevant official references: [COMMIT](https://www.postgresql.org/docs/16/sql-commit.html), [transaction isolation](https://www.postgresql.org/docs/16/transaction-iso.html), [asynchronous commit](https://www.postgresql.org/docs/16/wal-async-commit.html), [INSERT / ON CONFLICT](https://www.postgresql.org/docs/16/sql-insert.html). The actual deployment version remains an M04 qualification gate.
