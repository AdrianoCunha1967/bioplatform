"""Offline orchestration cases; never contacts Drive, PostgreSQL, or storage."""
from datetime import UTC, datetime
from dataclasses import replace
from threading import Event, Thread
import unittest
from unittest.mock import patch

from integrations.drive import (DriveDocuments, DocumentAccessError, DocumentPolicy,
                                 OutputPolicy)
from integrations.drive.broker_capture import (
    AuthorizedDriveIdentity, BrokerCaptureAdapter, BrokerCaptureError,
    CaptureAuthorization, PostgresAttemptLedger, PrivateCommitEvidence,
    create_regional_drive_consumer,
)
from tests.document_access.test_documents import FakeDrive, NOW


ATTEMPT = '11111111-1111-4111-8111-111111111111'
INTENT = '22222222-2222-4222-8222-222222222222'


class StreamTransport:
    def __init__(self):
        self.drive = FakeDrive()
        self.drive.error = DocumentAccessError
        self.metadata_reads = 0
        self.media_reads = 0
        self.before_stream = None

    def get(self, path, *, params, max_bytes):
        self.metadata_reads += 1
        return self.drive.get(path, params=params, max_bytes=max_bytes)

    def stream_to(self, path, *, params, max_bytes, write):
        body = self.drive.get(path, params=params, max_bytes=max_bytes)
        self.media_reads += 1
        if self.before_stream:
            self.before_stream()
        for offset in range(0, len(body), 7):
            write(body[offset:offset + 7])


class Authority:
    def __init__(self):
        self.allowed = True
        self.authorization = CaptureAuthorization(
            tenant_id='tenant-a', intent_id=INTENT, operation_type='drive.capture_to_sink',
            idempotency_key='capture-doc-v1', payload_sha256='a' * 64,
            procedure_version='v1', authorization_ref='approval-1',
            authorization_expires_at=datetime(2027, 1, 1, tzinfo=UTC), intent_version=0,
            authorized_identity_email='drive@service.iam.gserviceaccount.com',
            source_id='doc', source_revision='1', company_id='company-a',
            project_id='project-a', access_policy_id='policy-a', region='region-a')

    def load_authorized(self, intent_id):
        return self.authorization

    def revalidate(self, authorization, inspection):
        return self.allowed


class Regional:
    def __init__(self, transport):
        self.transport = transport
        self.region_current = True

    def is_bound_to(self, authorization, email, region):
        return (self.region_current
                and authorization.authorized_identity_email == email
                and authorization.region == region
                and email == 'drive@service.iam.gserviceaccount.com'
                and region == 'region-a')

    def owns_transport(self, transport):
        return transport is self.transport


class IdentitySource:
    def __init__(self, identity, current=True, transport_region_current=True):
        self.identity = identity
        self.current = current
        self.transport_region_current = transport_region_current

    def resolve(self, authorization):
        return self.identity

    def is_current(self, authorization, email, region):
        return (self.current and email == self.identity.email and region == self.identity.region)

    def transport_matches_region(self, authorization, identity, transport):
        return (self.transport_region_current and identity is self.identity
                and transport is not None
                and authorization.region == identity.region)


class Ledger:
    def __init__(self, auth, state='authorized', attempt=None):
        self.auth = auth
        self.state = state
        self.attempt = attempt
        self.version = auth.intent_version
        self.finish_calls = []
        self.reserve_calls = []
        self.receipts = []

    def load_current(self, authorization):
        effect = dict(authorization.ledger_binding(), state=self.state,
                      version=self.version)
        head = None if self.attempt is None else dict(
            active_attempt_id=self.attempt['attempt_id'], effect_version=self.version)
        return {'effect': effect, 'attempt': self.attempt, 'head': head,
                'receipts': list(self.receipts)}

    def reserve(self, authorization, attempt_id):
        self.reserve_calls.append(attempt_id)
        self.state = 'dispatched'
        self.version += 1
        self.attempt = dict(attempt_id=attempt_id, state='dispatched',
            tenant_id=authorization.tenant_id, intent_id=authorization.intent_id,
            operation_type=authorization.operation_type,
            idempotency_key=authorization.idempotency_key,
            payload_sha256=authorization.payload_sha256,
            procedure_version=authorization.procedure_version,
            authorization_ref=authorization.authorization_ref,
            authorization_expires_at=authorization.authorization_expires_at,
            authorized_version=authorization.intent_version,
            dispatch_version=self.version, current_version=self.version)
        effect = dict(authorization.ledger_binding(), state=self.state, version=self.version)
        head = dict(active_attempt_id=attempt_id, effect_version=self.version)
        return {'effect': effect, 'attempt': self.attempt, 'head': head,
                'receipts': list(self.receipts)}

    def finish(self, authorization, attempt_id, state, evidence):
        self.finish_calls.append((attempt_id, state, evidence))
        self.state = state
        self.version += 1
        self.attempt['state'] = state
        self.attempt['current_version'] = self.version
        if state == 'confirmed':
            receipt_id = '44444444-4444-4444-8444-444444444444'
            self.receipts.append({'link': {'attempt_id': attempt_id,
                'tenant_id': authorization.tenant_id, 'intent_id': authorization.intent_id,
                'intent_version': self.version, 'receipt_id': receipt_id},
                'receipt': {'schema': 'bioplatform.execution-receipt.v1',
                    'receipt_id': receipt_id, 'intent_id': authorization.intent_id,
                    'tenant_id': authorization.tenant_id, 'intent_version': self.version,
                    'state': 'confirmed', 'occurred_at': '2026-11-02T00:00:00+00:00',
                    'recorded_at': '2026-11-02T00:00:01+00:00',
                    'procedure_version': authorization.procedure_version,
                    'implementation_version': 'broker-capture-test-1',
                    'evidence_refs': [evidence.evidence_ref],
                    'external_refs': [{'system': 'private_capture_sink', 'id': evidence.object_id}],
                    'version_refs': {'source_id': evidence.source_id,
                        'source_revision': evidence.source_revision,
                        'content_sha256': evidence.content_sha256,
                        'size_bytes': evidence.size_bytes,
                        'storage_version': evidence.storage_version}}})
        return {'state': state}


class Stage:
    def __init__(self, fail_commit=False, fail_abort=False):
        self.data = bytearray()
        self.aborted = False
        self.published = False
        self.fail_commit = fail_commit
        self.fail_abort = fail_abort
        self.capture = None

    def write(self, chunk):
        self.data.extend(chunk)
        return len(chunk)

    def commit(self, capture):
        self.capture = capture
        self.published = True
        if self.fail_commit:
            raise OSError('synthetic private backend detail')

    def abort(self):
        if self.fail_abort:
            raise OSError('synthetic private cleanup detail')
        self.aborted = True
        self.data.clear()

    def commit_evidence(self):
        if not self.published or self.capture is None or self.fail_commit:
            return None
        return PrivateCommitEvidence(
            attempt_id=ATTEMPT, object_id='object-opaque', source_id='doc',
            source_revision='1', content_sha256=self.capture.reference.sha256,
            size_bytes=self.capture.size_bytes, storage_version='version-1',
            evidence_ref='private-evidence-1')


class SinkFactory:
    def __init__(self, stage):
        self.stage = stage
        self.readbacks = 0
        self.calls = 0

    def __call__(self, inspection, *, attempt_id):
        self.calls += 1
        return self.stage

    def reconcile(self, inspection, *, attempt_id):
        self.readbacks += 1
        return PrivateCommitEvidence(
            attempt_id=attempt_id, object_id='object-opaque', source_id='doc',
            source_revision='1', content_sha256='b' * 64, size_bytes=17,
            storage_version='version-1', evidence_ref='private-evidence-1')


class BrokerCaptureAdapterTests(unittest.TestCase):
    def setUp(self):
        self.transport = StreamTransport()
        self.now = [NOW]
        policy = DocumentPolicy(tenant_id='tenant-a', company_id='company-a',
            project_id='project-a', access_policy_id='policy-a', root_ids=frozenset({'root'}),
            shared_drive_ids=frozenset(), output_policy=OutputPolicy(frozenset()))
        self.documents = DriveDocuments(policy, self.transport, clock=lambda: self.now[0])
        self.authority = Authority()
        self.ledger = Ledger(self.authority.authorization)
        self.stage = Stage()
        self.sinks = SinkFactory(self.stage)
        self.adapter = BrokerCaptureAdapter(documents=self.documents, authority=self.authority,
            ledger=self.ledger, sink_factory=self.sinks, regional_runtime=Regional(self.transport),
            regional_email='drive@service.iam.gserviceaccount.com', region='region-a',
            clock=lambda: self.now[0])

    def test_native_authorization_rejects_noncanonical_bindings(self):
        authorization = self.authority.authorization
        for changes in (
                {'intent_id': 'not-a-uuid'},
                {'operation_type': 'drive.get_document'},
                {'intent_version': True},
                {'payload_sha256': 'f' * 63},
                {'source_revision': 'revision-x'},
                {'authorization_expires_at': None},
                {'region': ' region-a '}):
            with self.subTest(changes=changes), self.assertRaises(BrokerCaptureError):
                replace(authorization, **changes)

    def test_capture_reserves_then_publishes_with_positive_same_attempt_evidence(self):
        capture = self.adapter.capture(intent_id=INTENT, source_id='doc', attempt_id=ATTEMPT)
        self.assertEqual(self.ledger.reserve_calls, [ATTEMPT])
        self.assertTrue(self.stage.published)
        self.assertEqual(self.transport.media_reads, 1)
        self.assertEqual(self.ledger.finish_calls[-1][1], 'confirmed')
        self.assertEqual(self.ledger.finish_calls[-1][2].content_sha256, capture.reference.sha256)

    def test_capture_rejects_reserved_head_attempt_mismatch_before_stream(self):
        reserve = self.ledger.reserve

        def reserve_with_bad_head(authorization, attempt_id):
            snapshot = reserve(authorization, attempt_id)
            snapshot['head']['active_attempt_id'] = '33333333-3333-4333-8333-333333333333'
            return snapshot

        self.ledger.reserve = reserve_with_bad_head
        with self.assertRaises(BrokerCaptureError):
            self.adapter.capture(intent_id=INTENT, source_id='doc', attempt_id=ATTEMPT)
        self.assertEqual(self.transport.media_reads, 0)
        self.assertEqual(self.ledger.reserve_calls, [ATTEMPT])

    def test_authority_revoked_after_reservation_blocks_before_stage_and_media(self):
        original = self.authority.revalidate
        calls = 0

        def revoke_after_initial_check(authorization, inspection):
            nonlocal calls
            calls += 1
            return original(authorization, inspection) if calls == 1 else False

        self.authority.revalidate = revoke_after_initial_check
        with self.assertRaises(BrokerCaptureError):
            self.adapter.capture(intent_id=INTENT, source_id='doc', attempt_id=ATTEMPT)
        self.assertEqual(calls, 2)
        self.assertEqual(self.sinks.calls, 0)
        self.assertEqual(self.transport.media_reads, 0)
        self.assertFalse(self.stage.published)
        self.assertFalse(self.stage.aborted)

    def test_source_version_or_acl_drift_during_stream_aborts_private_stage(self):
        mutations = (
            lambda drive: drive.files['doc'].update(version='2'),
            lambda drive: drive.files['doc']['permissions'][0].update(role='writer'),
        )
        for mutate in mutations:
            with self.subTest(mutation=mutate):
                self.setUp()
                self.transport.before_stream = lambda mutate=mutate: mutate(self.transport.drive)
                with self.assertRaises(BrokerCaptureError):
                    self.adapter.capture(intent_id=INTENT, source_id='doc', attempt_id=ATTEMPT)
                self.assertEqual(self.transport.media_reads, 1)
                self.assertFalse(self.stage.published)
                self.assertTrue(self.stage.aborted)
                self.assertEqual(self.ledger.finish_calls, [])

    def test_authority_revoked_at_commit_cleans_stage_without_publication(self):
        self.transport.before_stream = lambda: setattr(self.authority, 'allowed', False)
        with self.assertRaises(BrokerCaptureError):
            self.adapter.capture(intent_id=INTENT, source_id='doc', attempt_id=ATTEMPT)
        self.assertFalse(self.stage.published)
        self.assertTrue(self.stage.aborted)
        self.assertEqual(self.ledger.finish_calls, [])

    def test_rab_region_drift_at_commit_cleans_stage_without_publication(self):
        self.transport.before_stream = lambda: setattr(
            self.adapter._regional_runtime, 'region_current', False)
        with self.assertRaises(BrokerCaptureError):
            self.adapter.capture(intent_id=INTENT, source_id='doc', attempt_id=ATTEMPT)
        self.assertFalse(self.stage.published)
        self.assertTrue(self.stage.aborted)
        self.assertEqual(self.ledger.finish_calls, [])

    def test_head_fence_drift_at_commit_cleans_stage_without_publication(self):
        def drift_head():
            self.ledger.load_current = lambda authorization: {
                'effect': dict(authorization.ledger_binding(), state='dispatched', version=1),
                'attempt': dict(attempt_id=ATTEMPT, state='dispatched',
                    tenant_id=authorization.tenant_id, intent_id=authorization.intent_id,
                    operation_type=authorization.operation_type,
                    idempotency_key=authorization.idempotency_key,
                    payload_sha256=authorization.payload_sha256,
                    procedure_version=authorization.procedure_version,
                    authorization_ref=authorization.authorization_ref,
                    authorization_expires_at=authorization.authorization_expires_at,
                    authorized_version=authorization.intent_version, dispatch_version=1,
                    current_version=1),
                'head': {'active_attempt_id': '33333333-3333-4333-8333-333333333333',
                         'effect_version': 1},
                'receipts': []}
        self.transport.before_stream = drift_head
        with self.assertRaises(BrokerCaptureError):
            self.adapter.capture(intent_id=INTENT, source_id='doc', attempt_id=ATTEMPT)
        self.assertFalse(self.stage.published)
        self.assertTrue(self.stage.aborted)

    def test_unqualified_transport_is_rejected_before_drive_metadata(self):
        with self.assertRaises(BrokerCaptureError):
            BrokerCaptureAdapter(documents=self.documents, authority=self.authority,
                ledger=self.ledger, sink_factory=self.sinks, regional_runtime=Regional(object()),
                regional_email='drive@service.iam.gserviceaccount.com', region='region-a')
        self.assertEqual(self.transport.drive.requests, [])

    def test_authorization_identity_mismatch_is_rejected_before_drive_metadata(self):
        self.authority.authorization = replace(
            self.authority.authorization, authorized_identity_email='other@service.iam.gserviceaccount.com')
        with self.assertRaises(BrokerCaptureError):
            self.adapter.capture(intent_id=INTENT, source_id='doc', attempt_id=ATTEMPT)
        self.assertEqual(self.transport.drive.requests, [])

    def test_trusted_factory_calls_isolated_transport_with_regional_policy(self):
        from experiments.rab.session_adapter import AuthorizedDriveTransport
        identity = AuthorizedDriveIdentity(
            email='drive@service.iam.gserviceaccount.com', region='region-a', credentials=object())
        source = IdentitySource(identity)
        auth = self.authority.authorization
        fake_transport = object.__new__(AuthorizedDriveTransport)
        calls = []
        close_calls = []
        fake_transport.close = lambda: close_calls.append(True)

        def factory(credentials, *, timeout, regional_policy):
            calls.append((credentials, timeout, regional_policy))
            fake_transport._bound_policy = regional_policy
            return fake_transport

        with patch('experiments.rab.session_adapter.create_isolated_transport', side_effect=factory):
            documents, runtime = create_regional_drive_consumer(
                authorization=auth, identity_source=source,
                document_policy=self.documents._policy)
        self.assertIs(documents._transport, fake_transport)
        self.assertIs(calls[0][0], identity.credentials)
        self.assertIsNotNone(calls[0][2])
        self.assertEqual(calls[0][2].expected_email, identity.email)
        self.assertTrue(runtime.owns_transport(fake_transport))
        self.assertTrue(runtime.is_bound_to(auth, identity.email, identity.region))
        source.transport_region_current = False
        self.assertFalse(runtime.is_bound_to(auth, identity.email, identity.region))
        runtime.close()
        self.assertEqual(close_calls, [True])

    def test_rab_region_mismatch_is_rejected_after_factory_before_metadata_use(self):
        from experiments.rab.session_adapter import AuthorizedDriveTransport
        identity = AuthorizedDriveIdentity(
            email='drive@service.iam.gserviceaccount.com', region='region-a', credentials=object())
        source = IdentitySource(identity, transport_region_current=False)
        fake_transport = object.__new__(AuthorizedDriveTransport)
        fake_transport._bound_policy = None
        def factory(credentials, *, timeout, regional_policy):
            fake_transport._bound_policy = regional_policy
            return fake_transport

        with patch('experiments.rab.session_adapter.create_isolated_transport', side_effect=factory), \
             patch('experiments.rab.session_adapter.AuthorizedDriveTransport.close', autospec=True) as close:
            with self.assertRaises(BrokerCaptureError):
                create_regional_drive_consumer(authorization=self.authority.authorization,
                    identity_source=source, document_policy=self.documents._policy)
        close.assert_called_once_with(fake_transport)

    def test_regional_factory_reports_transport_close_failure(self):
        from experiments.rab.session_adapter import AuthorizedDriveTransport
        identity = AuthorizedDriveIdentity(
            email='drive@service.iam.gserviceaccount.com', region='region-a', credentials=object())
        source = IdentitySource(identity)
        current_values = iter((True, False))
        source.is_current = lambda authorization, email, region: next(current_values)
        fake_transport = object.__new__(AuthorizedDriveTransport)
        fake_transport._bound_policy = None
        def factory(credentials, *, timeout, regional_policy):
            fake_transport._bound_policy = regional_policy
            return fake_transport

        with patch('experiments.rab.session_adapter.create_isolated_transport', side_effect=factory), \
             patch('experiments.rab.session_adapter.AuthorizedDriveTransport.close',
                   side_effect=RuntimeError('private close detail')):
            with self.assertRaisesRegex(BrokerCaptureError, 'cleanup unconfirmed'):
                create_regional_drive_consumer(authorization=self.authority.authorization,
                    identity_source=source, document_policy=self.documents._policy)

    def test_identity_or_region_mismatch_is_rejected_before_transport_factory(self):
        policy = self.documents._policy
        candidates = (
            AuthorizedDriveIdentity('other@service.iam.gserviceaccount.com', 'region-a', object()),
            AuthorizedDriveIdentity('drive@service.iam.gserviceaccount.com', 'region-b', object()),
        )
        for identity in candidates:
            with self.subTest(email=identity.email, region=identity.region):
                with patch('experiments.rab.session_adapter.create_isolated_transport') as factory:
                    with self.assertRaises(BrokerCaptureError):
                        create_regional_drive_consumer(
                            authorization=self.authority.authorization,
                            identity_source=IdentitySource(identity), document_policy=policy)
                    factory.assert_not_called()

        valid_identity = AuthorizedDriveIdentity(
            'drive@service.iam.gserviceaccount.com', 'region-a', object())
        with patch('experiments.rab.session_adapter.create_isolated_transport') as factory:
            with self.assertRaises(BrokerCaptureError):
                create_regional_drive_consumer(authorization=self.authority.authorization,
                    identity_source=IdentitySource(valid_identity, current=False),
                    document_policy=policy)
            factory.assert_not_called()

        unqualified_source = IdentitySource(valid_identity)
        unqualified_source.transport_matches_region = None
        with patch('experiments.rab.session_adapter.create_isolated_transport') as factory:
            with self.assertRaises(BrokerCaptureError):
                create_regional_drive_consumer(authorization=self.authority.authorization,
                    identity_source=unqualified_source, document_policy=policy)
            factory.assert_not_called()

    def test_expired_authorization_blocks_before_reserving_attempt(self):
        self.now[0] = datetime(2027, 1, 1, 0, 0, 1, tzinfo=UTC)
        with self.assertRaises(BrokerCaptureError):
            self.adapter.capture(intent_id=INTENT, source_id='doc', attempt_id=ATTEMPT)
        self.assertEqual(self.ledger.reserve_calls, [])
        self.assertEqual(self.transport.media_reads, 0)

    def test_authorization_expiring_during_stream_cleans_private_stage(self):
        self.transport.before_stream = lambda: self.now.__setitem__(
            0, datetime(2027, 1, 1, 0, 0, 1, tzinfo=UTC))
        with self.assertRaises(BrokerCaptureError):
            self.adapter.capture(intent_id=INTENT, source_id='doc', attempt_id=ATTEMPT)
        self.assertFalse(self.stage.published)
        self.assertTrue(self.stage.aborted)

    def test_precommit_cleanup_failure_is_reported_without_publication(self):
        self.stage.fail_abort = True
        self.transport.before_stream = lambda: setattr(self.authority, 'allowed', False)
        with self.assertRaisesRegex(BrokerCaptureError, 'cleanup unconfirmed'):
            self.adapter.capture(intent_id=INTENT, source_id='doc', attempt_id=ATTEMPT)
        self.assertFalse(self.stage.published)
        self.assertFalse(self.stage.aborted)
        self.assertEqual(self.ledger.state, 'dispatched')
        self.assertEqual(self.ledger.finish_calls, [])

    def test_authorization_expiring_during_commit_fence_blocks_publication(self):
        original_load = self.ledger.load_current

        def expire_after_fence_read(authorization):
            current = original_load(authorization)
            self.now[0] = authorization.authorization_expires_at
            return current

        self.transport.before_stream = lambda: setattr(
            self.ledger, 'load_current', expire_after_fence_read)
        with self.assertRaises(BrokerCaptureError):
            self.adapter.capture(intent_id=INTENT, source_id='doc', attempt_id=ATTEMPT)
        self.assertEqual(self.transport.media_reads, 1)
        self.assertTrue(self.stage.aborted)
        self.assertFalse(self.stage.published)
        self.assertEqual(self.ledger.finish_calls, [])

    def test_precommit_validation_interrupt_cleans_stage_without_backend(self):
        def interrupt_validation(authorization, inspection):
            raise KeyboardInterrupt('synthetic private interruption detail')

        self.transport.before_stream = lambda: setattr(
            self.authority, 'revalidate', interrupt_validation)
        with self.assertRaises(BrokerCaptureError) as caught:
            self.adapter.capture(intent_id=INTENT, source_id='doc', attempt_id=ATTEMPT)
        self.assertNotIn('synthetic private', str(caught.exception))
        self.assertEqual(self.transport.media_reads, 1)
        self.assertTrue(self.stage.aborted)
        self.assertEqual(self.stage.data, bytearray())
        self.assertFalse(self.stage.published)
        self.assertEqual(self.ledger.finish_calls, [])

    def test_precommit_interruption_with_failed_cleanup_stays_unconfirmed(self):
        def interrupt_validation(authorization, inspection):
            raise SystemExit('synthetic private interruption detail')

        self.stage.fail_abort = True
        self.transport.before_stream = lambda: setattr(
            self.authority, 'revalidate', interrupt_validation)
        with self.assertRaisesRegex(BrokerCaptureError, 'cleanup unconfirmed'):
            self.adapter.capture(intent_id=INTENT, source_id='doc', attempt_id=ATTEMPT)
        self.assertFalse(self.stage.aborted)
        self.assertFalse(self.stage.published)
        self.assertEqual(self.ledger.finish_calls, [])

    def test_sink_without_evidence_method_is_cleaned_before_media(self):
        self.stage.commit_evidence = None
        with self.assertRaises(BrokerCaptureError):
            self.adapter.capture(intent_id=INTENT, source_id='doc', attempt_id=ATTEMPT)
        self.assertTrue(self.stage.aborted)
        self.assertFalse(self.stage.published)
        self.assertEqual(self.transport.media_reads, 0)
        self.assertEqual(self.ledger.finish_calls, [])

    def test_sink_property_failure_during_validation_cleans_stage(self):
        class BrokenEvidenceStage(Stage):
            @property
            def commit_evidence(self):
                raise RuntimeError('synthetic private property detail')

        broken = BrokenEvidenceStage()
        self.sinks.stage = broken
        with self.assertRaises(BrokerCaptureError) as caught:
            self.adapter.capture(intent_id=INTENT, source_id='doc', attempt_id=ATTEMPT)
        self.assertNotIn('synthetic private', str(caught.exception))
        self.assertTrue(broken.aborted)
        self.assertFalse(broken.published)
        self.assertEqual(self.transport.media_reads, 0)
        self.assertEqual(self.ledger.finish_calls, [])

    def test_refused_sink_without_abort_reports_cleanup_unconfirmed(self):
        self.stage.commit_evidence = None
        self.stage.abort = None
        with self.assertRaisesRegex(BrokerCaptureError, 'cleanup unconfirmed'):
            self.adapter.capture(intent_id=INTENT, source_id='doc', attempt_id=ATTEMPT)
        self.assertFalse(self.stage.published)
        self.assertEqual(self.transport.media_reads, 0)
        self.assertEqual(self.ledger.finish_calls, [])

    def test_ledger_attempt_drift_before_commit_cleans_private_stage(self):
        def drift_attempt():
            self.ledger.state = 'outcome_unknown'
            self.ledger.version += 1
            self.ledger.attempt['state'] = 'outcome_unknown'
            self.ledger.attempt['current_version'] = self.ledger.version

        self.transport.before_stream = drift_attempt
        with self.assertRaises(BrokerCaptureError):
            self.adapter.capture(intent_id=INTENT, source_id='doc', attempt_id=ATTEMPT)
        self.assertFalse(self.stage.published)
        self.assertTrue(self.stage.aborted)

    def test_concurrent_call_is_rejected_without_a_second_ledger_claim(self):
        entered, release = Event(), Event()

        def pause_on_source(drive, identity):
            if identity == 'doc':
                entered.set()
                release.wait(2)

        self.transport.drive.on_metadata = pause_on_source
        result = []
        worker = Thread(target=lambda: result.append(self.adapter.capture(
            intent_id=INTENT, source_id='doc', attempt_id=ATTEMPT)))
        worker.start()
        self.assertTrue(entered.wait(2))
        with self.assertRaises(BrokerCaptureError):
            self.adapter.capture(intent_id=INTENT, source_id='doc', attempt_id=ATTEMPT)
        release.set()
        worker.join(2)
        self.assertFalse(worker.is_alive())
        self.assertEqual(len(result), 1)
        self.assertEqual(self.ledger.reserve_calls, [ATTEMPT])

    def test_backend_error_is_unknown_and_never_retries_or_redownloads(self):
        self.stage.fail_commit = True
        with self.assertRaises(BrokerCaptureError):
            self.adapter.capture(intent_id=INTENT, source_id='doc', attempt_id=ATTEMPT)
        self.assertEqual(self.transport.media_reads, 1)
        self.assertEqual(self.ledger.reserve_calls, [ATTEMPT])
        self.assertEqual(self.ledger.finish_calls[-1][1], 'outcome_unknown')
        self.assertFalse(self.stage.aborted)

    def test_same_attempt_readback_confirms_without_a_second_drive_media_read(self):
        self.ledger.reserve(self.authority.authorization, ATTEMPT)
        self.ledger.reserve_calls.clear()
        self.ledger.state = 'outcome_unknown'
        self.ledger.attempt['state'] = 'outcome_unknown'
        result = self.adapter.reconcile(intent_id=INTENT, source_id='doc', attempt_id=ATTEMPT)
        self.assertEqual(result['state'], 'confirmed')
        self.assertEqual(self.sinks.readbacks, 1)
        self.assertEqual(self.transport.media_reads, 0)
        self.assertEqual(self.ledger.reserve_calls, [])

    def test_expired_authorization_blocks_unknown_attempt_readback(self):
        self.ledger.reserve(self.authority.authorization, ATTEMPT)
        self.ledger.state = 'outcome_unknown'
        self.ledger.attempt['state'] = 'outcome_unknown'
        self.now[0] = self.authority.authorization.authorization_expires_at
        with self.assertRaises(BrokerCaptureError):
            self.adapter.reconcile(intent_id=INTENT, source_id='doc', attempt_id=ATTEMPT)
        self.assertEqual(self.transport.metadata_reads, 0)
        self.assertEqual(self.sinks.readbacks, 0)
        self.assertEqual(self.transport.media_reads, 0)

    def test_authorization_expiring_during_reconcile_metadata_blocks_readback(self):
        self.ledger.reserve(self.authority.authorization, ATTEMPT)
        self.ledger.state = 'outcome_unknown'
        self.ledger.attempt['state'] = 'outcome_unknown'

        def expire_on_metadata(drive, identity):
            self.now[0] = self.authority.authorization.authorization_expires_at

        self.transport.drive.on_metadata = expire_on_metadata
        with self.assertRaises(BrokerCaptureError):
            self.adapter.reconcile(intent_id=INTENT, source_id='doc', attempt_id=ATTEMPT)
        self.assertGreater(self.transport.metadata_reads, 0)
        self.assertEqual(self.sinks.readbacks, 0)
        self.assertEqual(self.transport.media_reads, 0)
        self.assertEqual(self.ledger.finish_calls, [])

    def test_confirmed_ledger_readback_recovers_after_commit_ack_uncertainty(self):
        self.ledger.reserve(self.authority.authorization, ATTEMPT)
        evidence = PrivateCommitEvidence(attempt_id=ATTEMPT, object_id='object-opaque',
            source_id='doc', source_revision='1', content_sha256='d' * 64,
            size_bytes=17, storage_version='version-1', evidence_ref='evidence-1')
        self.ledger.finish(self.authority.authorization, ATTEMPT, 'confirmed', evidence)
        self.ledger.reserve_calls.clear()
        result = self.adapter.reconcile(intent_id=INTENT, source_id='doc', attempt_id=ATTEMPT)
        self.assertEqual(result, {'state': 'confirmed', 'attempt_id': ATTEMPT})
        self.assertEqual(self.sinks.readbacks, 0)
        self.assertEqual(self.transport.media_reads, 0)
        self.assertEqual(self.ledger.reserve_calls, [])

    def test_confirmed_ledger_readback_rejects_a_different_source_id(self):
        self.ledger.reserve(self.authority.authorization, ATTEMPT)
        evidence = PrivateCommitEvidence(attempt_id=ATTEMPT, object_id='object-opaque',
            source_id='doc', source_revision='1', content_sha256='d' * 64,
            size_bytes=17, storage_version='version-1', evidence_ref='evidence-1')
        self.ledger.finish(self.authority.authorization, ATTEMPT, 'confirmed', evidence)
        with self.assertRaises(BrokerCaptureError):
            self.adapter.reconcile(intent_id=INTENT, source_id='another-doc', attempt_id=ATTEMPT)
        self.assertEqual(self.sinks.readbacks, 0)
        self.assertEqual(self.transport.media_reads, 0)

    def test_confirmed_ledger_readback_rejects_extra_receipt_payload(self):
        self.ledger.reserve(self.authority.authorization, ATTEMPT)
        evidence = PrivateCommitEvidence(attempt_id=ATTEMPT, object_id='object-opaque',
            source_id='doc', source_revision='1', content_sha256='d' * 64,
            size_bytes=17, storage_version='version-1', evidence_ref='evidence-1')
        self.ledger.finish(self.authority.authorization, ATTEMPT, 'confirmed', evidence)
        self.ledger.receipts[0]['receipt']['unexpected_content'] = 'must never be accepted'
        with self.assertRaises(BrokerCaptureError):
            self.adapter.reconcile(intent_id=INTENT, source_id='doc', attempt_id=ATTEMPT)
        self.assertEqual(self.transport.media_reads, 0)

    def test_confirmed_ledger_readback_rejects_malformed_receipt_collection(self):
        self.ledger.reserve(self.authority.authorization, ATTEMPT)
        evidence = PrivateCommitEvidence(attempt_id=ATTEMPT, object_id='object-opaque',
            source_id='doc', source_revision='1', content_sha256='d' * 64,
            size_bytes=17, storage_version='version-1', evidence_ref='evidence-1')
        self.ledger.finish(self.authority.authorization, ATTEMPT, 'confirmed', evidence)
        current = self.ledger.load_current(self.authority.authorization)
        current['receipts'] = None
        with patch.object(self.ledger, 'load_current', return_value=current):
            with self.assertRaisesRegex(BrokerCaptureError, 'collection is malformed'):
                self.adapter.reconcile(intent_id=INTENT, source_id='doc', attempt_id=ATTEMPT)
        self.assertEqual(self.transport.metadata_reads, 0)
        self.assertEqual(self.transport.media_reads, 0)


    def test_reconcile_rejects_attempt_dispatch_version_drift_before_readback(self):
        self.ledger.reserve(self.authority.authorization, ATTEMPT)
        self.ledger.state = 'outcome_unknown'
        self.ledger.attempt['state'] = 'outcome_unknown'
        self.ledger.attempt['dispatch_version'] += 1
        with self.assertRaises(BrokerCaptureError):
            self.adapter.reconcile(intent_id=INTENT, source_id='doc', attempt_id=ATTEMPT)
        self.assertEqual(self.sinks.readbacks, 0)
        self.assertEqual(self.transport.media_reads, 0)
        self.assertEqual(self.transport.metadata_reads, 0)

    def test_reconcile_rejects_state_or_current_version_drift_before_readback(self):
        self.ledger.reserve(self.authority.authorization, ATTEMPT)
        self.ledger.state = 'outcome_unknown'
        self.ledger.attempt['state'] = 'outcome_unknown'
        for field, bad_value in (('state', 'dispatched'), ('current_version', 999)):
            original = self.ledger.attempt[field]
            self.ledger.attempt[field] = bad_value
            with self.subTest(field=field):
                with self.assertRaises(BrokerCaptureError):
                    self.adapter.reconcile(intent_id=INTENT, source_id='doc', attempt_id=ATTEMPT)
            self.ledger.attempt[field] = original
        self.assertEqual(self.sinks.readbacks, 0)
        self.assertEqual(self.transport.media_reads, 0)
        self.assertEqual(self.transport.metadata_reads, 0)

    def test_reconcile_rejects_dispatch_head_drift_before_drive_metadata(self):
        self.ledger.reserve(self.authority.authorization, ATTEMPT)
        self.ledger.state = 'outcome_unknown'
        self.ledger.attempt['state'] = 'outcome_unknown'
        current = self.ledger.load_current(self.authority.authorization)
        current['head']['active_attempt_id'] = '33333333-3333-4333-8333-333333333333'
        with patch.object(self.ledger, 'load_current', return_value=current):
            with self.assertRaises(BrokerCaptureError):
                self.adapter.reconcile(intent_id=INTENT, source_id='doc', attempt_id=ATTEMPT)
        self.assertEqual(self.sinks.readbacks, 0)
        self.assertEqual(self.transport.media_reads, 0)
        self.assertEqual(self.transport.metadata_reads, 0)


class PostgresAttemptLedgerTests(unittest.TestCase):
    def setUp(self):
        self.authorization = Authority().authorization
        self.connection = type('SyntheticConnection', (), {'close': lambda self: setattr(self, 'closed', True)})()
        self.connection.closed = False
        self.ledger = PostgresAttemptLedger(connection_factory=lambda: self.connection,
            implementation_version='synthetic-c1-14', clock=lambda: NOW)

    def test_sink_evidence_rejects_urls_queries_headers_and_jwt_shaped_refs(self):
        common = dict(attempt_id=ATTEMPT, object_id='object-1', source_id='doc',
            source_revision='1', content_sha256='c' * 64, size_bytes=12,
            storage_version='version-1', evidence_ref='evidence-1')
        unsafe = (
            ('object_id', 'https://storage.example/object/1?token=secret'),
            ('storage_version', 'version-1?generation=7'),
            ('evidence_ref', 'Bearer secret-value'),
            ('object_id', 'eyJhbGciOiJIUzI1NiJ9.eyJzdWIiOiIxMjM0NTY3ODkwIn0.signaturelong'),
        )
        for field, value in unsafe:
            with self.subTest(field=field, value=value[:24]):
                with self.assertRaises(BrokerCaptureError):
                    PrivateCommitEvidence(**{**common, field: value})

    def test_ledger_rejects_url_like_implementation_version(self):
        with self.assertRaises(BrokerCaptureError):
            PostgresAttemptLedger(connection_factory=lambda: self.connection,
                implementation_version='https://internal.example/release')

    def test_reserve_maps_exact_binding_to_common_claim_and_closes_connection(self):
        from integrations.common import attempt_ledger
        with patch.object(attempt_ledger, 'claim', return_value={'state': 'dispatched'}) as claim:
            result = self.ledger.reserve(self.authorization, ATTEMPT)
        self.assertEqual(result['state'], 'dispatched')
        self.assertEqual(claim.call_args.kwargs['binding'], self.authorization.ledger_binding())
        self.assertEqual(claim.call_args.kwargs['expected_version'], self.authorization.intent_version)
        self.assertTrue(self.connection.closed)

    def test_confirmed_receipt_stores_only_refs_and_version_metadata(self):
        from integrations.common import attempt_ledger
        evidence = PrivateCommitEvidence(attempt_id=ATTEMPT, object_id='object-1',
            source_id='doc', source_revision='1', content_sha256='c' * 64,
            size_bytes=12, storage_version='version-1', evidence_ref='evidence-1')
        effect = dict(self.authorization.ledger_binding(), state='dispatched', version=1)
        attempt = dict(self.authorization.ledger_binding(), attempt_id=ATTEMPT,
            state='dispatched', authorized_version=0, dispatch_version=1, current_version=1)
        current = {'effect': effect, 'attempt': attempt,
                   'head': {'active_attempt_id': ATTEMPT, 'effect_version': 1}}
        with patch.object(attempt_ledger, 'snapshot', return_value=current), \
             patch.object(attempt_ledger, 'record_result', return_value={'state': 'confirmed'}) as record:
            result = self.ledger.finish(self.authorization, ATTEMPT, 'confirmed', evidence)
        receipt = record.call_args.kwargs['receipt']
        self.assertEqual(result['state'], 'confirmed')
        self.assertEqual(receipt['external_refs'], [{'system': 'private_capture_sink', 'id': 'object-1'}])
        self.assertEqual(receipt['evidence_refs'], ['evidence-1'])
        self.assertEqual(set(receipt), {'receipt_id', 'state', 'occurred_at',
            'implementation_version', 'external_refs', 'evidence_refs', 'version_refs'})
        self.assertEqual(receipt['version_refs'], {'source_id': 'doc',
            'source_revision': '1', 'content_sha256': 'c' * 64,
            'size_bytes': 12, 'storage_version': 'version-1'})
        self.assertTrue(self.connection.closed)

    def test_finish_rejects_dispatch_version_drift_before_recording_result(self):
        from integrations.common import attempt_ledger
        effect = dict(self.authorization.ledger_binding(), state='dispatched', version=1)
        attempt = dict(self.authorization.ledger_binding(), attempt_id=ATTEMPT,
            state='dispatched', authorized_version=0, dispatch_version=2, current_version=1)
        current = {'effect': effect, 'attempt': attempt,
                   'head': {'active_attempt_id': ATTEMPT, 'effect_version': 1}}
        with patch.object(attempt_ledger, 'snapshot', return_value=current), \
             patch.object(attempt_ledger, 'record_result') as record:
            with self.assertRaises(BrokerCaptureError):
                self.ledger.finish(self.authorization, ATTEMPT, 'outcome_unknown', None)
        record.assert_not_called()
        self.assertTrue(self.connection.closed)


if __name__ == '__main__':
    unittest.main()
