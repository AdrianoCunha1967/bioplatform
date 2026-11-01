"""Offline regression checks for media failure through a Drive shortcut."""
from datetime import UTC, datetime, timedelta
from itertools import count
import unittest

from integrations import drive
from tests.document_access.test_documents import FakeDrive, SHORTCUT, metadata


class AliasInvalidationCandidateTests(unittest.TestCase):
    def setUp(self):
        self.provider = FakeDrive()
        self.provider.error = drive.DocumentAccessError
        self.provider.files['link'] = metadata(
            'link', ['root'], SHORTCUT, shortcutDetails={'targetId': 'doc'})
        self.provider.files['other'] = metadata('other', ['folder'])
        policy = drive.DocumentPolicy(
            tenant_id='tenant-a', company_id='company-a', project_id='project-a',
            access_policy_id='policy-a-v1', root_ids=frozenset({'root'}),
            shared_drive_ids=frozenset(), output_policy=drive.OutputPolicy(frozenset()))
        ticks = count()
        self.clock_should_fail = False
        def clock():
            if self.clock_should_fail:
                raise RuntimeError('synthetic clock failure')
            return datetime(2026, 10, 31, 12, tzinfo=UTC) + timedelta(seconds=next(ticks))
        self.client = drive.DriveDocuments(
            policy, self.provider,
            clock=clock,
            extractor=lambda read: (drive.EvidenceSpan(
                document=read.reference, method='text', extractor_version='synthetic-1',
                page=1, excerpt='synthetic'),))

    def capture_evidence(self, source_id):
        reference = self.client.get_document(source_id).reference
        derivative = self.client.get_evidence(reference).derivative_id
        self.assertTrue(self.client.is_derivative_current(derivative))
        return derivative

    def test_failed_target_media_invalidates_direct_and_shortcut_derivatives(self):
        direct = self.capture_evidence('doc')
        through_link = self.capture_evidence('link')
        unrelated = self.capture_evidence('other')
        def fail(_):
            raise RuntimeError('synthetic-private-provider-marker')
        self.provider.after_read = fail
        with self.assertRaises(drive.DocumentAccessError) as raised:
            self.client.get_document('link')
        self.assertNotIn('synthetic-private-provider-marker', str(raised.exception))
        self.provider.after_read = None
        self.assertFalse(self.client.is_derivative_current(direct))
        self.assertFalse(self.client.is_derivative_current(through_link))
        self.assertTrue(self.client.is_derivative_current(unrelated))

    def test_missing_shortcut_does_not_invalidate_independent_target(self):
        direct = self.capture_evidence('doc')
        self.provider.files.pop('link')
        self.provider.requests.clear()
        with self.assertRaises(drive.DocumentAccessError):
            self.client.get_document('link')
        self.assertTrue(self.client.is_derivative_current(direct))
        self.assertFalse(any(params.get('alt') == 'media' or path.endswith('/export')
                             for path, params, _ in self.provider.requests))

    def test_target_capability_revocation_invalidates_direct_derivative(self):
        direct = self.capture_evidence('doc')
        self.provider.files['doc']['capabilities']['canDownload'] = False
        with self.assertRaises(drive.DocumentAccessError):
            self.client.get_document('link')
        self.provider.files['doc']['capabilities']['canDownload'] = True
        self.assertFalse(self.client.is_derivative_current(direct))

    def test_shortcut_change_after_media_preserves_direct_target_derivative(self):
        direct = self.capture_evidence('doc')
        through_link = self.capture_evidence('link')
        self.provider.after_read = lambda provider: provider.files['link'].update(parents=['folder'])
        with self.assertRaises(drive.DocumentAccessError):
            self.client.get_document('link')
        self.provider.after_read = None
        self.assertTrue(self.client.is_derivative_current(direct))
        self.assertFalse(self.client.is_derivative_current(through_link))

    def test_clock_failure_after_media_preserves_direct_target_derivative(self):
        direct = self.capture_evidence('doc')
        through_link = self.capture_evidence('link')
        self.clock_should_fail = True
        with self.assertRaises(drive.DocumentAccessError):
            self.client.get_document('link')
        self.clock_should_fail = False
        self.assertTrue(self.client.is_derivative_current(direct))
        self.assertFalse(self.client.is_derivative_current(through_link))


if __name__ == '__main__':
    unittest.main(verbosity=2)
