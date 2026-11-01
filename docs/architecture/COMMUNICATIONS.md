# Offline communications contract — M11

Scope: Python 3.12 standard library records and synthetic fixtures only. Nothing
here opens a mailbox, starts a service, dispatches mail/invitations, authorizes a
runtime, schedules retries or qualifies an account. `integrations.common.protocol`
remains the sole EffectIntent, canonical JSON, digest and state graph foundation.

Adriano's Outlook UI does not establish the underlying mailbox provider. Each
consumer policy therefore says `actual_provider: unqualified`. Outlook Calendar
is the canonical meeting/invitation experience. Linear owns project deadlines.
The optional Google projection accepts one canonical Linear date, is one-way,
and cannot contain attendees or act as another RSVP/invitation source. Primitive
is a distinct agent identity; this package creates no mailbox or identity.

## Public interfaces and integrity boundary

`ConsumerPolicy` is a frozen record loaded by a future trusted runtime from its
own configuration. It pins tenant, project, mailbox, exact permitted sender and
To/Cc/Bcc addresses, per-class/total limits, procedure classes and version. It
accepts tuples only. Wildcards and display-name/header address syntax are
unsupported; arbitrary domains are never implicitly permitted. Policy and all
builders are configuration contracts, not a native authorization service.

`capture_inbound` keeps original immutable bytes/reference, source, tenant,
project, mailbox, message/event IDs, exact SHA256, and original attachment bytes
with source DocumentRef revision. `dedupe_inbound` keys by tenant, mailbox,
source system and source event ID. Replaying that same event with changed
provenance is rejected. Two messages with identical attachment bytes remain
separate provenance records. Claimed sender metadata is data and is always marked
unauthenticated; only a separately verified runtime boundary could establish
identity. No mailbox read or OCR occurs here.

`prepare_mail` returns the common EffectIntent in `prepared`, describing a
possible send while retaining a local draft. The digest includes sender, all
recipient classes, subject, body/content type, exact MIME digest/size, attachment
byte digests/metadata/source revisions, policy digest, mailbox/destination,
procedure class/version and expiry. Exact MIME bytes stay in the caller's
immutable MailDraft and originals store; envelopes contain their digest. MIME
is opaque here: a future adapter must qualify that the encoded MIME and envelope
agree before any transport. There is no MIME parser, renderer or mail server.
Callers cannot override tenant, supply a token or self-approve through builders.

`check_approved_payload` delegates binding integrity to the common helper and
also checks configured scope, policy digest and payload expiry. An approval
binding contains intent, tenant, operation, idempotency key, payload digest,
procedure version, approval reference and UTC expiration. Even a completely
self-consistent client-created binding is **not authority**. True means matching
integrity only. A production runtime must retrieve and authenticate the decision
from its native authorization resource, never trust a supplied approval object.
The fixed internal report class is merely eligible under trusted configuration;
actual sending still requires that native gate. No method changes effect state.

`prepare_calendar` binds calendar ID separately from meeting ID, explicit
create/update/cancel operation and event version. Existing single, series master
and occurrence targets are distinct. Occurrences require their own meeting ID,
series master ID and original UTC start; they cannot silently target the series.
Creation has no existing event/version and keeps a caller-stable transaction ID.
The common intent key is also retained for reconciliation.

Timed events require an IANA timezone and explicit local wall times to seconds.
Aware UTC conversion uses the installed system zoneinfo database. Ambiguous DST
requires explicit fold; nonexistent times are rejected even with fold (the
caller must select an actual wall time). All-day records use local start date
and exclusive end date, without conversion to timed events. Daily/weekly interval
and inclusive until date form a narrow recurrence contract for series masters;
there is no RRULE parser, expansion or provider mapping. Date-only Linear deadline
projections preserve the original due date as a one-day all-day record and keep
its issue/revision; calendar edits cannot write Linear. Google requires that
source and rejects invitees. Attendees create notification effects: required
attendees use exact To policy, optional use Cc; resources and hidden invitees are
unsupported. The organizer must also satisfy the sender policy. Update/cancel
requires an explicit previous-attendee snapshot, bound to the event version in
the payload. Notification policy covers the union of previous and desired
attendees, including removed invitees; clearing desired attendees cannot hide
cancellation effects. The future trusted runtime must retrieve that complete
snapshot independently. Its presence here is metadata, not native proof.

## Submission and evidence

Common states separate prepared, validated, awaiting_authorization, authorized,
dispatched, outcome_unknown, confirmed, and reconciled. No local draft counts as
sent. `recovery_action` offers only a description of the next gated step; unknown
and dispatched require reconciliation of the same submission. Destination change
is rejected. `submission_permitted` is always false in this offline package.
Common graph edges are reused; there is no second outbox or dispatch engine.

`ReconciliationQuery.from_intent` retains the exact tenant, mailbox, intent,
payload digest, correlation ID, transaction ID and explicit external ID.
`reconcile_evidence` requires that same identity and a conditional provider label.
Conditional Graph queries support only the Outlook destination. Query construction
and reconciliation reject Google projections, including manually built Graph
queries with otherwise matching identities. Google completion remains gated
until an explicit destination-compatible provider-neutral or Google evidence
contract exists; unknown creation still cannot be resubmitted.
The external ID must be resolved and bound before confirmation; a query with no
external ID cannot confirm unknown creation. For a known ID, mail delivery or
operation-specific event_created/event_updated/event_cancelled evidence can only
propose a common transition from dispatched/unknown. An accepted-pending receipt
leaves the state unchanged. A real trusted runtime must retrieve/authenticate
that evidence and resolve unknown external IDs without resubmitting. These are
synthetic receipt/query contracts, never proof of delivery in a real mailbox.

## Conditional provider references and remaining gates

Sources consulted 2026-10-31. Context7 resolved Microsoft Graph to official
Microsoft Learn `/websites/learn_microsoft_en-us_graph`; two focused queries
covered sendMail acceptance and event transaction/timezone behavior. Context7
returned general documentation, not a pinned implementation/library version.
REST **v1.0** pages below were then checked directly as official fallback for
precise resource semantics. No Graph SDK is installed or invoked.

- [Graph sendMail v1.0](https://learn.microsoft.com/en-us/graph/api/user-sendmail?view=graph-rest-1.0):
  successful 202 acknowledges acceptance; it does not establish completed delivery.
  `classify_graph_response(202)` therefore returns accepted_pending only.
- [Graph send-mail processing](https://learn.microsoft.com/en-us/graph/outlook-things-to-know-about-send-mail):
  later provider processing occurs after the response.
- [Graph event v1.0](https://learn.microsoft.com/en-us/graph/api/resources/event?view=graph-rest-1.0):
  transactionId supports redundant-create avoidance, conditional on a qualified
  provider. It proves neither exactly-once delivery nor authority to retry unknown
  submissions. Cancellation can produce attendee notifications.
- [Graph dateTimeTimeZone v1.0](https://learn.microsoft.com/en-us/graph/api/resources/datetimetimezone?view=graph-rest-1.0):
  timezone support varies by provider method. Offline IANA zones are not copied
  directly to Graph; Windows/provider mapping remains explicitly unqualified.

Real mailbox/provider identity, runtime tenant/identity, OAuth/native approval,
MIME equivalence, complete previous-attendee snapshots, provider permission and timezone mapping, durable storage/ACK,
external receipt authenticity, concurrency, recurrence mapping, transaction
behavior and end-to-end delivery/invitation tests remain gated. Plugin access,
Codex MCP on VPS and Paperclip runtime are separate qualification channels.
There were no credentials, native account operations, commits or deploys.
