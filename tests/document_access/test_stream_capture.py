"""Synthetic HTTP + private file staging; exercises real policy and streaming code."""
from dataclasses import replace
import hashlib
import io
import tempfile
import tracemalloc
import unittest
from urllib.parse import parse_qs, urlsplit

from integrations.drive import DriveDocuments, DriveHTTPTransport, DocumentAccessError, DocumentPolicy, OutputPolicy
from tests.document_access.test_documents import FakeDrive, NOW, DOC, SHORTCUT, metadata


class Response(io.BytesIO):
    def getcode(self):
        return 200

    def geturl(self):
        return self.url


class GeneratedResponse(Response):
    def __init__(self, size, after=None, interrupt=None):
        super().__init__()
        self.remaining = size
        self.after = after
        self.interrupt = interrupt
        self.reads = []

    def read(self, size=-1):
        if not 1 <= size <= 65536:
            raise AssertionError('unbounded read')
        self.reads.append(size)
        if self.interrupt and len(self.reads) == 2:
            raise self.interrupt('synthetic-private-body')
        count = min(size, self.remaining)
        self.remaining -= count
        if not count and self.after:
            self.after()
        return b'x' * count


class HTTPFixture:
    def __init__(self, size):
        self.drive = FakeDrive()
        self.drive.error = DocumentAccessError
        self.size = size
        self.after = None
        self.interrupt = None
        self.media = []
        self.requests = []

    def open(self, request, timeout):
        parsed = urlsplit(request.full_url)
        path = parsed.path.removeprefix('/drive/v3/')
        params = {key: values[0] for key, values in parse_qs(parsed.query).items()}
        self.requests.append((path, params))
        if params.get('alt') == 'media' or path.endswith('/export'):
            response = GeneratedResponse(self.size, self.after, self.interrupt)
            self.media.append(response)
        else:
            response = Response(self.drive.get(path, params=params, max_bytes=1048576))
        response.url = request.full_url
        return response


class FileTransaction:
    """Actual temporary file; only verified commit publishes a receipt in this fixture."""
    def __init__(self):
        self.file = tempfile.TemporaryFile()
        self.visible = None
        self.aborted = False
        self.writes = 0
        self.before_write = None
        self.before_commit = None

    def write(self, chunk):
        self.writes += 1
        if self.before_write:
            self.before_write()
        return self.file.write(chunk)

    def commit(self, capture):
        if self.before_commit:
            self.before_commit()
        self.file.seek(0)
        digest, size = hashlib.sha256(), 0
        while chunk := self.file.read(65536):
            size += len(chunk)
            digest.update(chunk)
        if digest.hexdigest() != capture.reference.sha256 or size != capture.size_bytes:
            raise ValueError('synthetic staging corruption')
        self.file.close()
        self.visible = capture

    def abort(self):
        self.aborted = True
        self.file.close()


class StreamCaptureTests(unittest.TestCase):
    def setUp(self):
        self.http = HTTPFixture(3)
        self.policy = DocumentPolicy(tenant_id='tenant-a', company_id='company-a', project_id='project-a',
            access_policy_id='policy-a', root_ids=frozenset({'root'}), shared_drive_ids=frozenset(),
            output_policy=OutputPolicy(frozenset()))
        self.transport = DriveHTTPTransport(lambda: 'synthetic-token', opener=self.http)
        self.client = DriveDocuments(self.policy, self.transport, clock=lambda: NOW)
        self.sink = FileTransaction()
        self.addCleanup(self.sink.file.close)
        self.inspection = None

    def factory(self, inspection):
        self.inspection = inspection
        return self.sink

    def capture(self, identity='doc'):
        self.assertTrue(callable(getattr(self.client, 'capture_to_sink', None)), 'real streaming capture API absent')
        return self.client.capture_to_sink(identity, self.factory)

    def assert_aborted(self):
        self.assertIsNone(self.sink.visible)
        self.assertTrue(self.sink.aborted)
        self.assertTrue(self.sink.file.closed)
        self.assertTrue(all(response.closed for response in self.http.media))

    def test_incremental_capture_returns_metadata_and_no_content(self):
        result = self.capture()
        self.assertEqual(result.size_bytes, 3)
        self.assertEqual(result.reference.sha256, 'cd2eb0837c9b4c962c22d2ff8b5441b7b45805887f051d39bf133b583baf6860')
        self.assertEqual(result.inspection, self.inspection)
        self.assertEqual(result.reference.mime, 'application/pdf')
        self.assertFalse(hasattr(result, 'content'))
        self.assertEqual(self.sink.visible, result)
        self.assertFalse(self.sink.aborted)
        self.assertTrue(self.http.media[0].closed)

    def test_private_chunks_are_not_visible_before_final_revalidation(self):
        def check_staging():
            self.assertIsNone(self.sink.visible)
        self.sink.before_write = check_staging
        self.http.after = lambda: self.http.drive.files['folder'].update(version='2')
        with self.assertRaises(DocumentAccessError):
            self.capture()
        self.assert_aborted()

    def test_post_stream_revocations_and_path_changes_abort(self):
        mutations = [lambda f: f['doc']['capabilities'].update(canDownload=False),
                     lambda f: f['doc'].update(version='2'),
                     lambda f: f['folder'].update(parents=['outside']),
                     lambda f: f['root'].update(permissions=[]),
                     lambda f: f['doc'].update(trashed=True)]
        for mutate in mutations:
            with self.subTest(mutation=mutate):
                self.setUp()
                self.http.after = lambda: mutate(self.http.drive.files)
                with self.assertRaises(DocumentAccessError):
                    self.capture()
                self.assert_aborted()

    def test_denied_before_media_does_not_create_sink(self):
        self.http.drive.files['doc']['capabilities']['canDownload'] = False
        with self.assertRaises(DocumentAccessError):
            self.capture()
        self.assertIsNone(self.inspection)
        self.assertFalse(self.http.media)

    def test_exact_limit_succeeds_and_one_byte_over_aborts(self):
        for size in (65536, 65537):
            with self.subTest(size=size):
                self.setUp()
                self.http.size = size
                self.client = DriveDocuments(replace(self.policy, blob_limit=65536), self.transport, clock=lambda: NOW)
                if size == 65536:
                    self.assertEqual(self.capture().size_bytes, size)
                else:
                    with self.assertRaises(DocumentAccessError):
                        self.capture()
                    self.assert_aborted()

    def test_short_writes_and_sink_exceptions_abort(self):
        for result in (None, True, 0, 2):
            with self.subTest(result=result):
                self.setUp()
                self.sink.write = lambda chunk: result
                with self.assertRaises(DocumentAccessError):
                    self.capture()
                self.assert_aborted()

    def test_provider_failure_and_keyboard_interrupt_close_and_abort(self):
        for kind in (OSError, KeyboardInterrupt, SystemExit):
            with self.subTest(kind=kind):
                self.setUp()
                self.http.size = 131072
                self.http.interrupt = kind
                with self.assertRaises(DocumentAccessError if kind is OSError else kind):
                    self.capture()
                self.assert_aborted()

    def test_staging_corruption_is_rejected_by_transaction(self):
        self.sink.before_commit = lambda: (self.sink.file.seek(0), self.sink.file.write(b'z'))
        with self.assertRaises(DocumentAccessError) as caught:
            self.capture()
        self.assertIn('reconcil', str(caught.exception))
        self.assertIsNone(self.sink.visible)
        self.assertFalse(self.sink.aborted)

    def test_commit_outcome_unknown_must_not_abort_a_published_object(self):
        original_commit = self.sink.commit

        def unknown(capture):
            original_commit(capture)
            raise OSError('synthetic-private-body')

        self.sink.commit = unknown
        with self.assertRaises(DocumentAccessError) as caught:
            self.capture()
        self.assertIn('reconcil', str(caught.exception))
        self.assertNotIn('synthetic-private-body', str(caught.exception))
        self.assertIsNotNone(self.sink.visible)
        self.assertFalse(self.sink.aborted)

    def test_export_and_shortcut_use_same_policy_and_content_route(self):
        self.http.drive.files['doc']['mimeType'] = DOC
        self.http.drive.files['alias'] = metadata('alias', ['folder'], SHORTCUT,
            shortcutDetails={'targetId': 'doc', 'targetMimeType': DOC})
        result = self.capture('alias')
        self.assertEqual(result.reference.mime, 'text/plain')
        self.assertEqual(result.reference.source_id, 'doc')
        self.assertEqual(result.inspection.requested_source_id, 'alias')
        self.assertIn(('files/doc/export', {'mimeType': 'text/plain'}), self.http.requests)
        self.assertEqual({d.source_id for d in result.inspection.dependencies}, {'root', 'folder', 'doc', 'alias'})

    def test_overridden_get_does_not_inherit_unrestricted_streaming(self):
        class RegionalTransport(DriveHTTPTransport):
            def get(self, *args, **kwargs):
                raise DocumentAccessError('regional boundary unavailable')
        transport = RegionalTransport(lambda: 'synthetic-token', opener=self.http)
        self.assertTrue(callable(getattr(transport, 'stream_to', None)), 'bounded transport streaming API absent')
        with self.assertRaises(DocumentAccessError):
            transport.stream_to('files/doc', params={'alt': 'media'}, max_bytes=3, write=self.sink.write)
        self.assertFalse(self.http.requests)

    def test_get_only_transport_fails_closed_before_any_provider_call(self):
        self.client = DriveDocuments(self.policy, self.http.drive, clock=lambda: NOW)
        with self.assertRaises(DocumentAccessError):
            self.capture()
        self.assertFalse(self.http.drive.requests)
        self.assertIsNone(self.inspection)

    def test_empty_content_is_a_real_zero_byte_capture(self):
        self.http.size = 0
        result = self.capture()
        self.assertEqual(result.size_bytes, 0)
        self.assertEqual(result.reference.sha256,
                         'e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855')
        self.assertEqual(self.sink.writes, 0)

    def test_sink_write_exception_and_rollback_failure_are_sanitized(self):
        def fail():
            raise OSError('synthetic-private-body')

        self.sink.before_write = fail
        with self.assertRaises(DocumentAccessError) as caught:
            self.capture()
        self.assert_aborted()
        self.assertNotIn('synthetic-private-body', str(caught.exception))
        self.setUp()
        self.sink.before_write = fail
        self.sink.abort = fail
        with self.assertRaises(DocumentAccessError) as caught:
            self.capture()
        self.assertIn('reconciliation', str(caught.exception))
        self.assertNotIn('synthetic-private-body', str(caught.exception))
        self.assertIsNone(self.sink.visible)

    def test_preflight_snapshot_change_never_stages_or_reads_media(self):
        count = 0

        def mutate(drive, identity):
            nonlocal count
            if identity == 'doc':
                count += 1
                if count == 2:
                    drive.files['doc']['version'] = '2'

        self.http.drive.on_metadata = mutate
        with self.assertRaises(DocumentAccessError):
            self.capture()
        self.assertIsNone(self.inspection)
        self.assertFalse(self.http.media)

    def test_legacy_get_document_keeps_real_content(self):
        self.assertEqual(self.client.get_document('doc').content, b'xxx')

    def test_large_stream_has_bounded_python_memory(self):
        self.http.size = 8 * 1024 * 1024
        tracemalloc.start()
        try:
            result = self.capture()
            _, peak = tracemalloc.get_traced_memory()
        finally:
            tracemalloc.stop()
        self.assertEqual(result.size_bytes, self.http.size)
        self.assertGreater(self.sink.writes, 100)
        self.assertLess(peak, 1024 * 1024, 'whole content was retained in Python memory')


if __name__ == '__main__':
    unittest.main()
