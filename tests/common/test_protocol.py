"""Synthetic boundary tests; these do not prove runtime authorization or durability."""
import copy
from datetime import UTC, datetime, timedelta, timezone
from decimal import Decimal
import importlib
import unittest

try:
    p = importlib.import_module("integrations.common.protocol")
except ModuleNotFoundError:
    p = None


class ProtocolAvailable(unittest.TestCase):
    def test_contract_api_is_available(self):
        self.assertIsNotNone(p, "common protocol implementation is absent")


@unittest.skipIf(p is None, "implementation not yet present")
class CanonicalJsonTests(unittest.TestCase):
    def test_unicode_codepoints_and_compact_sorted_bytes(self):
        self.assertEqual(p.canonical_json({"z": "é", "a": ["e\u0301", "😀", True, None]}),
                         '{"a":["é","😀",true,null],"z":"é"}'.encode("utf-8"))

    def test_map_order_does_not_change_hash(self):
        self.assertEqual(p.payload_hash({"b": 2, "a": 1}), p.payload_hash({"a": 1, "b": 2}))
        self.assertEqual(p.payload_hash({"a": 1}),
                         "015abd7f5cc57a2dd94b7590f04ad8084273905ee33ec5cebeae62276a97f862")

    def test_nested_value_change_changes_hash(self):
        self.assertNotEqual(p.payload_hash({"a": {"b": [1]}}), p.payload_hash({"a": {"b": [2]}}))

    def test_every_float_and_non_json_type_rejected(self):
        for bad in [1.0, float("nan"), float("inf"), Decimal("1.23"), (1,), {1}, object()]:
            with self.subTest(value=repr(bad)), self.assertRaises(p.ContractError):
                p.canonical_json({"a": [bad]})

    def test_nonstring_keys_and_surrogates_rejected(self):
        for bad in [{1: "value"}, {True: "value"}, {"a": "\ud800"}, {"\udfff": 1}]:
            with self.subTest(value=repr(bad)), self.assertRaises(p.ContractError):
                p.canonical_json(bad)

    def test_safe_integer_bounds(self):
        for value in [-9007199254740991, 9007199254740991]:
            self.assertEqual(p.parse_json(p.canonical_json(value)), value)
        for value in [-9007199254740992, 9007199254740992]:
            with self.subTest(value=value), self.assertRaises(p.ContractError):
                p.canonical_json(value)
            with self.assertRaises(p.ContractError):
                p.parse_json(str(value))

    def test_container_depth_boundary_and_cycle(self):
        value = 0
        for _ in range(32):
            value = [value]
        self.assertEqual(p.parse_json(p.canonical_json(value)), value)
        with self.assertRaises(p.ContractError):
            p.canonical_json([value])
        with self.assertRaises(p.ContractError):
            p.parse_json("[" * 33 + "0" + "]" * 33)
        cyclic = []
        cyclic.append(cyclic)
        with self.assertRaises(p.ContractError):
            p.canonical_json(cyclic)

    def test_encoded_bytes_boundary_counts_utf8(self):
        accepted = "a" * (1048576 - 2)
        self.assertEqual(len(p.canonical_json(accepted)), 1048576)
        with self.assertRaises(p.ContractError):
            p.canonical_json(accepted + "a")
        with self.assertRaises(p.ContractError):
            p.canonical_json("é" * 524288)
        self.assertEqual(p.parse_json(b" " * 1048575 + b"0"), 0)
        with self.assertRaises(p.ContractError):
            p.parse_json(b" " * 1048576 + b"0")

    def test_parse_duplicate_keys_at_all_depths(self):
        for text in ['{"x":1,"x":2}', '{"outer":[{"x":1,"x":2}]}', '{"x":1,"\\u0078":2}']:
            with self.subTest(text=text), self.assertRaises(p.ContractError):
                p.parse_json(text)

    def test_parse_rejects_floats_constants_bad_unicode_and_syntax(self):
        for text in ['1.0', '1e0', 'NaN', 'Infinity', '-Infinity', '{', '"\\ud800"', b'"\xff"', 1, bytearray(b'{}')]:
            with self.subTest(text=repr(text)), self.assertRaises(p.ContractError):
                p.parse_json(text)

    def test_hash_root_must_be_object(self):
        for value in [[], "x", 1, None]:
            with self.subTest(value=value), self.assertRaises(p.ContractError):
                p.payload_hash(value)


NOW = datetime(2026, 10, 31, 12, 30, tzinfo=UTC)
INTENT_ID = "00000000-0000-4000-8000-000000000001"


def intent_fixture():
    return {
        "schema": "bioplatform.effect-intent.v1", "intent_id": INTENT_ID,
        "tenant_id": "synthetic:tenant", "operation_type": "synthetic.record",
        "idempotency_key": "synthetic-key", "payload": {"a": 1},
        "payload_sha256": "015abd7f5cc57a2dd94b7590f04ad8084273905ee33ec5cebeae62276a97f862",
        "procedure_version": "v1", "created_at": "2026-10-31T12:30:00Z",
        "state": "prepared", "version": 0, "authorization_ref": None,
    }


class EffectIntentTests(unittest.TestCase):
    def test_intent_api_is_available(self):
        self.assertTrue(callable(getattr(p, "make_effect_intent", None)), "intent builder absent")
        self.assertTrue(callable(getattr(p, "validate_effect_intent", None)), "intent validator absent")

    def build(self, payload=None, **changes):
        args = dict(intent_id=INTENT_ID, tenant_id="synthetic:tenant", operation_type="synthetic.record",
                    idempotency_key="synthetic-key", payload={"a": 1} if payload is None else payload,
                    procedure_version="v1", now=NOW)
        args.update(changes)
        return p.make_effect_intent(**args)

    def test_builder_exact_fields_and_utc_instant(self):
        record = self.build()
        expected = intent_fixture()
        self.assertEqual(record, expected)
        self.assertIsNone(p.validate_effect_intent(record))

    def test_input_nested_mutation_cannot_change_snapshot(self):
        payload = {"nested": {"values": ["before"]}}
        record = self.build(payload)
        digest = record["payload_sha256"]
        payload["nested"]["values"].append("after")
        self.assertEqual(record["payload"], {"nested": {"values": ["before"]}})
        self.assertEqual(record["payload_sha256"], digest)
        record["payload"]["nested"]["values"].append("tampered")
        with self.assertRaises(p.ContractError):
            p.validate_effect_intent(record)

    def test_missing_and_extra_fields_rejected(self):
        for key in intent_fixture():
            record = intent_fixture()
            del record[key]
            with self.subTest(missing=key), self.assertRaises(p.ContractError):
                p.validate_effect_intent(record)
        record = intent_fixture()
        record["caller_approval"] = True
        with self.assertRaises(p.ContractError):
            p.validate_effect_intent(record)

    def test_strict_field_types_formats_and_digest(self):
        bad_fields = {
            "schema": [None, "other"], "intent_id": [None, 1, "00000000000040008000000000000001", "no-uuid", "abcdefAB-0000-4000-8000-000000000001"],
            "tenant_id": [None, "", " tenant", "/tenant", "a" * 129],
            "operation_type": [None, "Upper", "1start", "two words", "a" * 129],
            "idempotency_key": [None, "", " key", "key ", "key\nvalue", "key\x85value", "a" * 257],
            "payload": [None, [], {"bad": 1.0}],
            "payload_sha256": [None, "0" * 64, "A" * 64, "a" * 63],
            "procedure_version": [None, "", " v1", "v1 ", "v" * 129],
            "created_at": [None, "2026-10-31T12:30:00", "2026-10-31T12:30:00+01:00", "2026-02-30T12:30:00Z", "2026-10-31 12:30:00Z"],
            "state": [None, "unknown", [], True], "version": [True, False, -1, 1.0, "0"],
            "authorization_ref": [False, "", " ref", "ref ", "a" * 257],
        }
        for field, values in bad_fields.items():
            for bad in values:
                record = intent_fixture()
                record[field] = bad
                with self.subTest(field=field, value=repr(bad)), self.assertRaises(p.ContractError):
                    p.validate_effect_intent(record)
        for root in [None, [], True]:
            with self.assertRaises(p.ContractError):
                p.validate_effect_intent(root)

    def test_valid_boundary_fields_and_utc_offsets(self):
        record = intent_fixture()
        record.update(tenant_id="a" * 128, operation_type="a" * 128,
                      idempotency_key="a" * 256, procedure_version="v" * 128,
                      authorization_ref="r" * 256, version=1,
                      created_at="2026-10-31T12:30:00.123456+00:00")
        self.assertIsNone(p.validate_effect_intent(record))

    def test_effect_states_require_syntactic_reference(self):
        for state in ["authorized", "dispatched", "confirmed", "outcome_unknown", "failed_confirmed", "reconciled"]:
            record = intent_fixture()
            record["state"] = state
            with self.subTest(state=state), self.assertRaises(p.ContractError):
                p.validate_effect_intent(record)
            record["authorization_ref"] = "synthetic-native-decision-ref"
            self.assertIsNone(p.validate_effect_intent(record))

    def test_builder_rejects_invalid_identity_payload_and_clock(self):
        for changes in [dict(intent_id="bad"), dict(tenant_id="bad tenant"), dict(payload=[]),
                        dict(now=NOW.replace(tzinfo=None)),
                        dict(now=NOW.astimezone(timezone(timedelta(hours=1)))), dict(now="2026-10-31T12:30:00Z")]:
            with self.subTest(changes=changes), self.assertRaises(p.ContractError):
                self.build(**changes)


class ApprovalAndTransitionTests(unittest.TestCase):
    def test_integrity_api_available(self):
        self.assertTrue(callable(getattr(p, "approval_binding_matches", None)), "binding integrity check absent")
        self.assertTrue(callable(getattr(p, "is_transition_allowed", None)), "transition predicate absent")

    def approved_fixture(self):
        intent = intent_fixture()
        intent.update(state="authorized", authorization_ref="synthetic-native-decision-ref")
        binding = {key: intent[key] for key in ["intent_id", "tenant_id", "operation_type", "idempotency_key", "payload_sha256", "procedure_version"]}
        binding.update(approval_ref="synthetic-native-decision-ref", expires_at="2026-10-31T12:30:01Z")
        return intent, binding

    def test_exact_binding_matches_without_mutation(self):
        intent, binding = self.approved_fixture()
        before = copy.deepcopy((intent, binding))
        self.assertTrue(p.approval_binding_matches(intent, binding, now=NOW))
        self.assertEqual((intent, binding), before)

    def test_changed_identity_tenant_operation_key_digest_version_or_reference_fails(self):
        changes = {"intent_id": "00000000-0000-4000-8000-000000000002", "tenant_id": "other",
                   "operation_type": "other.operation", "idempotency_key": "other-key", "payload_sha256": "0" * 64,
                   "procedure_version": "v2", "approval_ref": "other-native-ref"}
        for field, value in changes.items():
            intent, binding = self.approved_fixture()
            binding[field] = value
            with self.subTest(field=field):
                self.assertFalse(p.approval_binding_matches(intent, binding, now=NOW))
        intent, binding = self.approved_fixture()
        intent["payload"]["a"] = 2
        self.assertFalse(p.approval_binding_matches(intent, binding, now=NOW))
        intent, binding = self.approved_fixture()
        intent["payload"] = {"a": 2}
        intent["payload_sha256"] = p.payload_hash(intent["payload"])
        self.assertFalse(p.approval_binding_matches(intent, binding, now=NOW))

    def test_missing_invalid_binding_and_intent_fail_closed(self):
        intent, binding = self.approved_fixture()
        for field in binding:
            incomplete = binding.copy()
            del incomplete[field]
            with self.subTest(missing=field):
                self.assertFalse(p.approval_binding_matches(intent, incomplete, now=NOW))
        for field in binding:
            malformed = binding.copy()
            malformed[field] = None
            with self.subTest(invalid=field):
                self.assertFalse(p.approval_binding_matches(intent, malformed, now=NOW))
        for invalid in [None, [], {}, True]:
            self.assertFalse(p.approval_binding_matches(intent, invalid, now=NOW))
            self.assertFalse(p.approval_binding_matches(invalid, binding, now=NOW))
        for approval_ref in ["", " synthetic-native-decision-ref", False]:
            malformed = dict(binding, approval_ref=approval_ref)
            self.assertFalse(p.approval_binding_matches(intent, malformed, now=NOW))
        intent["authorization_ref"] = None
        intent["state"] = "prepared"
        self.assertFalse(p.approval_binding_matches(intent, binding, now=NOW))

    def test_non_json_binding_values_cannot_spoof_equality(self):
        class EqualsAnyString:
            def __eq__(self, other):
                return True

        for key in ["intent_id", "tenant_id", "operation_type", "idempotency_key", "payload_sha256", "procedure_version"]:
            intent, binding = self.approved_fixture()
            binding[key] = EqualsAnyString()
            with self.subTest(key=key):
                self.assertFalse(p.approval_binding_matches(intent, binding, now=NOW))

    def test_expiry_strictly_after_now_and_utc_only(self):
        intent, binding = self.approved_fixture()
        for timestamp in ["2026-10-31T12:29:59Z", "2026-10-31T12:30:00Z", "2026-10-31T13:30:01+01:00",
                          "2026-10-31T12:30:01", "2026-02-30T12:30:01Z", "not-a-time"]:
            with self.subTest(timestamp=timestamp):
                self.assertFalse(p.approval_binding_matches(intent, dict(binding, expires_at=timestamp), now=NOW))
        self.assertTrue(p.approval_binding_matches(intent, dict(binding, expires_at="2026-10-31T12:30:00.000001+00:00"), now=NOW))

    def test_invalid_now_raises_even_when_binding_is_invalid(self):
        for now in [None, "now", NOW.replace(tzinfo=None), NOW.astimezone(timezone(timedelta(hours=-3)))]:
            with self.subTest(now=now), self.assertRaises(p.ContractError):
                p.approval_binding_matches({}, {}, now=now)

    def test_unknown_outcome_never_allows_retry(self):
        for target in ["prepared", "validated", "awaiting_authorization", "authorized", "dispatched", "reconciled", "expired", "rejected", "outcome_unknown"]:
            with self.subTest(target=target):
                self.assertFalse(p.is_transition_allowed("outcome_unknown", target))
        self.assertTrue(p.is_transition_allowed("outcome_unknown", "confirmed"))
        self.assertTrue(p.is_transition_allowed("outcome_unknown", "failed_confirmed"))
        self.assertTrue(p.is_transition_allowed("failed_confirmed", "prepared"))

    def test_normal_progression_and_all_other_edges(self):
        states = ["prepared", "validated", "awaiting_authorization", "authorized", "dispatched", "confirmed",
                  "outcome_unknown", "failed_confirmed", "reconciled", "rejected", "expired"]
        allowed = {("prepared", "validated"), ("validated", "awaiting_authorization"), ("validated", "rejected"),
                   ("awaiting_authorization", "authorized"), ("awaiting_authorization", "expired"),
                   ("authorized", "dispatched"), ("authorized", "expired"), ("dispatched", "confirmed"),
                   ("dispatched", "outcome_unknown"), ("outcome_unknown", "confirmed"),
                   ("outcome_unknown", "failed_confirmed"), ("failed_confirmed", "prepared"), ("confirmed", "reconciled")}
        for current in states:
            for target in states:
                with self.subTest(current=current, target=target):
                    self.assertEqual(p.is_transition_allowed(current, target), (current, target) in allowed)
        for current, target in [("unknown", "prepared"), ("prepared", "unknown"), (None, "prepared"), ([], {})]:
            self.assertFalse(p.is_transition_allowed(current, target))


class NulCompatibilityTests(unittest.TestCase):
    def test_json_string_values_with_nul_are_rejected_without_rewriting(self):
        for value in ["\x00", {"nested": ["before\x00after"]}]:
            before = copy.deepcopy(value)
            with self.subTest(value=repr(value)), self.assertRaises(p.ContractError):
                p.canonical_json(value)
            self.assertEqual(value, before)

    def test_json_keys_with_nul_are_rejected_without_rewriting(self):
        value = {"nested": [{"before\x00after": "source"}]}
        before = copy.deepcopy(value)
        with self.assertRaises(p.ContractError):
            p.canonical_json(value)
        self.assertEqual(value, before)

    def test_parse_escaped_nul_in_values_and_keys_is_rejected(self):
        for source in [r'"\u0000"', r'{"nested":["before\u0000after"]}', r'{"before\u0000after":1}']:
            for text in [source, source.encode("utf-8")]:
                with self.subTest(source=source, kind=type(text).__name__), self.assertRaises(p.ContractError):
                    p.parse_json(text)

    def test_literal_backslash_text_is_preserved(self):
        # A literal six-character backslash-u sequence is not a NUL codepoint.
        self.assertEqual(p.parse_json(r'{"source":"\\u0000"}'), {"source": r"\u0000"})

    def test_payload_nul_is_rejected_before_hash_or_record_creation(self):
        for payload in [{"value": "before\x00after"}, {"before\x00after": 1}]:
            before = copy.deepcopy(payload)
            with self.subTest(payload=repr(payload), operation="hash"), self.assertRaises(p.ContractError):
                p.payload_hash(payload)
            with self.subTest(payload=repr(payload), operation="create"), self.assertRaises(p.ContractError):
                p.make_effect_intent(intent_id=INTENT_ID, tenant_id="synthetic:tenant", operation_type="synthetic.record",
                                     idempotency_key="synthetic-key", payload=payload, procedure_version="v1", now=NOW)
            self.assertEqual(payload, before)

    def test_persisted_effect_metadata_rejects_nul(self):
        textual_fields = ["schema", "intent_id", "tenant_id", "operation_type", "idempotency_key", "payload_sha256",
                          "procedure_version", "created_at", "state", "authorization_ref"]
        for field in textual_fields:
            record = intent_fixture()
            record[field] = (record[field] or "synthetic-ref") + "\x00source"
            before = copy.deepcopy(record)
            with self.subTest(field=field), self.assertRaises(p.ContractError):
                p.validate_effect_intent(record)
            self.assertEqual(record, before)
        with self.assertRaises(p.ContractError):
            p.make_effect_intent(intent_id=INTENT_ID, tenant_id="synthetic:tenant", operation_type="synthetic.record",
                                 idempotency_key="synthetic-key", payload={"a": 1}, procedure_version="v1\x00source", now=NOW)

    def test_matching_nul_references_do_not_pass_binding_integrity(self):
        record = intent_fixture()
        record.update(state="authorized", authorization_ref="native-ref\x00source")
        binding = {key: record[key] for key in ["intent_id", "tenant_id", "operation_type", "idempotency_key", "payload_sha256", "procedure_version"]}
        binding.update(approval_ref=record["authorization_ref"], expires_at="2026-10-31T12:30:01Z")
        self.assertFalse(p.approval_binding_matches(record, binding, now=NOW))


if __name__ == "__main__":
    unittest.main()
