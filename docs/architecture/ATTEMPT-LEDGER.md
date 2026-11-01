# Durable dispatch attempt ledger — local candidate

This PostgreSQL16/psycopg3 candidate supplies internal persistence helpers only.
It does not complete C1-14 or M10 activation. There is no provider, scheduler,
HTTP executor, authorization endpoint, rearm API, retry loop or native IAM adapter.
Production consumers remain gated. The ExecutionReceipt v1 field schema and migration001 artifact are unchanged.
Migration002 adds a composite unique constraint to the existing receipt table so
the new receipt-link FK fixes receipt ID, tenant, intent and version together.

## Transaction and identity contract

Review and install `002_dispatch_attempt_ledger.sql` once after reviewed migration001.
It adds dispatch_attempts, dispatch_heads and attempt_receipts within one transaction.
No extension, role, grant, RLS policy or external database is provisioned. A marker
alone does not prove schema identity; retain the migration hash and inspect object
constraints, owners and privileges. Existing objects, installation failures and
unconfirmed COMMIT require investigation, never an automatic migration rerun.

`claim(conn, binding=..., expected_version=..., attempt_id=...)` takes a dedicated
idle psycopg3 autocommit connection outside pipeline mode. The caller supplies a
canonical UUID before the operation. The helper locks the effect first, then its
existing head/attempt. A separate subsequent CAS checks authorized state, expected
version, exact tenant/intent/operation/key/digest/procedure/authorization reference
and native expiry. Expiry is evaluated by clock_timestamp after lock acquisition.
It recomputes the stored payload digest using the v1 restricted canonical domain;
matching digest strings alone would be insufficient.

Effect authorized→dispatched, version advance, attempt reservation and active head
are committed in the same transaction with synchronous_commit=on and fsync checked.
Success is returned only after acknowledged COMMIT; an outer transaction/savepoint
cannot masquerade as a committed claim. Attempts retain the authorized and dispatch
versions plus immutable binding. The logical idempotency key is unchanged across
attempts. A prior unknown/dispatched/successful attempt cannot be replaced. A prior
failed_confirmed attempt can only be replaced after a separately trusted new
validation/authorization cycle at a later effect version. This package does not
implement that cycle.

A binding dictionary, correct dataclass, digest or reference does **not** prove
native authority. The trusted future consumer must independently authenticate and
read the native decision, principal, tenant permissions, source and target versions,
revocation and expiry. Revalidate these immediately before any external I/O after
claim COMMIT. These helpers must not be exposed as an agent/client selfapproval API.
A committed claim is deliberately inconclusive about whether external I/O occurred.

`snapshot(conn, tenant_id=..., intent_id=...)` reads effect, head, active attempt
and linked receipts in a single SQL statement snapshot. It validates the current
cross-record fence and recomputes the payload digest. SQL timestamps are exported
as UTC. Reconciliation must carry the returned effect version **and** active attempt
ID into `record_result`, which locks and CAS-fences both. No stale receipt can advance
the current attempt. Nested receipt occurred_at/recorded_at are also normalized
to UTC; opaque strings inside payloads or version_refs are preserved. Known receipts/history remain available to reconcile conflicts.

`record_result(..., target=..., receipt=...)` accepts trusted, already verified
observations, never raw provider HTTP status. It permits dispatched→confirmed or
outcome_unknown; unknown→confirmed or failed_confirmed; confirmed→reconciled. It
updates effect, head and attempt together, inserts an unchanged v1 execution receipt,
and records its attempt linkage atomically. Receipt insertion errors roll back all
state changes. Confirmed results require nonempty evidence references, but their
presence cannot authenticate evidence or prove final failure. That proof belongs
to the qualified native adapter. Generic errors/timeouts/status codes become unknown,
which blocks dispatch. This package never turns unknown into a new dispatch.

`CommitUnconfirmed.identity` retains the same attempt and, for result recording,
receipt identity when the COMMIT acknowledgement is missing. On a new connection,
`read_attempt(..., attempt_id=...)` obtains the requested attempt, current effect/head
and linked receipts in one statement. Verify the exact intended receipt and binding;
a historical attempt is explicitly not the current fence. Readback is observation,
never dispatch/resend permission. Missing, mismatched or still ambiguous data requires
hold/investigation. Do not call claim again, allocate another attempt, switch emitter
or resend after an unconfirmed COMMIT. No transparent database retry is implemented. Public helpers convert psycopg driver
errors to StorageError with a fixed message and only an allowlisted SQLSTATE.
CommitUnconfirmed suppresses driver exception chaining. These helpers are internal:
future callers must expose structured safe outcomes, never exception internals,
raw driver errors, SQL, DSNs or diagnostic tracebacks to agents/clients/log sinks.

## Local synthetic evidence and remaining gates

Run from the repository with the already qualified scratch interpreter:

```sh
/home/aiops/scratch/bioplatform-master-execution-20261031/M06A-postgres-runtime-20261101/venv/bin/python -m tests.common.attempt_ledger_pg --execute-disposable-local
```

The explicit harness accepts no DSN and clears inherited PG environment variables.
It takes the existing HEAVY-VPS.lock nonblockingly, creates a fresh private cluster
and socket directory, rejects root, disables TCP and verifies the actual data path,
PG16, fsync/on and synchronous_commit/on. Existing qualified runtime wrappers/share
files and psycopg are reused. Per-run handles.json records exact cluster/socket and
start/stop/restart states, settings and driver version; ambiguous start/stop preserves
the resources for investigation. Clusters remain stopped and preserved for review.
No existing cluster, service, canary or customer/API data is used.

Offline unittest discovery and CI execute the existing 269 offline tests with no
PG skips and do not execute PostgreSQL cases. The explicit module
`tests.common.pg_attempt_ledger_cases` is outside the `test*.py` discovery pattern;
the harness imports it by name and explicitly loads its complete 14-case suite.
Invoking those cases without the private-cluster harness fails rather than skips.
No CI workflow requirement has been relaxed and no PG coverage is claimed for CI.

Real PostgreSQL tests cover two connections with one winning claim, tenant/binding/
version rejection, a lock-only blocker held beyond authorization expiry with observed
pg_stat_activity Lock wait, corrupted payload digest, stale receipt/version fences,
an actual old attempt against a current unknown attempt, atomic receipt collision
rollback, outer-transaction rejection and restart persistence. Regression cases compare a recorded result with a snapshot
and same-attempt readback after changing the session timezone to +03:00, and reject
receipt links with wrong tenant, intent or version while accepting a valid link. The COMMIT uncertainty
case injects loss of acknowledgement in a psycopg Connection subclass **after the
real server COMMIT returns**, then reconciles the same attempt ID on another
connection. It tests conservative application handling; it is not a physical network
cut or host/storage failure experiment. Restart is a controlled local fast stop/start,
not proof of crash, power loss, storage loss or replicated recovery.

All fixture SQL runs as the synthetic cluster owner to prepare states. This is not
a production client permission model. Runtime roles, least privilege, tenant RLS,
INSERT-only receipt policy, direct-write protection, migration deployment review,
native authority/source fencing, adapter evidence provenance, provider idempotency
and full recovery remain separate gates. Migration constraints do not authenticate
caller claims, freeze privileged writes or supply external exactly-once semantics.
Plugin, Codex/VPS MCP and Paperclip identity/permissions remain separately unqualified
by this test. No runtime credential/session propagation is claimed.

Context7 was primary: resolved `/websites/postgresql` (target16) and
`/websites/psycopg_psycopg3` (general psycopg3 docs), and queried only public technical
terms. Returned maintainer documentation supports the separate row lock and actual
clock check, command snapshots and transaction ownership:

- [PostgreSQL16 transaction isolation](https://www.postgresql.org/docs/16/transaction-iso.html)
- [PostgreSQL16 explicit locking](https://www.postgresql.org/docs/16/explicit-locking.html)
- [PostgreSQL16 time functions](https://www.postgresql.org/docs/16/functions-datetime.html)
- [Psycopg3 transaction management](https://www.psycopg.org/psycopg3/docs/basic/transactions.html)

No documentation claim qualifies storage durability. Actual PG and driver versions,
settings, test logs and artifact hashes are retained in the private engineering report.
