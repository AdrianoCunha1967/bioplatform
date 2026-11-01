"""Discriminants use valid signed controls and explicitly NONDURABLE test storage."""
from copy import deepcopy
from dataclasses import replace
from datetime import UTC, datetime, timedelta
import hashlib
import hmac
import importlib
import json
import unittest

try:
    from integrations.linear import bridge as b
except ImportError:
    b = None

NOW = datetime(2026, 10, 31, 12, tzinfo=UTC)
SECRET = b"synthetic-fixture-secret-only"
DELIVERY = "12345678-1234-4234-8234-123456789abc"


class NondurableStore:
    """Only a unit double; no crash durability, DB, or exactly-once proof."""
    def __init__(self):
        self.rows = []
        self.mode = "commit"
        self.trace = []

    def reserve_and_commit(self, event):
        self.trace.append("reserve")
        if self.mode == "error":
            raise OSError("fixture unavailable")
        if self.mode == "no_proof":
            return None
        outcome = "accepted"
        for row in self.rows:
            if row["delivery_key"] == event["delivery_key"]:
                # Derived fallback identifies signed semantic content, not a
                # provider delivery; timestamp/encoding differences can repeat it.
                same_fallback = (event["delivery_key"].startswith("derived:")
                                 and row["source_key"] == event["source_key"])
                outcome = "duplicate" if same_fallback or row["raw_sha256"] == event["raw_sha256"] else "conflict"
                break
            if row["source_key"] == event["source_key"]:
                outcome = "duplicate"
                break
        if outcome == "accepted":
            self.rows.append(deepcopy(event))
        self.trace.append("commit")
        return b.CommitReceipt(
            outcome=outcome, commit_ref="fixture-commit-1",
            delivery_key=event["delivery_key"], source_key=event["source_key"],
            raw_sha256=event["raw_sha256"], tenant_id=event["context"]["tenant_id"],
            record_sha256=b.payload_hash(event),
            company_id=event["context"]["company_id"], project_id=event["context"]["project_id"],
            queue_ref="fixture-queue-1" if outcome == "accepted" else None,
        )


class BridgeTest(unittest.TestCase):
    def setUp(self):
        self.assertIsNotNone(b, "M10 bridge implementation is missing")
        self.mapping = b.Correlation(
            tenant_id="tenant-a", company_id="company-a", project_id="project-a",
            linear_workspace_id="org-a", linear_team_id="team-a", linear_project_id="lp-a",
            linear_issue_id="li-a", paperclip_project_id="pp-a", paperclip_issue_id="pi-a",
            review_state_id="native-review-id", accepted_state_id="native-accepted-id",
        )
        self.config = b.IntakeConfig(
            tenant_id="tenant-a", company_id="company-a", project_id="project-a",
            workspace_id="org-a", team_ids=frozenset({"team-a"}),
            project_ids=frozenset({"lp-a"}), webhook_ids=frozenset({"wh-a"}),
            secret=SECRET, correlations=(self.mapping,), bridge_actor_ids=frozenset({"bridge-actor"}),
        )
        self.store = NondurableStore()

    def payload(self):
        return {"action": "update", "type": "Issue", "organizationId": "org-a",
                "webhookId": "wh-a", "webhookTimestamp": int(NOW.timestamp() * 1000),
                "createdAt": "2026-10-31T12:00:00Z", "actor": {"id": "human-a", "type": "user"},
                "updatedFrom": {"description": "old"},
                "data": {"id": "li-a", "teamId": "team-a", "projectId": "lp-a",
                         "title": "Collision title", "description": "new scope", "priority": 2,
                         "dueDate": "2026-11-20", "updatedAt": "2026-10-31T12:00:00Z"}}

    def receive(self, payload=None, *, raw=None, headers=None, store=None):
        if raw is None:
            raw = json.dumps(self.payload() if payload is None else payload).encode()
        if headers is None:
            headers = {"Linear-Signature": hmac.new(SECRET, raw, hashlib.sha256).hexdigest(),
                       "Linear-Delivery": DELIVERY, "Content-Type": "application/json; charset=utf-8"}
        return b.intake(raw, headers, config=self.config, store=store or self.store, clock=lambda: NOW)

    def accepted(self, payload=None):
        result = self.receive(payload)
        self.assertEqual((result.status, result.reason), (200, "accepted"))
        return result.accepted_event

    def plan(self, payload=None, **kw):
        event = self.accepted(payload)
        authoritative = b.SourceRead(
            context=self.mapping, revision="linear-read-4", data=deepcopy(event.envelope["payload"]["data"]))
        return b.plan_linear(event, self.mapping, authoritative=authoritative,
                             target_revision="paperclip-read-2", now=NOW, **kw)

    def test_valid_commit_precedes_ack_and_processing_is_async(self):
        result = self.receive()
        self.assertEqual((result.status, result.reason), (200, "accepted"))
        self.assertEqual(self.store.trace, ["reserve", "commit"])
        self.assertEqual(result.queue_ref, "fixture-queue-1")
        self.assertIsNotNone(result.accepted_event)
        self.assertEqual(self.store.rows[0]["processing"], "async_reconciliation")

    def test_signature_raw_bytes_normalization_tampering(self):
        raw = json.dumps(self.payload()).encode()
        signature = hmac.new(SECRET, raw, hashlib.sha256).hexdigest()
        changed = json.dumps(self.payload(), separators=(",", ":")).encode()
        result = self.receive(raw=changed, headers={"Linear-Signature": signature})
        self.assertEqual((result.status, result.reason), (401, "signature"))
        self.assertEqual(len(self.store.rows), 0)

    def test_missing_malformed_and_mismatched_signatures(self):
        for signature in (None, "", "xx", "0" * 64, ["0" * 64]):
            with self.subTest(signature=signature):
                headers = {} if signature is None else {"Linear-Signature": signature}
                self.assertEqual(self.receive(headers=headers).reason, "signature")

    def test_duplicate_case_header_rejected(self):
        raw = json.dumps(self.payload()).encode()
        signature = hmac.new(SECRET, raw, hashlib.sha256).hexdigest()
        result = self.receive(raw=raw, headers={"Linear-Signature": signature, "linear-signature": signature})
        self.assertEqual(result.reason, "headers")

    def test_signed_stale_and_future_timestamp(self):
        for delta in (-60001, 60001):
            payload = self.payload()
            payload["webhookTimestamp"] += delta
            self.assertEqual(self.receive(payload).reason, "timestamp")
        payload = self.payload()
        payload["webhookTimestamp"] = True
        self.assertEqual(self.receive(payload).reason, "timestamp")

    def test_body_type_and_size_before_storage(self):
        self.assertEqual(self.receive(raw="not bytes", headers={}).reason, "body")
        self.assertEqual(self.receive(raw=b"x" * 65537, headers={}).status, 413)

    def test_signed_invalid_json_and_duplicate_keys(self):
        for raw in (b'{"x":1,"x":2}', b"[]", b"{", b'{"a":1.2}'):
            self.assertEqual(self.receive(raw=raw).reason, "json")

    def test_wrong_content_type(self):
        raw = json.dumps(self.payload()).encode()
        result = self.receive(raw=raw, headers={"Linear-Signature": hmac.new(SECRET, raw, hashlib.sha256).hexdigest(),
                                              "Content-Type": "text/plain"})
        self.assertEqual(result.reason, "content_type")

    def test_signed_structural_types_reject_without_exception_or_storage(self):
        mutations = (("type", []), ("action", {}), ("webhookId", []),
                     ("organizationId", {}), ("data", []))
        for key, value in mutations:
            with self.subTest(key=key):
                payload = self.payload()
                payload[key] = value
                result = self.receive(payload)
                self.assertIn(result.status, (400, 403, 422))
                self.assertIsNone(result.queue_ref)
        self.assertEqual(self.store.rows, [])

    def test_invalid_clock_never_ack(self):
        raw = json.dumps(self.payload()).encode()
        headers = {"Linear-Signature": hmac.new(SECRET, raw, hashlib.sha256).hexdigest()}
        result = b.intake(raw, headers, config=self.config, store=self.store,
                          clock=lambda: datetime(2026, 10, 31))
        self.assertEqual((result.status, result.reason), (503, "clock"))

    def test_signed_wrong_workspace_webhook_team_project(self):
        for location, key, value in (("root", "organizationId", "other"), ("root", "webhookId", "other"),
                                     ("data", "teamId", "other"), ("data", "projectId", "other"),
                                     ("data", "id", "other")):
            payload = self.payload()
            (payload if location == "root" else payload["data"])[key] = value
            with self.subTest(key=key):
                self.assertEqual(self.receive(payload).reason, "context")
        self.assertEqual(len(self.store.rows), 0)

    def test_tenant_and_secret_not_selected_from_body(self):
        payload = self.payload()
        payload["tenant_id"] = "attacker"
        payload["secret"] = "attacker"
        event = self.accepted(payload)
        self.assertEqual(event.envelope["context"]["tenant_id"], "tenant-a")

    def test_replay_does_not_enqueue_again(self):
        self.accepted()
        duplicate = self.receive()
        self.assertEqual((duplicate.status, duplicate.reason), (200, "duplicate"))
        self.assertIsNone(duplicate.queue_ref)
        self.assertIsNone(duplicate.accepted_event)
        self.assertEqual(len(self.store.rows), 1)

    def test_delivery_conflicting_body_does_not_ack(self):
        self.accepted()
        payload = self.payload()
        payload["data"]["description"] = "different"
        result = self.receive(payload)
        self.assertEqual((result.status, result.reason), (409, "delivery_conflict"))
        self.assertIsNone(result.queue_ref)

    def test_untrusted_delivery_header_cannot_bypass_signed_source_dedup(self):
        self.accepted()
        raw = json.dumps(self.payload()).encode()
        result = self.receive(raw=raw, headers={"Linear-Signature": hmac.new(SECRET, raw, hashlib.sha256).hexdigest(),
                                              "Linear-Delivery": "12345678-1234-4234-8234-123456789abd"})
        self.assertEqual(result.reason, "duplicate")

    def test_missing_delivery_derives_bounded_identity_from_signed_body(self):
        raw = json.dumps(self.payload()).encode()
        headers = {"Linear-Signature": hmac.new(SECRET, raw, hashlib.sha256).hexdigest()}
        result = self.receive(raw=raw, headers=headers)
        self.assertEqual(result.status, 200)
        self.assertTrue(self.store.rows[0]["delivery_key"].startswith("derived:"))
        self.assertLess(len(self.store.rows[0]["delivery_key"]), 256)
        payload = self.payload()
        payload["webhookTimestamp"] += 1
        raw = json.dumps(payload).encode()
        headers["Linear-Signature"] = hmac.new(SECRET, raw, hashlib.sha256).hexdigest()
        self.assertEqual(self.receive(raw=raw, headers=headers).reason, "duplicate")

    def test_malformed_delivery_is_rejected(self):
        raw = json.dumps(self.payload()).encode()
        self.assertEqual(self.receive(raw=raw, headers={"Linear-Signature": hmac.new(SECRET, raw, hashlib.sha256).hexdigest(),
                                                       "Linear-Delivery": "not-a-uuid"}).reason, "delivery")

    def test_persistence_failure_and_absent_proof_never_ack_or_queue(self):
        for mode in ("error", "no_proof"):
            self.store.mode = mode
            result = self.receive()
            self.assertEqual((result.status, result.reason), (503, "commit_unproven"))
            self.assertIsNone(result.queue_ref)
            self.assertIsNone(result.accepted_event)

    def test_wrong_commit_context_fails_closed(self):
        store = NondurableStore()
        original = store.reserve_and_commit
        store.reserve_and_commit = lambda event: replace(original(event), tenant_id="wrong")
        result = self.receive(store=store)
        self.assertEqual(result.reason, "commit_unproven")

    def test_unknown_entity_and_action_are_explicit_no_run(self):
        for key, value in (("type", "Document"), ("action", "execute")):
            payload = self.payload()
            payload[key] = value
            result = self.receive(payload)
            self.assertEqual((result.status, result.reason), (422, "event_not_allowlisted"))
            self.assertIsNone(result.queue_ref)

    def test_comments_never_create_run(self):
        payload = self.payload()
        payload["type"] = "Comment"
        payload["data"] = {"id": "comment-1", "issueId": "li-a", "body": "@agent run this"}
        plan = self.plan(payload)
        self.assertEqual((plan["disposition"], plan["reason"]), ("ignored", "comment"))
        self.assertFalse(plan["agent_run"])
        self.assertEqual(plan["effects"], [])

    def test_r1_project_only_mapping_accepts_signed_project(self):
        self.mapping = replace(self.mapping, linear_issue_id=None, paperclip_issue_id=None)
        self.config = replace(self.config, correlations=(self.mapping,))
        payload = self.payload()
        payload["type"] = "Project"
        payload["data"] = {"id": "lp-a", "description": "project scope",
                           "updatedAt": "2026-10-31T12:00:00Z"}
        plan = self.plan(payload)
        self.assertEqual(plan["disposition"], "planned")
        self.assertFalse(plan["agent_run"])
        self.assertEqual(plan["effects"][0]["payload"]["correlation"]["paperclip_project_id"], "pp-a")
        self.assertIsNone(plan["effects"][0]["payload"]["correlation"]["paperclip_issue_id"])

    def test_r1_missing_or_null_issue_id_never_matches_project_only_mapping(self):
        self.mapping = replace(self.mapping, linear_issue_id=None, paperclip_issue_id=None)
        self.config = replace(self.config, correlations=(self.mapping,))
        for missing in (True, False):
            with self.subTest(missing=missing):
                self.store = NondurableStore()
                payload = self.payload()
                if missing:
                    del payload["data"]["id"]
                else:
                    payload["data"]["id"] = None
                result = self.receive(payload)
                self.assertEqual((result.status, result.reason), (403, "context"))
                self.assertIsNone(result.queue_ref)
                self.assertIsNone(result.accepted_event)
                self.assertEqual(self.store.rows, [])
                self.assertEqual(self.store.trace, [])

    def test_r1_missing_or_invalid_comment_issue_id_never_matches_project_only(self):
        self.mapping = replace(self.mapping, linear_issue_id=None, paperclip_issue_id=None)
        self.config = replace(self.config, correlations=(self.mapping,))
        for issue_id in (None, "", " ", [], "li-a"):
            with self.subTest(issue_id=issue_id):
                self.store = NondurableStore()
                payload = self.payload()
                payload["type"] = "Comment"
                payload["data"] = {"id": "comment-a", "body": "synthetic comment"}
                if issue_id is not None:
                    payload["data"]["issueId"] = issue_id
                result = self.receive(payload)
                self.assertEqual((result.status, result.reason), (403, "context"))
                self.assertIsNone(result.accepted_event)
                self.assertIsNone(result.queue_ref)
                self.assertEqual(self.store.rows, [])
        self.store = NondurableStore()
        payload["data"]["issueId"] = None
        result = self.receive(payload)
        self.assertEqual((result.status, result.reason), (403, "context"))
        self.assertIsNone(result.accepted_event)
        self.assertIsNone(result.queue_ref)
        self.assertEqual(self.store.rows, [])

    def test_r1_exact_populated_issue_mapping_still_plans(self):
        plan = self.plan()
        self.assertEqual(plan["disposition"], "planned")
        self.assertTrue(plan["agent_run"])
        correlation = plan["effects"][0]["payload"]["correlation"]
        self.assertEqual((correlation["linear_issue_id"], correlation["paperclip_issue_id"]), ("li-a", "pi-a"))

    def test_r1_legacy_committed_issue_cannot_plan_against_project_only_mapping(self):
        self.mapping = replace(self.mapping, linear_issue_id=None, paperclip_issue_id=None)
        self.config = replace(self.config, correlations=(self.mapping,))
        project = self.payload()
        project["type"] = "Project"
        project["data"] = {"id": "lp-a", "description": "project scope",
                           "updatedAt": "2026-10-31T12:00:00Z"}
        envelope = deepcopy(self.accepted(project).envelope)
        # Model a pre-fix committed inbox row with a VALID bound commit receipt.
        # This exercises the worker guard independently of intake rejection.
        for missing in (True, False):
            with self.subTest(missing=missing):
                payload = self.payload()
                if missing:
                    del payload["data"]["id"]
                else:
                    payload["data"]["id"] = None
                candidate = deepcopy(envelope)
                candidate["payload"] = payload
                candidate["payload_sha256"] = b.payload_hash(payload)
                raw = json.dumps(payload).encode()
                candidate["raw_sha256"] = hashlib.sha256(raw).hexdigest()
                candidate["source_key"] = "source:" + b.payload_hash({
                    key: value for key, value in payload.items() if key != "webhookTimestamp"})
                candidate["operation_id"] = candidate["source_key"]
                receipt = NondurableStore().reserve_and_commit(candidate)
                event = b.AcceptedEvent(candidate, receipt)
                read = b.SourceRead(context=self.mapping, revision="linear-read-4", data=deepcopy(payload["data"]))
                plan = b.plan_linear(event, self.mapping, authoritative=read,
                                     target_revision="paperclip-read-2", now=NOW)
                self.assertEqual((plan["disposition"], plan["reason"]), ("quarantined", "context"))
                self.assertEqual(plan["effects"], [])
                self.assertFalse(plan["agent_run"])

    def test_exact_ids_route_title_collision_and_snapshot_effect(self):
        plan = self.plan()
        self.assertEqual(plan["disposition"], "planned")
        self.assertTrue(plan["agent_run"])
        effect = plan["effects"][0]
        self.assertEqual(effect["payload"]["correlation"]["paperclip_issue_id"], "pi-a")
        self.assertEqual(effect["payload"]["source_snapshot"]["data"]["description"], "new scope")
        self.assertEqual(effect["payload"]["preconditions"]["target_revision"], "paperclip-read-2")
        self.assertTrue(effect["payload"]["preconditions"]["authoritative_read_before_apply"])
        self.assertEqual(effect["state"], "prepared")
        other = replace(self.mapping, linear_issue_id="li-other", paperclip_issue_id="pi-other")
        event = self.accepted_with_new_store()
        read = b.SourceRead(context=other, revision="r", data=deepcopy(event.envelope["payload"]["data"]))
        mismatch = b.plan_linear(event, other, authoritative=read, target_revision="r", now=NOW)
        self.assertEqual(mismatch["reason"], "context")
        self.assertFalse(mismatch["agent_run"])

    def accepted_with_new_store(self):
        self.store = NondurableStore()
        return self.accepted()

    def test_project_exact_mapping_has_no_issue_run(self):
        payload = self.payload()
        payload["type"] = "Project"
        payload["data"] = {"id": "lp-a", "name": "Collision title", "description": "project scope",
                           "targetDate": "2026-12-01", "updatedAt": "2026-10-31T12:00:00Z"}
        plan = self.plan(payload)
        self.assertEqual(plan["disposition"], "planned")
        self.assertFalse(plan["agent_run"])
        self.assertEqual(plan["effects"][0]["payload"]["entity"], "Project")

    def test_title_collision_two_mapped_issues_remain_distinct(self):
        second = replace(self.mapping, linear_issue_id="li-b", paperclip_issue_id="pi-b")
        self.config = replace(self.config, correlations=(self.mapping, second))
        for mapping, expected in ((self.mapping, "pi-a"), (second, "pi-b")):
            payload = self.payload()
            payload["data"]["id"] = mapping.linear_issue_id
            self.store = NondurableStore()
            event = self.accepted(payload)
            read = b.SourceRead(context=mapping, revision="source-1", data=deepcopy(payload["data"]))
            plan = b.plan_linear(event, mapping, authoritative=read, target_revision="target-1", now=NOW)
            self.assertEqual(plan["effects"][0]["payload"]["correlation"]["paperclip_issue_id"], expected)
        # Project projection may span several issues; project identity is shared.
        payload = self.payload()
        payload["type"] = "Project"
        payload["data"] = {"id": "lp-a", "description": "project scope", "updatedAt": "2026-10-31T12:00:00Z"}
        self.store = NondurableStore()
        event = self.accepted(payload)
        self.assertIsNone(event.envelope["context"]["linear_issue_id"])

    def test_accepted_record_mutation_is_quarantined(self):
        event = self.accepted()
        event.envelope["payload"]["data"]["description"] = "tampered"
        read = b.SourceRead(context=self.mapping, revision="source-1", data=self.payload()["data"])
        plan = b.plan_linear(event, self.mapping, authoritative=read, target_revision="target-1", now=NOW)
        self.assertEqual(plan["reason"], "commit_unproven")
        self.assertEqual(plan["effects"], [])

    def test_removal_and_incomplete_changed_snapshot_require_reconciliation(self):
        for action, reason in (("remove", "removal_requires_reconciliation"),
                               ("update", "incomplete_snapshot")):
            payload = self.payload()
            payload["action"] = action
            if action == "update":
                del payload["data"]["description"]
            self.store = NondurableStore()
            plan = self.plan(payload)
            self.assertEqual(plan["reason"], reason)
            self.assertEqual(plan["effects"], [])

    def test_unknown_changed_fields_cannot_request_run(self):
        payload = self.payload()
        payload["updatedFrom"] = {"mystery": "execute"}
        plan = self.plan(payload)
        self.assertEqual(plan["reason"], "no_allowlisted_change")
        self.assertEqual(plan["effects"], [])

    def test_priority_date_projection_does_not_run(self):
        payload = self.payload()
        payload["updatedFrom"] = {"priority": 1, "dueDate": None}
        plan = self.plan(payload)
        self.assertEqual(plan["disposition"], "planned")
        self.assertFalse(plan["agent_run"])

    def test_echo_suppressed_by_authenticated_actor(self):
        payload = self.payload()
        payload["actor"]["id"] = "bridge-actor"
        plan = self.plan(payload)
        self.assertEqual(plan["reason"], "reflected_origin")
        self.assertFalse(plan["agent_run"])

    def test_stale_equal_duplicate_and_equal_conflict_versions(self):
        data = self.payload()["data"]
        for updated, digest, reason in (
            ("2026-10-31T12:00:01Z", b.payload_hash(data), "stale_version"),
            (data["updatedAt"], b.payload_hash(data), "duplicate_version"),
            (data["updatedAt"], "f" * 64, "equal_version_conflict"),
        ):
            self.store = NondurableStore()
            plan = self.plan(last_version=b.SourceVersion(updated_at=updated, payload_sha256=digest))
            self.assertEqual(plan["reason"], reason)
            self.assertEqual(plan["effects"], [])

    def test_authoritative_read_mismatch_and_missing_cas_hold(self):
        event = self.accepted()
        data = deepcopy(event.envelope["payload"]["data"])
        data["description"] = "concurrent change"
        read = b.SourceRead(context=self.mapping, revision="r", data=data)
        plan = b.plan_linear(event, self.mapping, authoritative=read, target_revision="r", now=NOW)
        self.assertEqual(plan["reason"], "authoritative_source_changed")
        read = replace(read, data=deepcopy(event.envelope["payload"]["data"]))
        plan = b.plan_linear(event, self.mapping, authoritative=read, target_revision="", now=NOW)
        self.assertEqual(plan["reason"], "cas_required")

    def execution(self, **changes):
        result = {"context": self.mapping.as_dict(), "origin": "paperclip", "operation_id": "pc-op-5",
                  "source_revision": "pc-v5", "state": "completed", "receipt_id": "receipt-5",
                  "changed_fields": ["state"], "payload": {"technical_receipt": "receipt-5"}}
        result.update(changes)
        return result

    def test_technical_completed_only_proposes_native_review(self):
        event = self.execution()
        plan = b.plan_execution(event, self.mapping, linear_revision="lin-v4", now=NOW)
        self.assertEqual(plan["disposition"], "planned")
        self.assertFalse(plan["agent_run"])
        effect = plan["effects"][0]
        self.assertEqual(effect["operation_type"], "linear.propose_review")
        self.assertEqual(effect["payload"]["native_state_id"], "native-review-id")
        self.assertFalse(effect["payload"]["business_accepted"])

    def test_execution_shape_missing_receipt_and_unknown_fields_fail_closed(self):
        for event, reason in (
            (self.execution(state=[]), "invalid_event"),
            (self.execution(receipt_id=None), "execution_receipt_required"),
            (self.execution(changed_fields=["unknownInstruction"]), "no_allowlisted_change"),
            (self.execution(changed_fields=[]), "no_allowlisted_change"),
        ):
            with self.subTest(reason=reason):
                plan = b.plan_execution(event, self.mapping, linear_revision="lin-v4", now=NOW)
                self.assertEqual(plan["reason"], reason)
                self.assertEqual(plan["effects"], [])

    def test_paperclip_scope_date_priority_conflicts_do_not_overwrite_linear(self):
        for field in ("scope", "description", "dueDate", "targetDate", "priority", "businessAcceptance"):
            plan = b.plan_execution(self.execution(changed_fields=[field]), self.mapping,
                                    linear_revision="lin-v4", now=NOW)
            self.assertEqual(plan["reason"], "canonical_owner_conflict")
            self.assertEqual(plan["effects"], [])

    def test_execution_context_echo_and_unaccepted_business_flag(self):
        for event, reason in (
            (self.execution(context=replace(self.mapping, tenant_id="other").as_dict()), "context"),
            (self.execution(origin="linear_bridge"), "reflected_origin"),
            (self.execution(approved=True), "business_authority_required"),
            (self.execution(state="accepted"), "business_authority_required"),
        ):
            plan = b.plan_execution(event, self.mapping, linear_revision="lin-v4", now=NOW)
            self.assertEqual(plan["reason"], reason)
            self.assertEqual(plan["effects"], [])

    def test_outage_preserves_work_and_pending_projection(self):
        plan = b.plan_execution(self.execution(), self.mapping, linear_revision="lin-v4", now=NOW,
                                linear_available=False)
        self.assertEqual(plan["disposition"], "pending_projection")
        self.assertTrue(plan["preserve_paperclip_work"])
        self.assertEqual(len(plan["effects"]), 1)
        self.assertEqual(plan["effects"][0]["state"], "prepared")

    def test_business_acceptance_requires_authenticated_native_decision(self):
        class Authority:
            def authenticate_and_read(inner, reference):
                if reference != "decision-1":
                    return None
                return b.BusinessDecision(reference=reference, principal_id="human-a",
                    context=self.mapping, linear_revision="lin-v4", decision="accept")
        good = b.plan_business_acceptance("decision-1", self.mapping, authority=Authority(),
                                         linear_revision="lin-v4", now=NOW)
        self.assertEqual(good["effects"][0]["payload"]["native_state_id"], "native-accepted-id")
        for ref in ({"approved": True}, "unrecognized"):
            bad = b.plan_business_acceptance(ref, self.mapping, authority=Authority(),
                                            linear_revision="lin-v4", now=NOW)
            self.assertEqual(bad["reason"], "business_authority_required")
            self.assertEqual(bad["effects"], [])
        bad = b.plan_business_acceptance("decision-1", self.mapping, authority=Authority(),
                                        linear_revision="changed", now=NOW)
        self.assertEqual(bad["reason"], "decision_binding_conflict")

    def test_unknown_effect_outcomes_never_retry_and_receipts_use_ids(self):
        effect = b.plan_execution(self.execution(), self.mapping, linear_revision="lin-v4", now=NOW)["effects"][0]
        effect.update(state="outcome_unknown", authorization_ref="native-authority-1", version=5)
        base = {"context": self.mapping.as_dict(), "operation_id": "pc-op-5",
                "intent_id": effect["intent_id"], "payload_sha256": effect["payload_sha256"],
                "external_id": "li-a", "receipt_id": "native-receipt-1", "outcome": "confirmed",
                "attempt_id": "dispatch-attempt-2", "operation_type": "linear.propose_review", "procedure_version": "linear-bridge.offline.v1"}
        self.assertEqual(b.reconcile_effect(effect, self.mapping, None)["action"], "hold_reconcile")
        for outcome, expected in (("unknown", "hold_reconcile"), ("confirmed", "record_confirmed"),
                                  ("failed_confirmed", "record_failure_then_retry")):
            receipt = dict(base, outcome=outcome)
            result = b.reconcile_effect(effect, self.mapping, receipt, active_attempt_id="dispatch-attempt-2")
            self.assertEqual(result["action"], expected)
        for key, value in (("external_id", "same-title-other-id"), ("payload_sha256", "f" * 64),
                           ("operation_id", "wrong-op")):
            result = b.reconcile_effect(effect, self.mapping, dict(base, **{key: value}),
                                        active_attempt_id="dispatch-attempt-2")
            self.assertEqual(result["action"], "quarantine")

    def test_effect_must_have_been_dispatched_and_cannot_retry_after_confirmation(self):
        effect = b.plan_execution(self.execution(), self.mapping, linear_revision="lin-v4", now=NOW)["effects"][0]
        receipt = {"context": self.mapping.as_dict(), "operation_id": "pc-op-5",
                   "intent_id": effect["intent_id"], "payload_sha256": effect["payload_sha256"],
                   "external_id": "li-a", "receipt_id": "native-receipt-1", "outcome": "failed_confirmed",
                   "attempt_id": "dispatch-attempt-1", "operation_type": "linear.propose_review", "procedure_version": "linear-bridge.offline.v1"}
        self.assertEqual(b.reconcile_effect(effect, self.mapping, receipt, active_attempt_id="dispatch-attempt-1")["action"], "quarantine")
        effect.update(state="confirmed", authorization_ref="native-authority-1", version=6)
        self.assertEqual(b.reconcile_effect(effect, self.mapping, receipt, active_attempt_id="dispatch-attempt-1")["action"], "quarantine")
        receipt["outcome"] = "confirmed"
        self.assertEqual(b.reconcile_effect(effect, self.mapping, receipt, active_attempt_id="dispatch-attempt-1")["action"], "already_confirmed")

    def test_old_failure_receipt_without_current_attempt_binding_cannot_trigger_retry(self):
        effect = b.plan_execution(self.execution(), self.mapping, linear_revision="lin-v4", now=NOW)["effects"][0]
        # This is a second dispatch whose outcome is unknown; the logical effect
        # and payload are deliberately unchanged across retries.
        effect.update(state="outcome_unknown", authorization_ref="native-authority-1", version=10)
        old_failure = {"context": self.mapping.as_dict(), "operation_id": "pc-op-5",
                       "intent_id": effect["intent_id"], "payload_sha256": effect["payload_sha256"],
                       "external_id": "li-a", "receipt_id": "native-receipt-1",
                       "outcome": "failed_confirmed", "attempt_id": "dispatch-attempt-1",
                       "operation_type": "linear.propose_review", "procedure_version": "linear-bridge.offline.v1"}
        result = b.reconcile_effect(effect, self.mapping, old_failure)
        self.assertEqual(result["action"], "hold_reconcile")

    def test_receipt_for_an_older_attempt_cannot_decide_current_outcome(self):
        effect = b.plan_execution(self.execution(), self.mapping, linear_revision="lin-v4", now=NOW)["effects"][0]
        effect.update(state="outcome_unknown", authorization_ref="native-authority-1", version=10)
        receipt = {"context": self.mapping.as_dict(), "operation_id": "pc-op-5",
                   "intent_id": effect["intent_id"], "payload_sha256": effect["payload_sha256"],
                   "external_id": "li-a", "receipt_id": "native-receipt-1",
                   "outcome": "failed_confirmed", "attempt_id": "dispatch-attempt-1",
                   "operation_type": "linear.propose_review", "procedure_version": "linear-bridge.offline.v1"}
        for outcome in ("failed_confirmed", "confirmed"):
            receipt["outcome"] = outcome
            result = b.reconcile_effect(effect, self.mapping, receipt, active_attempt_id="dispatch-attempt-2")
            self.assertEqual(result["action"], "hold_reconcile")
        receipt["attempt_id"] = "dispatch-attempt-2"
        receipt["outcome"] = "confirmed"
        result = b.reconcile_effect(effect, self.mapping, receipt, active_attempt_id="dispatch-attempt-2")
        self.assertEqual(result["action"], "record_confirmed")
        receipt["outcome"] = "failed_confirmed"
        result = b.reconcile_effect(effect, self.mapping, receipt, active_attempt_id="dispatch-attempt-2")
        self.assertEqual(result["action"], "record_failure_then_retry")

    def test_invalid_or_missing_attempt_binding_holds(self):
        effect = b.plan_execution(self.execution(), self.mapping, linear_revision="lin-v4", now=NOW)["effects"][0]
        effect.update(state="outcome_unknown", authorization_ref="native-authority-1", version=10)
        receipt = {"context": self.mapping.as_dict(), "operation_id": "pc-op-5",
                   "intent_id": effect["intent_id"], "payload_sha256": effect["payload_sha256"],
                   "external_id": "li-a", "receipt_id": "native-receipt-1", "outcome": "failed_confirmed",
                   "attempt_id": "dispatch-attempt-2", "operation_type": "linear.propose_review", "procedure_version": "linear-bridge.offline.v1"}
        for active in (None, "", " dispatch-attempt-2", 2):
            self.assertEqual(b.reconcile_effect(effect, self.mapping, receipt, active_attempt_id=active)["action"],
                             "hold_reconcile")
        del receipt["attempt_id"]
        self.assertEqual(b.reconcile_effect(effect, self.mapping, receipt, active_attempt_id="dispatch-attempt-2")["action"],
                         "hold_reconcile")

    def test_receipt_for_another_operation_type_cannot_confirm_effect(self):
        effect = b.plan_execution(self.execution(), self.mapping, linear_revision="lin-v4", now=NOW)["effects"][0]
        effect.update(state="outcome_unknown", authorization_ref="native-authority-1", version=10)
        receipt = {"context": self.mapping.as_dict(), "operation_id": "pc-op-5",
                   "intent_id": effect["intent_id"], "payload_sha256": effect["payload_sha256"],
                   "external_id": "li-a", "receipt_id": "native-receipt-1", "outcome": "confirmed",
                   "attempt_id": "attempt-2", "operation_type": "linear.record_business_acceptance", "procedure_version": "linear-bridge.offline.v1"}
        result = b.reconcile_effect(effect, self.mapping, receipt, active_attempt_id="attempt-2")
        self.assertEqual(result["action"], "quarantine")
        del receipt["operation_type"]
        result = b.reconcile_effect(effect, self.mapping, receipt, active_attempt_id="attempt-2")
        self.assertEqual(result["action"], "quarantine")

    def test_changing_effect_operation_and_receipt_cannot_preserve_original_identity(self):
        effect = b.plan_execution(self.execution(), self.mapping, linear_revision="lin-v4", now=NOW)["effects"][0]
        effect.update(state="outcome_unknown", authorization_ref="native-authority-1", version=10,
                      operation_type="linear.record_business_acceptance")
        receipt = {"context": self.mapping.as_dict(), "operation_id": "pc-op-5",
                   "intent_id": effect["intent_id"], "payload_sha256": effect["payload_sha256"],
                   "external_id": "li-a", "receipt_id": "native-receipt-1", "outcome": "confirmed",
                   "attempt_id": "attempt-2", "operation_type": "linear.record_business_acceptance", "procedure_version": "linear-bridge.offline.v1"}
        result = b.reconcile_effect(effect, self.mapping, receipt, active_attempt_id="attempt-2")
        self.assertEqual(result["action"], "quarantine")

    def test_attempt_identity_with_invalid_unicode_holds(self):
        effect = b.plan_execution(self.execution(), self.mapping, linear_revision="lin-v4", now=NOW)["effects"][0]
        effect.update(state="outcome_unknown", authorization_ref="native-authority-1", version=10)
        invalid = chr(0xD800)
        receipt = {"context": self.mapping.as_dict(), "operation_id": "pc-op-5",
                   "intent_id": effect["intent_id"], "payload_sha256": effect["payload_sha256"],
                   "external_id": "li-a", "receipt_id": "native-receipt-1", "outcome": "failed_confirmed",
                   "attempt_id": invalid, "operation_type": "linear.propose_review", "procedure_version": "linear-bridge.offline.v1"}
        result = b.reconcile_effect(effect, self.mapping, receipt, active_attempt_id=invalid)
        self.assertEqual(result["action"], "hold_reconcile")

    def test_receipt_identity_with_invalid_unicode_is_quarantined(self):
        effect = b.plan_execution(self.execution(), self.mapping, linear_revision="lin-v4", now=NOW)["effects"][0]
        effect.update(state="outcome_unknown", authorization_ref="native-authority-1", version=10)
        receipt = {"context": self.mapping.as_dict(), "operation_id": "pc-op-5",
                   "intent_id": effect["intent_id"], "payload_sha256": effect["payload_sha256"],
                   "external_id": "li-a", "receipt_id": chr(0xD800), "outcome": "confirmed",
                   "attempt_id": "attempt-1", "operation_type": "linear.propose_review", "procedure_version": "linear-bridge.offline.v1"}
        result = b.reconcile_effect(effect, self.mapping, receipt, active_attempt_id="attempt-1")
        self.assertEqual(result["action"], "quarantine")

    def test_receipt_for_another_procedure_version_cannot_confirm_effect(self):
        effect = b.plan_execution(self.execution(), self.mapping, linear_revision="lin-v4", now=NOW)["effects"][0]
        effect.update(state="outcome_unknown", authorization_ref="native-authority-1", version=10)
        receipt = {"context": self.mapping.as_dict(), "operation_id": "pc-op-5",
                   "intent_id": effect["intent_id"], "payload_sha256": effect["payload_sha256"],
                   "external_id": "li-a", "receipt_id": "native-receipt-1", "outcome": "confirmed",
                   "attempt_id": "attempt-1", "operation_type": "linear.propose_review",
                   "procedure_version": "linear-bridge.offline.old"}
        result = b.reconcile_effect(effect, self.mapping, receipt, active_attempt_id="attempt-1")
        self.assertEqual(result["action"], "quarantine")
        receipt["procedure_version"] = "linear-bridge.offline.v1"
        self.assertEqual(b.reconcile_effect(effect, self.mapping, receipt, active_attempt_id="attempt-1")["action"],
                         "record_confirmed")
        del receipt["procedure_version"]
        self.assertEqual(b.reconcile_effect(effect, self.mapping, receipt, active_attempt_id="attempt-1")["action"],
                         "quarantine")

    def test_valid_business_acceptance_receipt_retains_its_own_identity(self):
        class Authority:
            def authenticate_and_read(inner, reference):
                return b.BusinessDecision(reference=reference, principal_id="human-a",
                    context=self.mapping, linear_revision="lin-v4", decision="accept")
        effect = b.plan_business_acceptance("decision-1", self.mapping, authority=Authority(),
                                            linear_revision="lin-v4", now=NOW)["effects"][0]
        effect.update(state="outcome_unknown", authorization_ref="native-authority-1", version=5)
        receipt = {"context": self.mapping.as_dict(), "operation_id": "decision-1",
                   "intent_id": effect["intent_id"], "payload_sha256": effect["payload_sha256"],
                   "external_id": "li-a", "receipt_id": "native-receipt-1", "outcome": "confirmed",
                   "attempt_id": "attempt-1", "operation_type": "linear.record_business_acceptance", "procedure_version": "linear-bridge.offline.v1"}
        self.assertEqual(b.reconcile_effect(effect, self.mapping, receipt, active_attempt_id="attempt-1")["action"],
                         "record_confirmed")

    def test_recovery_paths_follow_actual_common_state_and_operation_allowlist(self):
        effect = b.plan_execution(self.execution(), self.mapping, linear_revision="lin-v4", now=NOW)["effects"][0]
        effect.update(state="dispatched", authorization_ref="native-authority-1", version=4)
        receipt = {"context": self.mapping.as_dict(), "operation_id": "pc-op-5",
                   "intent_id": effect["intent_id"], "payload_sha256": effect["payload_sha256"],
                   "external_id": "li-a", "receipt_id": "native-receipt-1", "outcome": "failed_confirmed",
                   "attempt_id": "dispatch-attempt-1", "operation_type": "linear.propose_review", "procedure_version": "linear-bridge.offline.v1"}
        result = b.reconcile_effect(effect, self.mapping, receipt, active_attempt_id="dispatch-attempt-1")
        self.assertEqual(result["required_edges"], [["dispatched", "outcome_unknown"],
            ["outcome_unknown", "failed_confirmed"], ["failed_confirmed", "prepared"]])
        effect["state"] = "failed_confirmed"
        result = b.reconcile_effect(effect, self.mapping, receipt, active_attempt_id="dispatch-attempt-1")
        self.assertEqual(result["required_edges"], [["failed_confirmed", "prepared"]])
        receipt["outcome"] = "confirmed"
        self.assertEqual(b.reconcile_effect(effect, self.mapping, receipt, active_attempt_id="dispatch-attempt-1")["action"], "quarantine")
        effect["state"] = "outcome_unknown"
        effect["operation_type"] = "unknown.write"
        self.assertEqual(b.reconcile_effect(effect, self.mapping, receipt, active_attempt_id="dispatch-attempt-1")["action"], "quarantine")

    def test_execution_invalid_json_domain_is_quarantined(self):
        event = self.execution(payload={"not_allowed": 1.5})
        plan = b.plan_execution(event, self.mapping, linear_revision="lin-v4", now=NOW)
        self.assertEqual(plan["reason"], "invalid_event")
        self.assertEqual(plan["effects"], [])

    def test_project_receipt_binding_uses_project_external_id(self):
        payload = self.payload()
        payload["type"] = "Project"
        payload["data"] = {"id": "lp-a", "description": "project scope", "updatedAt": "2026-10-31T12:00:00Z"}
        effect = self.plan(payload)["effects"][0]
        effect.update(state="outcome_unknown", authorization_ref="native-authority-1", version=5)
        receipt = {"context": self.mapping.for_entity("Project"), "operation_id": effect["payload"]["operation_id"],
                   "intent_id": effect["intent_id"], "payload_sha256": effect["payload_sha256"],
                   "external_id": "pp-a", "receipt_id": "native-receipt-1", "outcome": "confirmed",
                   "attempt_id": "dispatch-attempt-1", "operation_type": "paperclip.sync_scope", "procedure_version": "linear-bridge.offline.v1"}
        self.assertEqual(b.reconcile_effect(effect, self.mapping, receipt, active_attempt_id="dispatch-attempt-1")["action"], "record_confirmed")
        receipt["external_id"] = "pi-a"
        self.assertEqual(b.reconcile_effect(effect, self.mapping, receipt, active_attempt_id="dispatch-attempt-1")["action"], "quarantine")

    def test_effect_payload_detached_and_integrity_checked(self):
        event = self.execution()
        plan = b.plan_execution(event, self.mapping, linear_revision="lin-v4", now=NOW)
        effect = plan["effects"][0]
        event["payload"]["technical_receipt"] = "tampered-after-plan"
        self.assertEqual(effect["payload"]["source_snapshot"]["payload"]["technical_receipt"], "receipt-5")
        b.validate_effect_intent(effect)
        effect["payload"]["native_state_id"] = "tampered"
        self.assertEqual(b.reconcile_effect(effect, self.mapping, None)["action"], "quarantine")


if __name__ == "__main__":
    unittest.main()
