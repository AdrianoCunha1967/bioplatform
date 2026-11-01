"""Synthetic acceptance checks for a proposed metadata-only M06 interface."""
from dataclasses import FrozenInstanceError, replace
from datetime import UTC, datetime
import unittest

from integrations import drive
from integrations.common import ContractError
from integrations.drive.models import AccessDependency
from tests.document_access.test_documents import DOC, SHORTCUT, FakeDrive, metadata


class InspectionCandidateTests(unittest.TestCase):
    def setUp(self):
        self.provider = FakeDrive()
        self.provider.error = drive.DocumentAccessError
        self.policy = drive.DocumentPolicy(
            tenant_id='tenant-a', company_id='company-a', project_id='project-a',
            access_policy_id='policy-a-v1', root_ids=frozenset({'root'}),
            shared_drive_ids=frozenset(), output_policy=drive.OutputPolicy(frozenset()))
        self.client = drive.DriveDocuments(self.policy, self.provider)

    def test_inspection_returns_scoped_metadata_without_content(self):
        self.assertTrue(hasattr(self.client, 'inspect_document'),
                        'Public metadata-only interface has not been implemented')
        self.assertTrue(hasattr(drive, 'DocumentInspection'),
                        'Metadata inspection result has not been exported')
        result = self.client.inspect_document('doc')
        self.assertIsInstance(result, drive.DocumentInspection)
        self.assertEqual(result.requested_source_id, 'doc')
        self.assertEqual(result.effective_source_id, 'doc')
        self.assertEqual(result.revision, '1')
        self.assertEqual(result.source_mime, 'application/pdf')
        self.assertEqual(result.content_mime, 'application/pdf')
        self.assertEqual((result.tenant_id, result.company_id, result.project_id, result.access_policy_id),
                         ('tenant-a', 'company-a', 'project-a', 'policy-a-v1'))
        self.assertEqual({item.source_id for item in result.dependencies}, {'doc', 'folder', 'root'})
        self.assertFalse(hasattr(result, 'content'))
        self.assertFalse(any(params.get('alt') == 'media' or path.endswith('/export')
                             for path, params, _ in self.provider.requests))

    def test_inspection_is_not_a_capture_or_evidence_authority(self):
        inspection = self.client.inspect_document('doc')
        self.assertNotIsInstance(inspection, drive.DocumentRef)
        self.assertFalse(hasattr(inspection, 'sha256'))
        with self.assertRaises(drive.DocumentAccessError):
            self.client.get_evidence(inspection)

    def test_inspection_defensively_freezes_dependency_collection(self):
        original = self.client.inspect_document('doc')
        mutable = list(original.dependencies)
        copied = replace(original, dependencies=mutable)
        mutable.clear()
        self.assertIsInstance(copied.dependencies, tuple)
        self.assertEqual(copied.dependencies, original.dependencies)
        with self.assertRaises(FrozenInstanceError):
            copied.revision = '2'

    def test_constructed_inspection_rejects_invalid_metadata_shapes(self):
        original = self.client.inspect_document('doc')
        invalid = [
            {'requested_source_id': 'bad id'}, {'effective_source_id': ''},
            {'revision': 'bad'}, {'source_mime': 'bad'}, {'content_mime': 'bad'},
            {'tenant_id': ''}, {'company_id': ''}, {'project_id': ''},
            {'access_policy_id': ''}, {'dependencies': [object()]},
            {'dependencies': [AccessDependency('bad id', '1', 'a' * 64)]},
            {'dependencies': [AccessDependency('doc', 'bad', 'a' * 64)]},
            {'dependencies': [AccessDependency('doc', '1', 'bad')]},
        ]
        for changes in invalid:
            with self.subTest(changes=changes), self.assertRaises(ContractError):
                replace(original, **changes)

    def test_native_document_reports_export_mime_without_exporting(self):
        self.provider.files['doc']['mimeType'] = DOC
        inspection = self.client.inspect_document('doc')
        self.assertEqual(inspection.source_mime, DOC)
        self.assertEqual(inspection.content_mime, 'text/plain')
        self.assertFalse(any(path.endswith('/export') for path, _, _ in self.provider.requests))

    def test_inspection_denies_missing_download_capability_without_media(self):
        self.provider.files['doc']['capabilities']['canDownload'] = False
        with self.assertRaises(drive.DocumentAccessError):
            self.client.inspect_document('doc')
        self.assertFalse(any(params.get('alt') == 'media' for _, params, _ in self.provider.requests))

    def test_inspection_denies_source_outside_the_policy_root(self):
        self.provider.files['doc']['parents'] = ['outside']
        with self.assertRaises(drive.DocumentAccessError):
            self.client.inspect_document('doc')
        self.assertFalse(any(params.get('alt') == 'media' for _, params, _ in self.provider.requests))

    def test_inspection_rejects_unsupported_mime(self):
        self.provider.files['doc']['mimeType'] = 'application/x-executable'
        with self.assertRaises(drive.DocumentAccessError):
            self.client.inspect_document('doc')
        self.assertFalse(any(params.get('alt') == 'media' for _, params, _ in self.provider.requests))

    def test_inspection_preserves_shortcut_dependencies_under_m06_policy(self):
        self.provider.files['link'] = metadata('link', ['root'], SHORTCUT,
                                               shortcutDetails={'targetId': 'doc'})
        inspection = self.client.inspect_document('link')
        self.assertEqual(inspection.requested_source_id, 'link')
        self.assertEqual(inspection.effective_source_id, 'doc')
        self.assertIn('link', {item.source_id for item in inspection.dependencies})
        self.assertIn('doc', {item.source_id for item in inspection.dependencies})
        self.assertFalse(any(params.get('alt') == 'media' for _, params, _ in self.provider.requests))

    def test_acl_change_during_inspection_is_rejected(self):
        count = 0
        def mutate(fake, identity):
            nonlocal count
            if identity == 'doc':
                count += 1
                if count == 2:
                    fake.files['doc']['permissions'][0]['role'] = 'writer'
                    fake.files['doc']['version'] = '2'
        self.provider.on_metadata = mutate
        with self.assertRaises(drive.DocumentAccessError):
            self.client.inspect_document('doc')

    def test_inspection_invalidates_existing_derivative_when_changed_or_denied(self):
        for failure in ('revision', 'denied'):
            with self.subTest(failure=failure):
                provider = FakeDrive()
                provider.error = drive.DocumentAccessError
                client = drive.DriveDocuments(
                    self.policy, provider,
                    clock=lambda: datetime(2026, 10, 31, 12, tzinfo=UTC),
                    extractor=lambda read: (drive.EvidenceSpan(
                        document=read.reference, method='text', extractor_version='synthetic-1',
                        page=1, excerpt='synthetic', coordinates=None, time_start=None, time_end=None),))
                derivative = client.get_evidence(client.get_document('doc').reference).derivative_id
                self.assertTrue(client.is_derivative_current(derivative))
                provider.requests.clear()
                if failure == 'revision':
                    provider.files['doc']['version'] = '2'
                    self.assertEqual(client.inspect_document('doc').revision, '2')
                    provider.files['doc']['version'] = '1'
                else:
                    provider.files['doc']['capabilities']['canDownload'] = False
                    with self.assertRaises(drive.DocumentAccessError):
                        client.inspect_document('doc')
                    provider.files['doc']['capabilities']['canDownload'] = True
                self.assertFalse(any(params.get('alt') == 'media' or path.endswith('/export')
                                     for path, params, _ in provider.requests))
                # Restoring the old metadata must not revive a derivative after
                # inspection observed either a changed source or denied access.
                self.assertFalse(client.is_derivative_current(derivative))

    def test_denied_folder_inspection_does_not_invalidate_unchanged_derivative(self):
        provider = FakeDrive()
        provider.error = drive.DocumentAccessError
        client = drive.DriveDocuments(
            self.policy, provider,
            clock=lambda: datetime(2026, 10, 31, 12, tzinfo=UTC),
            extractor=lambda read: (drive.EvidenceSpan(
                document=read.reference, method='text', extractor_version='synthetic-1',
                page=1, excerpt='synthetic'),))
        derivative = client.get_evidence(client.get_document('doc').reference).derivative_id
        self.assertTrue(client.is_derivative_current(derivative))
        provider.requests.clear()
        with self.assertRaises(drive.DocumentAccessError):
            client.inspect_document('root')
        self.assertTrue(client.is_derivative_current(derivative))
        self.assertFalse(any(params.get('alt') == 'media' or path.endswith('/export')
                             for path, params, _ in provider.requests))

    def test_provider_error_is_sanitized(self):
        def fail(fake, identity):
            raise RuntimeError('synthetic-provider-private-marker')
        self.provider.on_metadata = fail
        with self.assertRaises(drive.DocumentAccessError) as raised:
            self.client.inspect_document('doc')
        self.assertNotIn('synthetic-provider-private-marker', str(raised.exception))


if __name__ == '__main__':
    unittest.main(verbosity=2)
