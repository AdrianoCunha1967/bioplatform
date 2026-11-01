# Linear/Paperclip bridge — offline M10

This package prepares records and plans with Python's standard library. It has no
server, scheduler, executor, durable store, HTTP client, OAuth flow or registration.
All examples/tests use synthetic data. No integration is active.

## Canonical ownership and identities

Linear owns scope, priority, due date and human business acceptance. Paperclip
owns execution state and technical receipts. `Correlation` binds tenant, company,
internal project, Linear workspace/team/project/issue and Paperclip project/issue
IDs. Display titles never identify records. Unknown mappings fail closed; M10
does not create a mapping or infer one from a matching title.

Project projections clear both issue IDs; several mapped issues may share that
project. Ambiguous project/team/status bindings require operator reconciliation.
Issue routing uses signed `data.id`, `teamId`, `projectId`. Comment routing uses
its exact mapped `issueId`; comments produce no execution plan. Project routing
uses signed `data.id` and trusted configured project/team membership. The package
does not assume an undocumented `teamId` field on Project webhooks.

## Verified intake and commit boundary

`intake(raw_body, headers, config, store, clock)` accepts only bytes, at most
65,536, and strict JSON objects through the common parser. Duplicate keys,
noninteger JSON numbers and invalid Unicode follow the common restricted domain.
It compares HMAC-SHA256 over the untouched raw bytes using `compare_digest`,
then checks the signed millisecond `webhookTimestamp` against the injected UTC
clock (absolute difference at most 60,000 ms). It rejects duplicate header names
with different case; a future HTTP adapter must also reject repeated same-case
headers before constructing the dictionary. Routing never trusts `Linear-Event`,
caller tenant fields, secret names or arbitrary payload instructions.

Configuration fixes the secret, tenant/company/project, workspace, webhook, team,
project allowlists and exact correlations. It is provisioned by a trusted runtime;
an agent request cannot select it. The secret is hidden from dataclass reprs and
is never put into a plan, persistence envelope or log.

`TrustedPersistence.reserve_and_commit` must atomically reserve two identities,
save the complete detached payload and its hash, and commit the inbox plus its
async work reference. The adapter returns a `CommitReceipt` bound to the full
envelope hash, raw digest, keys and tenant/company/project. A valid accepted
receipt allows HTTP 200 and a persisted queue reference; a duplicate receipt
allows HTTP 200 without creating work. Conflict yields 409. Exceptions, timeout,
missing proof or mismatched proof yield 503 without an ACK/work reference.

There is no production dictionary implementation. `NondurableStore` exists only
in tests. A Python receipt is an assertion from the injected trusted adapter;
neither its type nor unit tests establish durability, isolation or exactly-once
delivery. An adapter must prove those properties with database/concurrency/crash
tests before activation. A timeout may already have committed: retain identities,
reconcile the transaction and never blindly dispatch or change the emitter.

## Delivery and replay identities

`Linear-Delivery`, when present, must be a canonical UUID v4. The provider delivery
key hashes workspace, configured webhook and header ID. This unsigned header
cannot bypass deduplication: a second key hashes the full signed JSON payload
except the delivery-time `webhookTimestamp`. Unknown fields are retained in this
snapshot but never grant routing/authority. `webhookId` identifies the webhook
configuration, and is never treated as an event ID.

Without a delivery header the bounded `derived:<sha256>` fallback uses that signed
semantic identity. Repeated semantic snapshots, including timestamp/encoding
changes, deduplicate. The same provider delivery ID with a different raw digest
is a conflict and requires reconciliation, even if the difference might be benign.
The same signed source identity under another header deduplicates. Retention,
unique constraints on both keys, and concurrent reservation are adapter duties.

The official documentation does not establish that delivery IDs, timestamps or
serialization remain identical on redelivery. No such guarantee is assumed here.
The fallback can collapse indistinguishable repeated snapshots; different payloads
at equal source timestamps are quarantined by the processing version contract.
The runtime must resolve freshness rejection of legitimate delayed deliveries by
an authoritative read/backfill policy; it must not simply widen the replay window.

## Async processing, source reads and compare-and-swap

`plan_linear` consumes an `AcceptedEvent` restored from the committed inbox. Its
receipt and hashes must still match. Only Issue/Project create/update business
fields can produce projections. Remove events require reconciliation. Unsupported
entity/actions reject at intake. Unknown changed fields ignore, generic comments
ignore, configured signed bridge-actor updates ignore, and context mismatches
quarantine. No ignored or quarantined result requests an agent run.

Issue scope edits may *request* a Paperclip run in a prepared projection. Due date
and priority projections request no run; Project projections request no issue run.
There is no executor here. Runtime policy, native authorization and durable
idempotent dispatch remain mandatory for every prepared `EffectIntent`.

`SourceVersion` includes timestamp and content digest. Older timestamps ignore;
equal timestamp/same content duplicates; equal timestamp/different content
quarantines. Timestamps are never treated as a total order for independent edits.
`SourceRead` must come from the trusted worker's authoritative native read, with
the exact mapped context and full snapshot. Changed read content quarantines.
Missing source/target revision tokens hold the plan.

Each effect carries the complete source snapshot, source version/revision,
operation, origin, correlations, projection fields, expected target revision and
the requirement for a fresh authoritative read plus atomic compare-and-swap before
apply. The opaque revision tokens belong to the adapter's reconciliation protocol;
this package does not claim Linear provides ETags or conditional GraphQL writes.
The future adapter must serialize source reconciliation, detect concurrent source
or target edits, atomically reserve the expected local versions, re-read canonical
state immediately before applying and reconcile native receipts afterward. If it
cannot enforce that contract, it must hold the effect. Offline plans cannot prove
a cross-service atomic transaction or eliminate native-read/write races.

Only current native reads can decide conflicting business fields. Paperclip edits
to scope/date/priority/acceptance quarantine instead of overwriting Linear or
alternating values. Retry cannot change payload/hash/identity to evade conflict.

## Completion, human acceptance and outage

`plan_execution` accepts authenticated Paperclip runtime events, not HTTP caller
claims. `completed` with a source revision and technical receipt prepares
`linear.propose_review`, semantic `needs_review`, using the configured native
`review_state_id`. It never grants business acceptance. Before apply the adapter
must also verify this projection will not overwrite a later business acceptance.
Execution state and receipts remain in Paperclip. A Linear outage retains that
work and leaves the same prepared projection pending.

`plan_business_acceptance` accepts a locator for a separate human business event.
The injected `TrustedBusinessAuthority.authenticate_and_read` must authenticate
the native decision, principal, tenant membership, authorization, expiry and
revocation, then return its exact context and current Linear revision. A caller
dictionary such as `approved=true` has no authority. Review/accepted native IDs
must be distinct. Decision binding and native authorization are rechecked before
dispatch; an `EffectIntent` hash or approval reference alone authorizes nothing.

`reconcile_effect` requires exact context, intent, operation ID and type,
procedure version, payload hash and external native ID in a trusted receipt.
It also recomputes the bridge
intent ID and idempotency key from the context, operation type and operation ID;
changing the type while retaining the original intent is quarantined. This is
an integrity check, not a signature or proof of authority. Older records made
with another intent/key scheme must be inventoried and reconciled before use;
do not rewrite identities for attempts with unknown outcomes. Project receipts
use project IDs. It
also requires `active_attempt_id`, supplied by a trusted worker from its durable
dispatch ledger, and an exactly matching `attempt_id` on the trusted receipt.
The worker must reserve a new attempt identity before each dispatch, retain the
same logical idempotency key across retries, bind receipts to their actual
dispatch, and prevent a new dispatch while any previous outcome remains unknown.
The effect, its version, immutable metadata (including procedure version) and
active attempt must be read as one consistent ledger
snapshot, and applying a planned transition must use CAS that fixes that version
and attempt. Otherwise a stale attempt read could be combined with a later
effect state. This function does not enforce that cross-record transaction.
Missing, malformed or mismatched attempt bindings hold reconciliation when the
rest of the receipt is valid. A receipt missing the required operation type or
procedure version is quarantined as an invalid binding; this includes legacy
receipts without those fields. Existing callers without the attempt binding therefore hold or quarantine
rather than interpreting a receipt. Do not invent an attempt binding where the
provider or runtime cannot establish it.
The current integration migration has no attempt ledger, and the existing closed
ExecutionReceipt v1 schema has no attempt field; a future adapter must establish
and persist the relationship without treating an invented field as native proof.
This pure check does not implement or authenticate the ledger, assign attempts,
prove that a provider's failure is final, or ensure external exactly-once effects.
A missing/unknown result holds; no title lookup or blind retry occurs. A confirmed
failure permits a *plan* of common graph edges appropriate to the actual current
state, ending in `failed_confirmed → prepared`. The runtime must durably persist
each edge and reauthorize before retry. Prepared/undispatched effects cannot
consume dispatch receipts; confirmed effects cannot retry after a contradictory
failure receipt.

## Sources and scope verified 2026-10-31

Context7 primary: resolved `/websites/linear_app_developers` from official Linear
developers pages. Three bounded queries covered webhook security, delivery and
retry contract, and Agent Sessions. These are current unversioned web docs;
no SDK is installed and no historical/native schema version is certified.

- [Webhooks](https://linear.app/developers/webhooks): documents raw-body
  HMAC-SHA256, signature header, signed millisecond timestamp recommendation,
  `Linear-Delivery` UUID v4, webhook/entity payload fields and HTTP 200 within
  five seconds. Failure retries occur after one minute, one hour and six hours.
  The future transport must commit within that deadline; it cannot ACK before
  durability just to meet it. The same page was checked directly as official
  fallback to distinguish the webhook configuration ID from delivery identity.
- [Agent interaction](https://linear.app/developers/agent-interaction): sessions
  expose activity and full-plan replacement. M10 leaves this an optional
  projection of Paperclip execution; no second executor or session-triggered run
  is implemented.
- [Timeline](https://linear.app/docs/timeline): official fallback because the
  Context7 result did not cover Timeline. Timeline surfaces projects; individual
  issues use list/board views. It does not prove issue-level scheduling support.

## Verification and remaining gates

Run `python3 -m unittest discover -v` from this scratch. RED logs and final GREEN
logs live in `tests/linear_bridge/`. Negative tests start from a valid signed,
mapped control and distinguish the intended rejection reason. Receipt recovery
controls use actual dispatched/outcome-unknown common states.

Activation requires separately qualified conversation plugin, Codex/VPS MCP and
Paperclip runtime identity/permissions; no session propagation is inferred. The
Paperclip host must be identified before infrastructure changes. Still absent:
durable transport/DB transaction, real authorization adapters, native CAS/race
strategy, native status discovery, network tests and crash recovery qualification.
All credentials, API calls, live events, installations, server/agent creation,
Git operations and deployment remain outside this package.
