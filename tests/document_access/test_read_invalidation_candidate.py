"""Offline regression checks for conservative document-read invalidation."""
from datetime import UTC, datetime
import unittest

from integrations import drive
from tests.document_access.test_documents import FakeDrive


class ReadInvalidationCandidateTests(unittest.TestCase):
    def make_captured(self, *, root_can_download=True):
        provider = FakeDrive()
        provider.error = drive.DocumentAccessError
        provider.files['root']['capabilities']['canDownload'] = root_can_download
        policy = drive.DocumentPolicy(
            tenant_id='tenant-a', company_id='company-a', project_id='project-a',
            access_policy_id='policy-a-v1', root_ids=frozenset({'root'}),
            shared_drive_ids=frozenset(), output_policy=drive.OutputPolicy(frozenset()))
        client = drive.DriveDocuments(
            policy, provider,
            clock=lambda: datetime(2026, 10, 31, 12, tzinfo=UTC),
            extractor=lambda read: (drive.EvidenceSpan(
                document=read.reference, method='text', extractor_version='synthetic-1',
                page=1, excerpt='synthetic'),))
        derivative = client.get_evidence(client.get_document('doc').reference).derivative_id
        self.assertTrue(client.is_derivative_current(derivative))
        provider.requests.clear()
        return provider, client, derivative

    def test_denied_unchanged_folder_does_not_invalidate_descendant(self):
        for root_can_download in (True, False):
            with self.subTest(root_can_download=root_can_download):
                provider, client, derivative = self.make_captured(
                    root_can_download=root_can_download)
                with self.assertRaises(drive.DocumentAccessError):
                    client.get_document('root')
                self.assertTrue(client.is_derivative_current(derivative))
                self.assertFalse(any(params.get('alt') == 'media' or path.endswith('/export')
                                     for path, params, _ in provider.requests))

    def test_changed_mime_still_invalidates_after_unsupported_read(self):
        provider, client, derivative = self.make_captured()
        provider.files['doc']['mimeType'] = 'application/x-synthetic-unsupported'
        with self.assertRaises(drive.DocumentAccessError):
            client.get_document('doc')
        provider.files['doc']['mimeType'] = 'application/pdf'
        self.assertFalse(client.is_derivative_current(derivative))
        self.assertFalse(any(params.get('alt') == 'media' or path.endswith('/export')
                             for path, params, _ in provider.requests))

    def test_changed_folder_acl_still_invalidates_after_unsupported_read(self):
        provider, client, derivative = self.make_captured()
        provider.files['root']['permissions'][0]['role'] = 'writer'
        with self.assertRaises(drive.DocumentAccessError):
            client.get_document('root')
        provider.files['root']['permissions'][0]['role'] = 'reader'
        self.assertFalse(client.is_derivative_current(derivative))
        self.assertFalse(any(params.get('alt') == 'media' or path.endswith('/export')
                             for path, params, _ in provider.requests))

    def test_media_failure_still_invalidates_and_sanitizes_error(self):
        provider, client, derivative = self.make_captured()
        def fail(_):
            raise RuntimeError('synthetic-private-provider-marker')
        provider.after_read = fail
        with self.assertRaises(drive.DocumentAccessError) as raised:
            client.get_document('doc')
        self.assertNotIn('synthetic-private-provider-marker', str(raised.exception))
        provider.after_read = None
        self.assertFalse(client.is_derivative_current(derivative))


if __name__ == '__main__':
    unittest.main(verbosity=2)
