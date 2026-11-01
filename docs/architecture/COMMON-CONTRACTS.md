# Common integration contracts — M06A offline candidate

These contracts describe records crossing existing systems. Paperclip authorizes effects through its native resources; n8n executes deterministic activities. Future production persistence belongs in an owned PostgreSQL schema. This package creates no coordinator, approval engine, workflow dispatcher, provider client, database, service or scheduler.

The package uses Python 3.12 standard library only. `integrations.common` exports `ContractError`, `canonical_json`, `parse_json`, `payload_hash`, `make_effect_intent`, `validate_effect_intent`, `is_transition_allowed` and `approval_binding_matches`. Importing it performs no external I/O. All examples and tests are synthetic.

## Restricted JSON representation

`canonical_json` returns compact UTF-8 JSON with sorted object keys, `ensure_ascii=False`, `separators=(',', ':')` and `allow_nan=False`. It preserves Unicode codepoints; visually similar composed/decomposed text remains distinct. This project representation does not claim general-purpose JSON canonicalization standard conformance.

Only exact Python `dict` with string keys, `list`, `str`, `bool`, `int` and `None` values are accepted. All floats, including finite values, NaN and Infinity, are rejected. Financial decimal producers must send strings. Integers must be within ±9007199254740991. Invalid surrogate codepoints, U+0000 (NUL) in any string or key, cyclic containers, other objects and nonstring keys raise `ContractError`. Rejecting NUL is an explicit project restriction for PostgreSQL JSONB/text compatibility. Escaped JSON `\u0000` is rejected after decoding; a literal backslash-u sequence remains ordinary source text. Validation never strips, substitutes, sanitizes or rewrites NUL-bearing source content; original files/inputs remain untouched and producers must surface the exception before hashing, record creation or persistence.

Canonical output is limited to 1048576 bytes. Nesting permits at most 32 containers on any path, counting a root object/list as one; scalar values do not add container depth. `parse_json` additionally limits the original UTF-8 input to 1048576 bytes, rejects duplicate decoded keys at every depth, rejects float/exponent tokens and nonstandard constants, and returns the same restricted JSON domain. It strictly decodes bytes as UTF-8. Whitespace counts toward the input byte limit.

`payload_hash` requires an object root and returns lowercase SHA256 of those canonical payload bytes. Object insertion order cannot change the digest. Changes to nested values or Unicode codepoints change it. Hash equality proves only byte representation integrity, not truth, identity or authority.

## EffectIntent

`effect-intent.schema.json` defines the exact closed record. `make_effect_intent` sets `prepared`, version `0`, null `authorization_ref` and UTC `created_at`. It takes a detached deep JSON snapshot: subsequent edits to the input cannot change the returned payload. Returned JSON containers remain editable; `validate_effect_intent` detects payload edits through digest mismatch. Callers must revalidate before use.

The validator rejects missing/extra fields, booleans as versions, malformed canonical UUIDs, invalid tenant/operation identifiers, untrimmed reference/version/key fields and controls in idempotency keys. All persisted textual metadata rejects U+0000, including procedure versions and authorization references; the schemas apply the same restriction to WorkPackage/ExecutionReceipt strings and all object keys. Timestamps use `YYYY-MM-DDTHH:MM:SS[.ffffff]Z` or `+00:00`; fractional seconds have one through six digits and calendar dates must exist. A `now` argument must be an aware datetime with UTC offset zero. Naive and nonzero-offset datetimes raise `ContractError`; they are not silently converted from another zone.

Authorized, dispatched, confirmed, outcome_unknown, failed_confirmed and reconciled records require a nonnull syntactic `authorization_ref`. Such a string is evidence linkage only. Procedure text, source-document instructions, hashes and client-supplied strings cannot grant administrative authorization.

`is_transition_allowed` answers a single immutable table lookup. It neither executes nor records a transition. The allowed edges are:

| Current | Targets |
| --- | --- |
| prepared | validated |
| validated | awaiting_authorization, rejected |
| awaiting_authorization | authorized, expired |
| authorized | dispatched, expired |
| dispatched | confirmed, outcome_unknown |
| outcome_unknown | confirmed, failed_confirmed |
| failed_confirmed | prepared |
| confirmed | reconciled |
| reconciled, rejected, expired | none |

Same-state and unknown-state edges return false. Unknown outcome cannot go directly to prepared, authorization or dispatch. Establishing a confirmed failure and deciding any later retry require native runtime policy and external evidence beyond this predicate.

## Approval binding integrity

`approval_binding_matches(intent, binding, now=...)` validates the intent and compares the exact string fields `intent_id`, `tenant_id`, `operation_type`, `idempotency_key`, `payload_sha256` and `procedure_version`. A nonempty trimmed `approval_ref` must equal the intent's nonnull `authorization_ref`. `expires_at` must be valid UTC and strictly after `now`; equality is expired. Missing, malformed, mismatched or expired bindings return false. Invalid `now` raises `ContractError` even when the records are invalid.

A true result is only a necessary integrity check. There is no API here that turns caller-provided binding data into real approval. Before an effect, a trusted production runtime must independently retrieve and authenticate the current native decision, verify the actor/tenant/permissions and policy, and determine whether dispatch remains authorized. This package does not implement that runtime or its authorization policy.

## Other standalone records

`work-package.schema.json` contains only the named common WorkPackage fields. Task/master/owner and reference identifiers are strings; dependencies, write scopes, acceptance criteria and inputs are arrays of strings. A write scope and acceptance list must each have at least one entry. `budget_ref` can be null only in `prepared`. `native_ids` is null before native resource creation, otherwise a nonempty array of closed `{system,id}` records. Creation is an external fact that this standalone record cannot prove; the trusted producer must enforce when null stops being permitted. Work states do not infer native Paperclip status or authorize execution.

`execution-receipt.schema.json` carries correlation, tenant, state, UTC time, procedure/implementation versions, closed `{system,id}` external references and evidence-reference strings. It has no payload or secret field. Producers must sanitize identifiers/references; a schema cannot detect credentials or financial data hidden in arbitrary strings or prove referenced evidence exists. A receipt alone does not prove delivery or reconciliation.

All three schemas target draft 2020-12 and close their root properties. They are integration contracts, not native Paperclip API payloads. Recursive EffectIntent payload objects intentionally allow producer-defined JSON keys. The Python validator remains necessary for lexical float rejection, duplicate keys, UTF-8 scalar validity, byte/depth bounds, real timestamps and digest equality. JSON Schema `integer` alone can accept a numeric token written as `1.0`; format enforcement also depends on a standards engine and its enabled checkers.

## Verification and gates

Run the available local suite from this repository root:

```sh
PYTHONDONTWRITEBYTECODE=1 python3 -m unittest discover -s tests -v
```

The tests cover canonical bytes, boundaries, duplicate keys, snapshot isolation, strict fields, timestamps, changed approval binding, expiry and all state edges. Fix-round regression tests additionally cover NUL values/keys, escaped NUL in parsed text/bytes, metadata and approval references, unchanged source inputs and preservation of literal backslash text. These are Python boundary checks; PostgreSQL was not executed. RED observations before safeguards and GREEN results are recorded in the coordinator's `M06A-CODE-REPORT.json`. Schemas were parsed with Python JSON and their closed shapes, references and regular expressions checked locally. No standards-engine JSON Schema conformance is claimed.

Offline tests prove no durable inbox/outbox, uniqueness under concurrent transactions, native authorization, database constraints, delivery guarantees or exactly-once effects. There is no in-memory/SQLite production substitute. PostgreSQL integration/installation remains behind M04; Paperclip changes remain behind M02/M01. M03 private publication/signing remains pending. This candidate completes only its released offline code scope, not M03 or M06A as whole milestones.

The existing M03 manifest and fixed-snapshot verifier remain historical and unchanged. No existing candidate file is regenerated. Review/revert this candidate by removing only the new common contract, integration, test and documentation files; no runtime rollback is needed because none was activated.

Technical sources supplied by the coordinator: Python's maintained `json` and `datetime` documentation for 3.12, https://docs.python.org/3.12/library/json.html and https://docs.python.org/3.12/library/datetime.html . Installed runtime verification used Python 3.12.3 and inspected the actual `json.dumps`/`json.loads` signatures and UTC datetime serialization; no additional external query was performed.
