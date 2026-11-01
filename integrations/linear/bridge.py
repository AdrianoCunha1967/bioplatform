"""Offline intake and pure plans. Injected adapters are TRUSTED runtime boundaries.

There is deliberately no database, HTTP server, executor, OAuth client, or default
store. A CommitReceipt is an adapter assertion, not proof of crash durability.
Plans are prepared EffectIntents, never permission to apply an external write.
"""
from dataclasses import asdict, dataclass, field
from datetime import UTC, datetime, timedelta
import hashlib
import hmac
import re
from typing import Callable, Protocol
from uuid import UUID, NAMESPACE_URL, uuid5

from integrations.common import (
    ContractError, canonical_json, is_transition_allowed, make_effect_intent,
    parse_json, payload_hash, validate_effect_intent,
)

PROCEDURE_VERSION = "linear-bridge.offline.v1"
MAX_BODY_BYTES = 65_536
ISSUE_FIELDS = frozenset({"title", "description", "priority", "dueDate"})
PROJECT_FIELDS = frozenset({"name", "description", "priority", "targetDate"})
SCOPE_FIELDS = frozenset({"title", "name", "description"})
CANONICAL_BUSINESS_FIELDS = ISSUE_FIELDS | PROJECT_FIELDS | {"scope", "businessAcceptance"}


def _text(value, maximum=128):
    return (type(value) is str and 0 < len(value) <= maximum and value == value.strip()
            and all(ord(char) >= 32 and not 127 <= ord(char) <= 159 for char in value))


def _utf8_text(value):
    if not _text(value, 256):
        return False
    try:
        value.encode("utf-8", errors="strict")
    except UnicodeEncodeError:
        return False
    return True


def _utc(now):
    if not isinstance(now, datetime) or now.tzinfo is None or now.utcoffset() != timedelta(0):
        raise ContractError("aware UTC clock required")
    return now


def _timestamp(value):
    if type(value) is not str or re.fullmatch(
            r"\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}(?:\.\d{1,6})?(?:Z|\+00:00)", value) is None:
        raise ContractError("UTC source timestamp required")
    try:
        return datetime.fromisoformat(value).astimezone(UTC)
    except ValueError as exc:
        raise ContractError("invalid source timestamp") from exc


def _snapshot(value):
    return parse_json(canonical_json(value))


@dataclass(frozen=True)
class Correlation:
    tenant_id: str
    company_id: str
    project_id: str
    linear_workspace_id: str
    linear_team_id: str
    linear_project_id: str
    linear_issue_id: str | None
    paperclip_project_id: str
    paperclip_issue_id: str | None
    review_state_id: str
    accepted_state_id: str | None = None

    def __post_init__(self):
        for key, value in asdict(self).items():
            if key in {"linear_issue_id", "paperclip_issue_id", "accepted_state_id"} and value is None:
                continue
            if not _text(value):
                raise ContractError("invalid correlation field: " + key)
        if (self.linear_issue_id is None) != (self.paperclip_issue_id is None):
            raise ContractError("both issue IDs must be supplied together")
        if self.accepted_state_id == self.review_state_id:
            raise ContractError("review and business acceptance states must be distinct")

    def as_dict(self):
        return asdict(self)

    def for_entity(self, entity):
        result = self.as_dict()
        if entity == "Project":
            result["linear_issue_id"] = None
            result["paperclip_issue_id"] = None
        return result


@dataclass(frozen=True)
class IntakeConfig:
    tenant_id: str
    company_id: str
    project_id: str
    workspace_id: str
    team_ids: frozenset[str]
    project_ids: frozenset[str]
    webhook_ids: frozenset[str]
    secret: bytes = field(repr=False)
    correlations: tuple[Correlation, ...]
    bridge_actor_ids: frozenset[str] = frozenset()

    def __post_init__(self):
        if type(self.secret) is not bytes or not self.secret:
            raise ContractError("configured signing secret required")
        for values in (self.team_ids, self.project_ids, self.webhook_ids, self.bridge_actor_ids):
            if type(values) is not frozenset or any(not _text(v) for v in values):
                raise ContractError("immutable configured allowlists required")
        if not self.team_ids or not self.project_ids or not self.webhook_ids:
            raise ContractError("empty intake allowlist")
        if type(self.correlations) is not tuple or not self.correlations:
            raise ContractError("trusted exact correlations required")
        seen = set()
        destinations = set()
        for mapping in self.correlations:
            if not isinstance(mapping, Correlation) or (
                mapping.tenant_id, mapping.company_id, mapping.project_id, mapping.linear_workspace_id
            ) != (self.tenant_id, self.company_id, self.project_id, self.workspace_id):
                raise ContractError("correlation outside configured tenant context")
            if mapping.linear_team_id not in self.team_ids or mapping.linear_project_id not in self.project_ids:
                raise ContractError("correlation outside configured project/team")
            key = (mapping.linear_project_id, mapping.linear_issue_id)
            target = (mapping.paperclip_project_id, mapping.paperclip_issue_id)
            if key in seen or target in destinations:
                raise ContractError("ambiguous exact correlation")
            seen.add(key)
            destinations.add(target)


@dataclass(frozen=True)
class CommitReceipt:
    outcome: str
    commit_ref: str
    delivery_key: str
    source_key: str
    raw_sha256: str
    record_sha256: str
    tenant_id: str
    company_id: str
    project_id: str
    queue_ref: str | None


class TrustedPersistence(Protocol):
    def reserve_and_commit(self, event: dict) -> CommitReceipt:
        """Atomically reserve BOTH delivery_key and source_key and commit inbox/work.

        Return only after durable commit. Same delivery/different raw digest is a
        conflict. A derived delivery_key is a semantic identity: same source_key
        deduplicates even if timestamp/encoding changes. The source_key also
        deduplicates across distinct provider delivery headers. Unique constraints,
        concurrency and recovery belong to adapter.
        accepted queue_ref names persisted async work in this SAME transaction;
        duplicate means prior accepted work is durable; conflict creates no work.
        Timeout is uncertain; retain keys, reconcile, never blindly dispatch.
        """
        ...


@dataclass(frozen=True)
class AcceptedEvent:
    envelope: dict
    receipt: CommitReceipt


@dataclass(frozen=True)
class IntakeResult:
    status: int
    reason: str
    queue_ref: str | None = None
    accepted_event: AcceptedEvent | None = None


def _receipt_matches(receipt, event):
    if not isinstance(receipt, CommitReceipt) or not _text(receipt.commit_ref, 256):
        return False
    if receipt.outcome not in {"accepted", "duplicate", "conflict"}:
        return False
    for name in ("delivery_key", "source_key", "raw_sha256"):
        if getattr(receipt, name) != event[name]:
            return False
    if receipt.record_sha256 != payload_hash(event):
        return False
    for name in ("tenant_id", "company_id", "project_id"):
        if getattr(receipt, name) != event["context"][name]:
            return False
    return (_text(receipt.queue_ref, 256) if receipt.outcome == "accepted" else receipt.queue_ref is None)


def _resolve_context(payload, config):
    data = payload.get("data")
    if type(data) is not dict or payload.get("organizationId") != config.workspace_id:
        return None
    if type(payload.get("webhookId")) is not str or payload["webhookId"] not in config.webhook_ids:
        return None
    entity = payload["type"]
    issue_id = data.get("id" if entity == "Issue" else "issueId")
    candidates = []
    for mapping in config.correlations:
        issue_matches = (_text(issue_id) and _text(mapping.linear_issue_id)
                         and _text(mapping.paperclip_issue_id) and issue_id == mapping.linear_issue_id)
        if entity == "Issue" and issue_matches and (data.get("teamId"), data.get("projectId")) == (
                mapping.linear_team_id, mapping.linear_project_id):
            candidates.append(mapping.for_entity(entity))
        elif entity == "Comment" and issue_matches:
            candidates.append(mapping.for_entity(entity))
        elif entity == "Project" and data.get("id") == mapping.linear_project_id:
            # Project team membership comes from trusted mapping, not an invented payload field.
            candidates.append(mapping.for_entity(entity))
    unique = {canonical_json(candidate) for candidate in candidates}
    return parse_json(next(iter(unique))) if len(unique) == 1 else None


def intake(raw_body, headers, *, config: IntakeConfig, store: TrustedPersistence,
           clock: Callable[[], datetime]) -> IntakeResult:
    """Verify before reservation; acknowledge ONLY adapter-committed inbox/work.

    An HTTP transport must retain duplicate headers and reject ambiguity before
    converting to this dict. No inline worker, network call or transient queue.
    """
    if type(raw_body) is not bytes:
        return IntakeResult(400, "body")
    if len(raw_body) > MAX_BODY_BYTES:
        return IntakeResult(413, "body")
    if type(headers) is not dict or any(type(key) is not str for key in headers):
        return IntakeResult(400, "headers")
    normalized = {key.lower(): value for key, value in headers.items()}
    if len(normalized) != len(headers):
        return IntakeResult(400, "headers")
    signature = normalized.get("linear-signature")
    if (type(signature) is not str or re.fullmatch(r"[0-9a-fA-F]{64}", signature) is None
            or not hmac.compare_digest(bytes.fromhex(signature), hmac.digest(config.secret, raw_body, "sha256"))):
        return IntakeResult(401, "signature")
    content_type = normalized.get("content-type", "application/json")
    if type(content_type) is not str or content_type.split(";", 1)[0].strip().lower() != "application/json":
        return IntakeResult(415, "content_type")
    try:
        payload = parse_json(raw_body)
        if type(payload) is not dict:
            raise ContractError("object required")
    except ContractError:
        return IntakeResult(400, "json")
    try:
        now = _utc(clock())
    except (ContractError, TypeError, ValueError):
        return IntakeResult(503, "clock")
    timestamp = payload.get("webhookTimestamp")
    if type(timestamp) is not int or abs(int(now.timestamp() * 1000) - timestamp) > 60_000:
        return IntakeResult(401, "timestamp")
    if (type(payload.get("type")) is not str or type(payload.get("action")) is not str
            or payload["type"] not in {"Issue", "Project", "Comment"}
            or payload["action"] not in {"create", "update", "remove"}):
        return IntakeResult(422, "event_not_allowlisted")
    context = _resolve_context(payload, config)
    if context is None:
        return IntakeResult(403, "context")
    delivery = normalized.get("linear-delivery")
    if delivery is not None:
        try:
            delivery_uuid = UUID(delivery) if type(delivery) is str else None
            if delivery_uuid is None or delivery_uuid.version != 4 or str(delivery_uuid) != delivery:
                raise ValueError("not canonical v4")
        except (ValueError, AttributeError):
            return IntakeResult(400, "delivery")
    signed_identity = {key: value for key, value in payload.items() if key != "webhookTimestamp"}
    source_key = "source:" + payload_hash(signed_identity)
    delivery_key = ("delivery:" + payload_hash({"organizationId": payload["organizationId"],
                    "webhookId": payload["webhookId"], "delivery": delivery}) if delivery is not None
                    else "derived:" + source_key.removeprefix("source:"))
    event = {"schema": "bioplatform.linear-inbox.v1", "context": context,
             "origin": "linear", "operation_id": source_key, "source_key": source_key,
             "delivery_key": delivery_key, "raw_sha256": hashlib.sha256(raw_body).hexdigest(),
             "payload_sha256": payload_hash(payload), "payload": _snapshot(payload),
             "bridge_actor_ids": sorted(config.bridge_actor_ids), "processing": "async_reconciliation"}
    try:
        receipt = store.reserve_and_commit(_snapshot(event))
        if not _receipt_matches(receipt, event):
            return IntakeResult(503, "commit_unproven")
    except Exception:
        # Never assume rollback after timeout, and never log body/secret here.
        return IntakeResult(503, "commit_unproven")
    if receipt.outcome == "conflict":
        return IntakeResult(409, "delivery_conflict")
    if receipt.outcome == "duplicate":
        return IntakeResult(200, "duplicate")
    return IntakeResult(200, "accepted", receipt.queue_ref, AcceptedEvent(_snapshot(event), receipt))


@dataclass(frozen=True)
class SourceVersion:
    updated_at: str
    payload_sha256: str


@dataclass(frozen=True)
class SourceRead:
    """Native read obtained by the trusted worker, never an inbound webhook field.

    revision is adapter-owned CAS token/read generation, NOT a claim that Linear
    exposes ETags/conditional mutations. Runtime needs serialized reconciliation
    and immediate authoritative re-read; without enforceable CAS it must hold.
    """
    context: Correlation
    revision: str
    data: dict


def _plan(disposition, reason, *, effects=None, agent_run=False):
    return {"disposition": disposition, "reason": reason, "effects": effects or [],
            "agent_run": agent_run, "preserve_paperclip_work": True}


def _effect(mapping, operation, operation_id, payload, now):
    key = "linear-bridge:" + payload_hash({"context": payload["correlation"],
                                          "operation": operation, "operation_id": operation_id})
    return make_effect_intent(intent_id=str(uuid5(NAMESPACE_URL, key)), tenant_id=mapping.tenant_id,
                              operation_type=operation, idempotency_key=key, payload=payload,
                              procedure_version=PROCEDURE_VERSION, now=now)


def plan_linear(event: AcceptedEvent, mapping: Correlation, *, authoritative: SourceRead,
                target_revision: str, now: datetime, last_version: SourceVersion | None = None):
    """Pure inbox worker plan; no source timestamp is used as total-order/CAS proof."""
    _utc(now)
    if not isinstance(event, AcceptedEvent):
        return _plan("quarantined", "commit_unproven")
    envelope = event.envelope
    try:
        if not _receipt_matches(event.receipt, envelope) or event.receipt.outcome != "accepted":
            return _plan("quarantined", "commit_unproven")
        payload = envelope["payload"]
        if payload_hash(payload) != envelope["payload_sha256"]:
            return _plan("quarantined", "payload_integrity")
        entity = payload["type"]
        if envelope["context"] != mapping.for_entity(entity):
            return _plan("quarantined", "context")
        if entity == "Issue" and (
                not _text(mapping.linear_issue_id) or not _text(mapping.paperclip_issue_id)
                or type(payload.get("data")) is not dict or not _text(payload["data"].get("id"))
                or payload["data"]["id"] != mapping.linear_issue_id):
            return _plan("quarantined", "context")
        if entity == "Comment":
            return _plan("ignored", "comment")
        if entity not in {"Issue", "Project"} or payload["action"] not in {"create", "update", "remove"}:
            return _plan("quarantined", "event_not_allowlisted")
        actor = payload.get("actor")
        if type(actor) is dict and actor.get("id") in envelope["bridge_actor_ids"]:
            return _plan("ignored", "reflected_origin")
        if payload["action"] == "remove":
            return _plan("quarantined", "removal_requires_reconciliation")
        data = payload["data"]
        current = _timestamp(data.get("updatedAt"))
        digest = payload_hash(data)
        if last_version is not None:
            previous = _timestamp(last_version.updated_at)
            if current < previous:
                return _plan("ignored", "stale_version")
            if current == previous:
                if digest == last_version.payload_sha256:
                    return _plan("ignored", "duplicate_version")
                return _plan("quarantined", "equal_version_conflict")
        if not isinstance(authoritative, SourceRead) or authoritative.context.for_entity(entity) != mapping.for_entity(entity):
            return _plan("quarantined", "context")
        if not _text(authoritative.revision, 256) or not _text(target_revision, 256):
            return _plan("quarantined", "cas_required")
        if payload_hash(authoritative.data) != digest:
            return _plan("quarantined", "authoritative_source_changed")
        fields = ISSUE_FIELDS if entity == "Issue" else PROJECT_FIELDS
        changed = fields if payload["action"] == "create" else payload.get("updatedFrom", {}).keys()
        selected = fields.intersection(changed)
        if not selected:
            return _plan("ignored", "no_allowlisted_change")
        if any(name not in data for name in selected):
            return _plan("quarantined", "incomplete_snapshot")
        agent_run = entity == "Issue" and bool(selected.intersection(SCOPE_FIELDS))
        effect_payload = {"correlation": mapping.for_entity(entity), "entity": entity,
            "source_snapshot": payload, "source_version": {"updated_at": data["updatedAt"], "payload_sha256": digest},
            "source_revision": authoritative.revision, "operation_id": envelope["operation_id"],
            "origin": "linear_bridge", "canonical_owner": "linear", "business_accepted": False,
            "fields": {name: data[name] for name in sorted(selected)}, "request_agent_run": agent_run,
            "preconditions": {"source_revision": authoritative.revision, "source_payload_sha256": digest,
                              "target_revision": target_revision, "authoritative_read_before_apply": True,
                              "atomic_compare_and_swap_required": True}}
        effect = _effect(mapping, "paperclip.sync_scope", envelope["operation_id"], effect_payload, now)
        return _plan("planned", "canonical_linear_projection", effects=[effect], agent_run=agent_run)
    except (ContractError, KeyError, TypeError, AttributeError):
        return _plan("quarantined", "invalid_event")


def plan_execution(event: dict, mapping: Correlation, *, linear_revision: str,
                   now: datetime, linear_available=True):
    """Trusted Paperclip runtime input only; technical completion is a review proposal."""
    _utc(now)
    if type(event) is not dict or event.get("context") != mapping.as_dict():
        return _plan("quarantined", "context")
    try:
        canonical_json(event)
    except ContractError:
        return _plan("quarantined", "invalid_event")
    if event.get("origin") == "linear_bridge":
        return _plan("ignored", "reflected_origin")
    if event.get("origin") != "paperclip":
        return _plan("quarantined", "untrusted_origin")
    changed = event.get("changed_fields")
    if type(changed) is not list or any(type(name) is not str for name in changed):
        return _plan("quarantined", "invalid_event")
    if type(event.get("state")) is not str:
        return _plan("quarantined", "invalid_event")
    if set(changed).intersection(CANONICAL_BUSINESS_FIELDS):
        return _plan("quarantined", "canonical_owner_conflict")
    if "approved" in event or event.get("state") in {"accepted", "business_accepted"}:
        return _plan("quarantined", "business_authority_required")
    if not changed or set(changed) - {"state", "receipt_id"}:
        return _plan("ignored", "no_allowlisted_change")
    if event.get("state") != "completed":
        return _plan("ignored", "execution_retained_in_paperclip")
    if not all(_text(event.get(key), 256) for key in ("operation_id", "source_revision", "receipt_id")):
        return _plan("quarantined", "execution_receipt_required")
    if not _text(linear_revision, 256):
        return _plan("quarantined", "cas_required")
    if mapping.linear_issue_id is None:
        return _plan("quarantined", "issue_mapping_required")
    payload = {"correlation": mapping.as_dict(), "entity": "Issue", "source_snapshot": event,
               "source_revision": event["source_revision"], "operation_id": event["operation_id"],
               "origin": "linear_bridge", "canonical_owner": "paperclip_execution",
               "native_state_id": mapping.review_state_id, "business_accepted": False,
               "receipt_id": event["receipt_id"], "semantic_status": "needs_review",
               "preconditions": {"target_revision": linear_revision,
                                 "must_not_override_business_acceptance": True,
                                 "authoritative_read_before_apply": True, "atomic_compare_and_swap_required": True}}
    effect = _effect(mapping, "linear.propose_review", event["operation_id"], payload, now)
    return _plan("planned" if linear_available else "pending_projection", "technical_needs_review", effects=[effect])


@dataclass(frozen=True)
class BusinessDecision:
    reference: str
    principal_id: str
    context: Correlation
    linear_revision: str
    decision: str


class TrustedBusinessAuthority(Protocol):
    def authenticate_and_read(self, reference: str) -> BusinessDecision | None:
        """Authenticate HUMAN/native business decision and membership/permission.

        Reference is a locator, not a client-controlled grant. Must independently
        read authoritative native evidence, reject revoked/expired decisions and
        bind exact context and source revision. No implementation in this package.
        """
        ...


def plan_business_acceptance(reference, mapping: Correlation, *, authority: TrustedBusinessAuthority,
                             linear_revision: str, now: datetime):
    _utc(now)
    if not _text(reference, 256):
        return _plan("quarantined", "business_authority_required")
    try:
        decision = authority.authenticate_and_read(reference)
    except Exception:
        decision = None
    if not isinstance(decision, BusinessDecision) or not _text(decision.principal_id) or decision.decision != "accept":
        return _plan("quarantined", "business_authority_required")
    if (decision.reference != reference or decision.context != mapping or
            not _text(linear_revision, 256) or decision.linear_revision != linear_revision):
        return _plan("quarantined", "decision_binding_conflict")
    if mapping.accepted_state_id is None or mapping.linear_issue_id is None:
        return _plan("quarantined", "native_acceptance_mapping_required")
    payload = {"correlation": mapping.as_dict(), "entity": "Issue", "source_snapshot": asdict(decision),
               "operation_id": reference, "origin": "linear_bridge", "native_state_id": mapping.accepted_state_id,
               "business_accepted": True, "authenticated_decision_ref": reference,
               "preconditions": {"target_revision": linear_revision, "authenticate_business_decision_before_apply": True,
                                 "authoritative_read_before_apply": True, "atomic_compare_and_swap_required": True}}
    effect = _effect(mapping, "linear.record_business_acceptance", reference, payload, now)
    return _plan("planned", "authenticated_business_acceptance", effects=[effect])


def reconcile_effect(effect: dict, mapping: Correlation, receipt: dict | None, *,
                     active_attempt_id: str | None = None):
    """Only reconcile by exact correlation/intent/operation/hash/native external ID.

    This describes common state graph edges; it does not transition a record or
    retry anything. The trusted runtime must supply the active attempt identity
    from its durable dispatch ledger and bind each receipt to that attempt; it
    must not infer the binding from a provider response that lacks it. This pure
    function does not prove the ledger or the binding trustworthy. Runtime must
    CAS and persist every intermediate state. A failure receipt cannot skip
    authorization/dispatch or reset payload identity.
    """
    try:
        validate_effect_intent(effect)
        payload = effect["payload"]
        if (effect["operation_type"] not in {"paperclip.sync_scope", "linear.propose_review", "linear.record_business_acceptance"}
                or payload.get("entity") not in ("Issue", "Project")
                or (effect["operation_type"].startswith("linear.") and payload["entity"] != "Issue")):
            return {"action": "quarantine", "reason": "operation_not_allowlisted"}
        expected_context = mapping.for_entity(payload["entity"])
        if effect["tenant_id"] != mapping.tenant_id or payload["correlation"] != expected_context:
            return {"action": "quarantine", "reason": "context"}
        operation_id = payload["operation_id"]
        if not _text(operation_id, 256):
            return {"action": "quarantine", "reason": "effect_identity"}
        identity_key = "linear-bridge:" + payload_hash({"context": expected_context,
            "operation": effect["operation_type"], "operation_id": operation_id})
        if (effect["idempotency_key"] != identity_key
                or effect["intent_id"] != str(uuid5(NAMESPACE_URL, identity_key))):
            return {"action": "quarantine", "reason": "effect_identity"}
        if receipt is None:
            return {"action": "hold_reconcile", "reason": "outcome_unknown"}
        if effect["state"] not in {"dispatched", "outcome_unknown", "failed_confirmed", "confirmed", "reconciled"}:
            return {"action": "quarantine", "reason": "not_dispatched"}
        if type(receipt) is not dict:
            return {"action": "quarantine", "reason": "receipt"}
        external_id = (mapping.linear_issue_id if effect["operation_type"].startswith("linear.")
                       else mapping.paperclip_issue_id if payload["entity"] == "Issue" else mapping.paperclip_project_id)
        if (receipt.get("context") != expected_context or receipt.get("operation_id") != payload["operation_id"]
                or receipt.get("intent_id") != effect["intent_id"]
                or receipt.get("operation_type") != effect["operation_type"]
                or receipt.get("procedure_version") != effect["procedure_version"]
                or receipt.get("payload_sha256") != effect["payload_sha256"]
                or receipt.get("external_id") != external_id or not _utf8_text(receipt.get("receipt_id"))):
            return {"action": "quarantine", "reason": "receipt_binding"}
        if not _utf8_text(active_attempt_id):
            return {"action": "hold_reconcile", "reason": "active_attempt_required"}
        if not _utf8_text(receipt.get("attempt_id")) or receipt["attempt_id"] != active_attempt_id:
            return {"action": "hold_reconcile", "reason": "attempt_binding"}
        outcome = receipt.get("outcome")
        if effect["state"] in {"confirmed", "reconciled"}:
            if outcome != "confirmed":
                return {"action": "quarantine", "reason": "terminal_receipt_conflict"}
            return {"action": "already_confirmed", "receipt_id": receipt["receipt_id"]}
        if outcome == "confirmed":
            if effect["state"] == "failed_confirmed":
                return {"action": "quarantine", "reason": "terminal_receipt_conflict"}
            return {"action": "record_confirmed", "receipt_id": receipt["receipt_id"]}
        if outcome == "failed_confirmed":
            # Common graph forbids outcome_unknown -> prepared, so failure must
            # be durably confirmed before a retry is prepared and reauthorized.
            paths = {
                "dispatched": ["dispatched", "outcome_unknown", "failed_confirmed", "prepared"],
                "outcome_unknown": ["outcome_unknown", "failed_confirmed", "prepared"],
                "failed_confirmed": ["failed_confirmed", "prepared"],
            }
            path = paths[effect["state"]]
            edges = [[current, target] for current, target in zip(path, path[1:])]
            if not all(is_transition_allowed(current, target) for current, target in edges):
                return {"action": "hold_reconcile", "reason": "state_graph"}
            return {"action": "record_failure_then_retry", "required_edges": edges}
        return {"action": "hold_reconcile", "reason": "outcome_unknown"}
    except (ContractError, KeyError, TypeError):
        return {"action": "quarantine", "reason": "effect_integrity"}
