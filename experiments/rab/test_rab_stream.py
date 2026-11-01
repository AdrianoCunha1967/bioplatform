"""Native synthetic credential streaming: no provider connections or credentials."""
import datetime
import hashlib
import io
import tracemalloc
import threading
import unittest
from unittest.mock import patch
from urllib.parse import parse_qs, urlsplit

import requests
from google.oauth2.service_account import Credentials
from integrations.drive import DocumentAccessError, DocumentPolicy, DriveDocuments, OutputPolicy
import test_rab_transport as native
from test_rab_transport import SyntheticSigner, EMAIL, TOKEN, IAM, DRIVE, FULL


class NativeStreamTests(unittest.TestCase):
    # Reuse only synthetic native credential/provider setup; do not inherit tests.
    setUp = native.NativeRABTests.setUp
    response = native.NativeRABTests.response
    provider = native.NativeRABTests.provider
    make_transport = native.NativeRABTests.make_transport

    def stream(self, client, write, max_bytes=2):
        return client.stream_to('files/fixture', params={}, max_bytes=max_bytes, write=write)

    def test_native_auth_lookup_then_stream_and_exact_count(self):
        client = self.make_transport()
        self.addCleanup(client.close)
        chunks = []
        def write(chunk):
            self.assertEqual([call[1] for call in self.calls], [TOKEN, IAM, DRIVE])
            self.assertEqual(self.calls[-1][2]['x-allowed-locations'], '0x2')
            chunks.append(chunk)
            return len(chunk)
        with patch.object(requests.adapters.HTTPAdapter, 'send', autospec=True, side_effect=self.provider()):
            self.assertIsNone(self.stream(client, write))
        self.assertEqual(chunks, [b'ok'])
        self.assertTrue(all(response.raw.closed for response in self.responses))
        self.assertIsNone(self.credential.token)

    def test_denial_401_redirect_encoding_never_read_or_write(self):
        for kind in ('iam', '401', 'redirect', 'encoding'):
            with self.subTest(kind=kind):
                self.credential = Credentials(SyntheticSigner(), service_account_email=EMAIL, token_uri=TOKEN, scopes=[FULL])
                self.calls = []; self.responses = []
                client = self.make_transport()
                basic = self.provider(iam_status=403 if kind == 'iam' else 200)
                def provider(adapter, prepared, **kwargs):
                    response = basic(adapter, prepared, **kwargs)
                    if prepared.url == DRIVE:
                        if kind == '401': response.status_code = 401
                        elif kind == 'redirect': response.status_code = 307; response.headers['Location'] = 'https://untrusted.invalid/'
                        elif kind == 'encoding': response.headers['Content-Encoding'] = 'gzip'
                    return response
                writer = unittest.mock.Mock(return_value=2)
                try:
                    with patch.object(requests.adapters.HTTPAdapter, 'send', autospec=True, side_effect=provider):
                        with self.assertRaises(DocumentAccessError): self.stream(client, writer)
                    writer.assert_not_called()
                    self.assertEqual(self.responses[-1].raw.read_bytes, 0)
                    self.assertTrue(self.responses[-1].raw.closed)
                    self.assertEqual([x[1] for x in self.calls], [TOKEN, IAM] if kind == 'iam' else [TOKEN, IAM, DRIVE])
                finally: client.close()

    def test_writer_failure_short_count_and_interruption_close_response(self):
        for outcome in (None, True, 1, 3, RuntimeError('synthetic-private'), KeyboardInterrupt('synthetic-private')):
            with self.subTest(outcome=type(outcome).__name__):
                client = self.make_transport()
                def writer(chunk):
                    if isinstance(outcome, BaseException): raise outcome
                    return outcome
                try:
                    with patch.object(requests.adapters.HTTPAdapter, 'send', autospec=True, side_effect=self.provider()):
                        with self.assertRaises(KeyboardInterrupt if isinstance(outcome, KeyboardInterrupt) else DocumentAccessError) as caught:
                            self.stream(client, writer)
                    self.assertTrue(self.responses[-1].raw.closed)
                    self.assertFalse(client._inflight)
                    if not isinstance(outcome, KeyboardInterrupt):
                        self.assertNotIn('synthetic-private', str(caught.exception))
                        self.assertIsNone(caught.exception.__context__)
                finally: client.close()

    def test_reentrant_get_stream_and_close_are_denied_inside_writer(self):
        client = self.make_transport(); self.addCleanup(client.close)
        def writer(chunk):
            for call in (lambda: client.get('files/fixture', params={}, max_bytes=2),
                         lambda: self.stream(client, len), client.close):
                with self.assertRaises(DocumentAccessError): call()
            return len(chunk)
        with patch.object(requests.adapters.HTTPAdapter, 'send', autospec=True, side_effect=self.provider()):
            self.stream(client, writer)
        self.assertEqual([x[1] for x in self.calls], [TOKEN, IAM, DRIVE])

    def test_writer_session_identity_policy_boundary_header_changes_fail_before_next_read(self):
        for kind in ('identity', 'policy', 'trust_env', 'boundary', 'header', 'boundary_and_header'):
            with self.subTest(kind=kind):
                client = self.make_transport()
                def writer(chunk):
                    if kind == 'identity': client._session.credentials = self.credential
                    elif kind == 'policy': client._bound_auth_request._policy = None
                    elif kind == 'trust_env': client._session.trust_env = True
                    elif kind == 'boundary':
                        manager = client._bound_credential._rab_manager
                        manager._data = manager._data._replace(expiry=datetime.datetime(2000, 1, 1))
                    elif kind == 'boundary_and_header':
                        manager = client._bound_credential._rab_manager
                        manager._data = manager._data._replace(encoded_locations='0x4')
                        self.responses[-1].request.headers['x-allowed-locations'] = '0x4'
                    else: self.responses[-1].request.headers.pop('x-allowed-locations')
                    return len(chunk)
                try:
                    with patch.object(requests.adapters.HTTPAdapter, 'send', autospec=True, side_effect=self.provider()):
                        with self.assertRaises(DocumentAccessError): self.stream(client, writer)
                    self.assertTrue(self.responses[-1].raw.closed)
                    self.assertEqual(self.responses[-1].raw.read_bytes, 2)
                finally: client.close()

    def test_invalid_input_and_closed_client_never_authenticate(self):
        client = self.make_transport()
        with patch.object(requests.adapters.HTTPAdapter, 'send', autospec=True, side_effect=self.provider()):
            for args in (dict(write=None), dict(write=len, max_bytes=True), dict(write=len, path='https://untrusted.invalid/')):
                arguments = dict(path='files/fixture', params={}, max_bytes=2); arguments.update(args)
                with self.assertRaises(DocumentAccessError): client.stream_to(**arguments)
            client.close()
            with self.assertRaises(DocumentAccessError): self.stream(client, len)
        self.assertEqual(self.calls, [])

    def test_missing_header_and_stale_boundary_block_drive(self):
        import session_adapter
        original_apply = Credentials.apply
        original_send = session_adapter._DataSession.send
        def no_header(credential, headers, token=None):
            original_apply(credential, headers, token)
            headers.pop('x-allowed-locations', None)
        def stale(session, prepared, **kwargs):
            manager = session.credentials._rab_manager
            manager._data = manager._data._replace(expiry=datetime.datetime(2000, 1, 1))
            return original_send(session, prepared, **kwargs)
        for owner, name, implementation in ((Credentials, 'apply', no_header), (session_adapter._DataSession, 'send', stale)):
            with self.subTest(kind=name):
                self.calls = []; self.responses = []
                client = self.make_transport()
                writer = unittest.mock.Mock(return_value=2)
                try:
                    with patch.object(owner, name, implementation), patch.object(requests.adapters.HTTPAdapter, 'send', autospec=True, side_effect=self.provider()):
                        with self.assertRaises(DocumentAccessError): self.stream(client, writer)
                    writer.assert_not_called()
                    self.assertEqual([x[1] for x in self.calls], [TOKEN, IAM])
                finally: client.close()

    def test_stream_regional_deadline_after_delayed_wakeup(self):
        for ready_at in (10.2, 10.3, 10.4):
            with self.subTest(ready_at=ready_at):
                client = self.make_transport(); clock = [10.0]; admitted = []
                def sleep(_): clock[0] = ready_at
                def request(method, url, **kwargs):
                    admitted.append(clock[0])
                    return self.response(requests.Request(method, url).prepare(), 200, b'ok')
                try:
                    with patch.object(Credentials, 'before_request', return_value=None), patch('session_adapter.time.monotonic', side_effect=lambda: clock[0]), patch('session_adapter.time.sleep', side_effect=sleep), patch('session_adapter._boundary_ready', side_effect=lambda _, headers=None: clock[0] >= ready_at), patch.object(client._session, 'request', side_effect=request):
                        if ready_at >= 10.3:
                            with self.assertRaises(DocumentAccessError): self.stream(client, len)
                            self.assertEqual(admitted, [])
                        else:
                            self.stream(client, len)
                            self.assertEqual(admitted, [10.2])
                finally: client.close()

    def test_read_errors_invalid_chunks_and_eof_state_change_close_response(self):
        for kind in ('error', 'interrupt', 'type', 'oversized', 'eof_mutation'):
            with self.subTest(kind=kind):
                client = self.make_transport(); basic = self.provider(); writes = []
                def provider(adapter, prepared, **kwargs):
                    response = basic(adapter, prepared, **kwargs)
                    if prepared.url == DRIVE:
                        def read(n):
                            if kind == 'error': raise RuntimeError('synthetic-private')
                            if kind == 'interrupt': raise KeyboardInterrupt('synthetic-private')
                            if kind == 'type': return bytearray(b'ok')
                            if kind == 'oversized': return b'x' * (n + 1)
                            client._session.trust_env = True
                            return b''
                        response.raw.read = read
                    return response
                def writer(chunk): writes.append(chunk); return len(chunk)
                try:
                    with patch.object(requests.adapters.HTTPAdapter, 'send', autospec=True, side_effect=provider):
                        with self.assertRaises(KeyboardInterrupt if kind == 'interrupt' else DocumentAccessError): self.stream(client, writer)
                    self.assertEqual(writes, [])
                    self.assertTrue(self.responses[-1].raw.closed)
                    self.assertFalse(client._inflight)
                finally: client.close()

    def test_cancellation_with_close_failure_remains_visible_to_lifecycle(self):
        client = self.make_transport(); basic = self.provider()
        def provider(adapter, prepared, **kwargs):
            response = basic(adapter, prepared, **kwargs)
            if prepared.url == DRIVE:
                response.close = lambda: (_ for _ in ()).throw(RuntimeError('synthetic-private'))
            return response
        def writer(_): raise KeyboardInterrupt('synthetic-interruption')
        try:
            with patch.object(requests.adapters.HTTPAdapter, 'send', autospec=True, side_effect=provider):
                with self.assertRaises(KeyboardInterrupt): self.stream(client, writer)
            with self.assertRaises(DocumentAccessError): client.close()
        finally:
            for response in self.responses: response.raw.close()

    def test_generated_stream_is_bounded_and_enforces_extra_byte_probe(self):
        class Generated(io.BytesIO):
            def __init__(self, size):
                super().__init__(); self.remaining = size; self.reads = []
            def read(self, n=-1):
                if not 1 <= n <= 65536: raise AssertionError('unbounded read')
                self.reads.append(n)
                count = min(n, self.remaining); self.remaining -= count
                return b'x' * count
        for size, limit in ((0, 1), (65536, 65536), (65537, 65536), (8 * 1024 * 1024, 8 * 1024 * 1024)):
            with self.subTest(size=size):
                client = self.make_transport(); basic = self.provider(); raw = Generated(size)
                digest = hashlib.sha256(); count = 0
                def provider(adapter, prepared, **kwargs):
                    response = basic(adapter, prepared, **kwargs)
                    if prepared.url == DRIVE: response.raw = raw
                    return response
                def write(chunk):
                    nonlocal count
                    self.assertLessEqual(len(chunk), 65536)
                    count += len(chunk); digest.update(chunk)
                    return len(chunk)
                try:
                    with patch.object(requests.adapters.HTTPAdapter, 'send', autospec=True, side_effect=provider):
                        tracemalloc.start()
                        try:
                            if size > limit:
                                with self.assertRaises(DocumentAccessError): self.stream(client, write, limit)
                            else: self.stream(client, write, limit)
                            _, peak = tracemalloc.get_traced_memory()
                        finally: tracemalloc.stop()
                    self.assertLess(peak, 1024 * 1024)
                    self.assertEqual(count, min(size, limit))
                    self.assertEqual(raw.reads[-1], 1 if size >= limit else 2)
                    self.assertTrue(raw.closed)
                    if size <= limit:
                        expected = hashlib.sha256()
                        for offset in range(0, size, 65536): expected.update(b'x' * min(65536, size-offset))
                        self.assertEqual(digest.hexdigest(), expected.hexdigest())
                finally: client.close()

    def test_capture_to_sink_native_transport_revalidates_before_commit(self):
        from tests.document_access.test_documents import FakeDrive, NOW
        from tests.document_access.test_stream_capture import FileTransaction
        for revoke in (False, True):
            with self.subTest(revoke=revoke):
                client = self.make_transport(); basic = self.provider(); fake = FakeDrive(); fake.error = DocumentAccessError
                sink = FileTransaction(); self.addCleanup(sink.file.close)
                def provider(adapter, prepared, **kwargs):
                    if prepared.url in (TOKEN, IAM): return basic(adapter, prepared, **kwargs)
                    self.calls.append((prepared.method, prepared.url, dict(prepared.headers)))
                    self.assertEqual(prepared.headers['x-allowed-locations'], '0x2')
                    parsed = urlsplit(prepared.url)
                    self.assertEqual((parsed.scheme, parsed.netloc), ('https', 'www.googleapis.com'))
                    params = {k: v[0] for k, v in parse_qs(parsed.query).items()}
                    body = fake.get(parsed.path.removeprefix('/drive/v3/'), params=params, max_bytes=1048576)
                    response = self.response(prepared, 200, body)
                    return response
                if revoke: sink.before_write = lambda: fake.files['doc'].update(version='2')
                policy = DocumentPolicy(tenant_id='tenant-a', company_id='company-a', project_id='project-a', access_policy_id='policy-a', root_ids=frozenset({'root'}), shared_drive_ids=frozenset(), output_policy=OutputPolicy(frozenset()))
                documents = DriveDocuments(policy, client, clock=lambda: NOW)
                try:
                    with patch.object(requests.adapters.HTTPAdapter, 'send', autospec=True, side_effect=provider):
                        if revoke:
                            with self.assertRaises(DocumentAccessError): documents.capture_to_sink('doc', lambda _: sink)
                            self.assertTrue(sink.aborted); self.assertIsNone(sink.visible)
                        else:
                            capture = documents.capture_to_sink('doc', lambda _: sink)
                            self.assertEqual(capture.size_bytes, len(fake.body))
                            self.assertEqual(capture.reference.sha256, hashlib.sha256(fake.body).hexdigest())
                            self.assertFalse(hasattr(capture, 'content'))
                            self.assertIs(sink.visible, capture)
                    self.assertTrue(all(response.raw.closed for response in self.responses))
                finally: client.close()

    def test_concurrent_get_waits_for_stream_writer_and_response_cleanup(self):
        client = self.make_transport(); self.addCleanup(client.close)
        entered = threading.Event(); release = threading.Event(); waiting = threading.Event(); done = threading.Event()
        failures = []; result = []
        def writer(chunk):
            entered.set()
            if not release.wait(2): raise AssertionError('writer was not released')
            return len(chunk)
        def stream():
            try: self.stream(client, writer)
            except BaseException as exc: failures.append(exc)
        def get():
            waiting.set()
            try: result.append(client.get('files/fixture', params={}, max_bytes=2))
            except BaseException as exc: failures.append(exc)
            finally: done.set()
        with patch.object(requests.adapters.HTTPAdapter, 'send', autospec=True, side_effect=self.provider()):
            first = threading.Thread(target=stream); second = threading.Thread(target=get)
            first.start()
            try:
                self.assertTrue(entered.wait(1)); second.start()
                self.assertTrue(waiting.wait(1)); self.assertFalse(done.wait(0.03))
                self.assertEqual(sum(x[1] == DRIVE for x in self.calls), 1)
            finally:
                release.set(); first.join(2)
                if second.ident is not None: second.join(2)
        self.assertFalse(first.is_alive()); self.assertFalse(second.is_alive())
        self.assertEqual(failures, []); self.assertEqual(result, [b'ok'])
        self.assertTrue(all(response.raw.closed for response in self.responses))

    def test_stream_lookup_timeout_and_worker_close_preserve_original_lifecycle(self):
        from session_adapter import RegionalPolicy, create_isolated_transport
        entered = threading.Event(); release = threading.Event(); basic = self.provider()
        def provider(adapter, prepared, **kwargs):
            if prepared.url == IAM:
                entered.set(); release.wait(2)
            return basic(adapter, prepared, **kwargs)
        client = create_isolated_transport(self.credential, timeout=0.15, regional_policy=RegionalPolicy(EMAIL, lookup_wait=0.1))
        try:
            with patch.object(requests.adapters.HTTPAdapter, 'send', autospec=True, side_effect=provider):
                with self.assertRaises(DocumentAccessError): self.stream(client, len)
                self.assertTrue(entered.is_set())
                # Replacing this mutable callback reference must not lose the original worker.
                client._bound_auth_request._policy = None
                with self.assertRaises(DocumentAccessError): client.close()
                with self.assertRaises(DocumentAccessError): self.stream(client, len)
        finally:
            release.set()
            worker = client._bound_credential._rab_manager.refresh_manager._worker
            if worker is not None: worker.join(2)
        self.assertFalse(worker.is_alive())
        self.assertFalse(any(x[1] == DRIVE for x in self.calls))


if __name__ == '__main__': unittest.main(verbosity=2)
