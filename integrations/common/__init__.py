"""Pure offline contracts; importing this package performs no external I/O."""
from .protocol import (
    ContractError,
    approval_binding_matches,
    canonical_json,
    is_transition_allowed,
    make_effect_intent,
    parse_json,
    payload_hash,
    validate_effect_intent,
)

__all__ = [
    "ContractError", "approval_binding_matches", "canonical_json",
    "is_transition_allowed", "make_effect_intent", "parse_json",
    "payload_hash", "validate_effect_intent",
]
