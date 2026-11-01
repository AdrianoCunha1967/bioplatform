"""Pure offline records and integrity checks; no authority, persistence or I/O."""
from datetime import UTC, datetime, timedelta
import hashlib
import json
import re
from uuid import UUID

MAX_BYTES = 1_048_576
MAX_DEPTH = 32
MAX_INTEGER = 9_007_199_254_740_991


class ContractError(ValueError):
    """A record or value does not satisfy the common contract."""


def _check_domain(value, depth=0, active=None):
    if active is None:
        active = set()
    kind = type(value)
    if value is None or kind is bool:
        return
    if kind is int:
        if not -MAX_INTEGER <= value <= MAX_INTEGER:
            raise ContractError("integer is outside the JavaScript-safe range")
        return
    if kind is str:
        if "\x00" in value:
            raise ContractError("U+0000 is forbidden by the PostgreSQL-compatible project JSON domain")
        try:
            value.encode("utf-8", errors="strict")
        except UnicodeEncodeError as exc:
            raise ContractError("invalid Unicode surrogate") from exc
        return
    if kind not in (dict, list):
        raise ContractError("only the integer-only JSON domain is accepted")
    if depth >= MAX_DEPTH:
        raise ContractError("container nesting exceeds 32")
    identity = id(value)
    if identity in active:
        raise ContractError("cyclic JSON container")
    active.add(identity)
    try:
        if kind is dict:
            for key, child in value.items():
                if type(key) is not str:
                    raise ContractError("object keys must be strings")
                _check_domain(key)
                _check_domain(child, depth + 1, active)
        else:
            for child in value:
                _check_domain(child, depth + 1, active)
    finally:
        active.remove(identity)


def canonical_json(value) -> bytes:
    """Encode sorted compact UTF-8 without rewriting Unicode codepoints.

    At most 32 nested containers, counting the root container as one.
    U+0000 is rejected in every string/key for PostgreSQL JSONB/text compatibility.
    This restricted representation is not a general-purpose JSON standard.
    """
    _check_domain(value)
    encoded = json.dumps(value, sort_keys=True, ensure_ascii=False,
                         separators=(",", ":"), allow_nan=False).encode("utf-8")
    if len(encoded) > MAX_BYTES:
        raise ContractError("encoded JSON exceeds 1048576 bytes")
    return encoded


def _reject_number(_token):
    raise ContractError("floats and nonstandard numeric constants are forbidden")


def _unique_object(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ContractError("duplicate object key")
        result[key] = value
    return result


def parse_json(text: str | bytes):
    """Read strict UTF-8 JSON, rejecting duplicates and the same invalid domain."""
    if type(text) not in (str, bytes):
        raise ContractError("JSON input must be str or bytes")
    try:
        encoded = text.encode("utf-8", errors="strict") if type(text) is str else text
        if len(encoded) > MAX_BYTES:
            raise ContractError("JSON input exceeds 1048576 bytes")
        decoded = encoded.decode("utf-8", errors="strict")
        value = json.loads(decoded, object_pairs_hook=_unique_object,
                           parse_float=_reject_number, parse_constant=_reject_number)
        _check_domain(value)
        return value
    except (UnicodeError, ValueError, RecursionError) as exc:
        if isinstance(exc, ContractError):
            raise
        raise ContractError("invalid JSON input") from exc


def payload_hash(payload: dict) -> str:
    """Return a digest of an object payload, independent of insertion order."""
    if type(payload) is not dict:
        raise ContractError("payload root must be an object")
    return hashlib.sha256(canonical_json(payload)).hexdigest()


_EFFECT_FIELDS = frozenset({
    "schema", "intent_id", "tenant_id", "operation_type", "idempotency_key",
    "payload", "payload_sha256", "procedure_version", "created_at", "state",
    "version", "authorization_ref",
})
_TRANSITIONS = {
    "prepared": frozenset({"validated"}),
    "validated": frozenset({"awaiting_authorization", "rejected"}),
    "awaiting_authorization": frozenset({"authorized", "expired"}),
    "authorized": frozenset({"dispatched", "expired"}),
    "dispatched": frozenset({"confirmed", "outcome_unknown"}),
    "outcome_unknown": frozenset({"confirmed", "failed_confirmed"}),
    "failed_confirmed": frozenset({"prepared"}),
    "confirmed": frozenset({"reconciled"}),
    "reconciled": frozenset(), "rejected": frozenset(), "expired": frozenset(),
}
_REFERENCE_STATES = frozenset({
    "authorized", "dispatched", "confirmed", "outcome_unknown",
    "failed_confirmed", "reconciled",
})
_UTC_TIMESTAMP = re.compile(
    r"[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}"
    r"(?:\.[0-9]{1,6})?(?:Z|\+00:00)"
)


def _require_utc_now(now):
    if not isinstance(now, datetime):
        raise ContractError("now must be an aware UTC datetime")
    try:
        if now.tzinfo is None or now.utcoffset() != timedelta(0):
            raise ContractError("now must be an aware UTC datetime")
    except (ValueError, TypeError, OverflowError) as exc:
        raise ContractError("now must be an aware UTC datetime") from exc


def _utc_timestamp(value):
    if type(value) is not str or _UTC_TIMESTAMP.fullmatch(value) is None:
        raise ContractError("timestamp must be a UTC ISO8601 string")
    try:
        return datetime.fromisoformat(value).astimezone(UTC)
    except ValueError as exc:
        raise ContractError("invalid UTC calendar timestamp") from exc


def _trimmed_string(value, maximum, field):
    if type(value) is not str or not value or value != value.strip() or len(value) > maximum:
        raise ContractError(f"invalid {field}")
    _check_domain(value)


def _pattern(value, pattern, field):
    if type(value) is not str or re.fullmatch(pattern, value) is None:
        raise ContractError(f"invalid {field}")


def make_effect_intent(*, intent_id, tenant_id, operation_type, idempotency_key,
                       payload, procedure_version, now: datetime) -> dict:
    """Make a prepared record with a detached deep snapshot of the payload.

    Returned JSON containers remain editable; revalidation detects later digest
    changes. The input payload shares no mutable containers with the snapshot.
    """
    _require_utc_now(now)
    digest = payload_hash(payload)
    snapshot = parse_json(canonical_json(payload))
    record = {"schema": "bioplatform.effect-intent.v1", "intent_id": intent_id,
              "tenant_id": tenant_id, "operation_type": operation_type,
              "idempotency_key": idempotency_key, "payload": snapshot,
              "payload_sha256": digest, "procedure_version": procedure_version,
              "created_at": now.astimezone(UTC).isoformat().replace("+00:00", "Z"),
              "state": "prepared", "version": 0, "authorization_ref": None}
    validate_effect_intent(record)
    return record


def validate_effect_intent(record: dict) -> None:
    """Check record syntax and payload integrity, never native authority."""
    if type(record) is not dict or record.keys() != _EFFECT_FIELDS:
        raise ContractError("effect intent fields must match exactly")
    if type(record["schema"]) is not str or record["schema"] != "bioplatform.effect-intent.v1":
        raise ContractError("unsupported effect intent schema")
    identity = record["intent_id"]
    try:
        if type(identity) is not str or str(UUID(identity)) != identity:
            raise ContractError("intent_id must be a canonical UUID")
    except (ValueError, AttributeError) as exc:
        raise ContractError("intent_id must be a canonical UUID") from exc
    _pattern(record["tenant_id"], r"[A-Za-z0-9][A-Za-z0-9_.:-]{0,127}", "tenant_id")
    _pattern(record["operation_type"], r"[a-z][a-z0-9_.-]{0,127}", "operation_type")
    key = record["idempotency_key"]
    _trimmed_string(key, 256, "idempotency_key")
    if any(ord(char) < 32 or 127 <= ord(char) <= 159 for char in key):
        raise ContractError("idempotency_key must not contain controls")
    _trimmed_string(record["procedure_version"], 128, "procedure_version")
    _utc_timestamp(record["created_at"])
    state = record["state"]
    if type(state) is not str or state not in _TRANSITIONS:
        raise ContractError("unknown effect state")
    if type(record["version"]) is not int or record["version"] < 0:
        raise ContractError("version must be a nonnegative integer, excluding bool")
    reference = record["authorization_ref"]
    if reference is not None:
        _trimmed_string(reference, 256, "authorization_ref")
    if state in _REFERENCE_STATES and reference is None:
        raise ContractError("effect state requires a syntactic authorization reference")
    _pattern(record["payload_sha256"], r"[0-9a-f]{64}", "payload_sha256")
    if record["payload_sha256"] != payload_hash(record["payload"]):
        raise ContractError("payload digest does not match current payload")


def is_transition_allowed(current: str, target: str) -> bool:
    """Describe one permitted edge; do not mutate, store or dispatch anything."""
    if type(current) is not str or type(target) is not str:
        return False
    return target in _TRANSITIONS.get(current, ())


def approval_binding_matches(intent: dict, binding: dict, *, now: datetime) -> bool:
    """Check necessary integrity only, never approval authority.

    A trusted runtime must independently retrieve and authenticate the native
    decision. This helper cannot authorize effects from client-supplied data.
    """
    _require_utc_now(now)
    try:
        validate_effect_intent(intent)
        if type(binding) is not dict:
            return False
        approval_ref = binding.get("approval_ref")
        _trimmed_string(approval_ref, 256, "approval_ref")
        if approval_ref != intent["authorization_ref"]:
            return False
        for key in ("intent_id", "tenant_id", "operation_type", "idempotency_key",
                    "payload_sha256", "procedure_version"):
            if type(binding.get(key)) is not str or binding[key] != intent[key]:
                return False
        return _utc_timestamp(binding.get("expires_at")) > now
    except ContractError:
        return False
