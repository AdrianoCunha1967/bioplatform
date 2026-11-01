#!/usr/bin/env python3
"""Provider-boundary tests: fake HTTP, real M06 and real pinned Google Auth."""
import io
import copy
import base64
import hashlib
import http.client
import json
import logging
import os
import pathlib
import socket
import sys
import tempfile
import threading
import traceback
import unittest
from email.message import Message
from types import SimpleNamespace
from unittest.mock import patch
from urllib.parse import parse_qs, urlsplit

HERE = pathlib.Path(__file__).resolve().parent
MASTER = HERE.parents[1]
sys.path[:0] = [str(HERE), str(MASTER)]

import requests
import urllib3.connection
from google.auth.transport.requests import AuthorizedSession
from google.auth.crypt import Signer
from google.oauth2.service_account import Credentials as ServiceAccountCredentials
from integrations.drive import DocumentAccessError, DocumentPolicy, DriveDocuments, OutputPolicy
from synthetic_credentials import SyntheticCredentials


class SyntheticResponse(requests.Response):
    def __init__(self, status, url, body=b'', headers=None):
        super().__init__()
        self.status_code = status
        self.url = url
        self.raw = io.BytesIO(body)
        self.headers.update(headers or {})
        self.was_closed = False

    def close(self):
        self.was_closed = True
        super().close()


class CountedRaw(io.BytesIO):
    def __init__(self, data):
        super().__init__(data)
        self.total_read = 0
    def read(self, count=-1):
        data = super().read(count)
        self.total_read += len(data)
        return data


class SessionAdapterTests(unittest.TestCase):
    def setUp(self):
        connect = patch.object(socket.socket, 'connect', side_effect=AssertionError('network forbidden'))
        self.addCleanup(connect.stop)
        connect.start()
        self.responses = []
        self.credential = SyntheticCredentials()
        from session_adapter import create_isolated_transport
        self.client = create_isolated_transport(self.credential, timeout=7)
        self.session = self.client._session
        self.expected_cleanup_failure = False
        def cleanup_client():
            try:self.client.close()
            except DocumentAccessError:
                if not self.expected_cleanup_failure:raise
        self.addCleanup(cleanup_client)
        self.addCleanup(lambda: [r.close() for r in self.responses if not r.was_closed])

    def adapter(self):
        return self.client

    def response(self, status, url, body=b'', headers=None):
        result = SyntheticResponse(status, url, body, headers)
        self.responses.append(result)
        return result

    def test_untrusted_session_and_invalid_timeouts_fail_on_construction(self):
        from session_adapter import AuthorizedDriveTransport, create_isolated_transport
        inherited = AuthorizedSession(SyntheticCredentials())
        self.addCleanup(inherited.close)
        direct = AuthorizedSession(SyntheticCredentials()); direct.trust_env = False
        self.addCleanup(direct.close)
        for bad_session, timeout in [(None, 7), (requests.Session(), 7), (inherited, 7), (direct, 7)]:
            with self.subTest(timeout=timeout, session=type(bad_session).__name__):
                with self.assertRaises(DocumentAccessError):
                    AuthorizedDriveTransport(bad_session, timeout=timeout)
        for timeout in (True,0,61,float('nan')):
            with self.subTest(timeout=timeout):
                with self.assertRaises(DocumentAccessError):
                    create_isolated_transport(SyntheticCredentials(),timeout=timeout)

    def test_direct_construction_requires_cookie_and_401_guards(self):
        from session_adapter import _AuthSession, _DataSession, _TokenRequest, AuthorizedDriveTransport
        auth = _AuthSession(); auth.trust_env = False
        data = _DataSession(SyntheticCredentials(),auth_request=_TokenRequest(auth,7));data.trust_env=False
        try:
            with self.assertRaises(DocumentAccessError):
                AuthorizedDriveTransport(data,timeout=7)
        finally:
            data.close();auth.close()

    def test_factory_session_cannot_have_two_wrappers(self):
        import session_adapter
        for kwargs in ({}, {'_factory_token':getattr(session_adapter,'_FACTORY_KEY',None)}):
            try:
                session_adapter.AuthorizedDriveTransport(self.session,timeout=7,**kwargs)
            except Exception as exc:
                self.assertIsInstance(exc,DocumentAccessError)
            else:
                self.fail('factory session accepted a second wrapper')

    def test_rejected_google_token_is_refreshed_and_the_m06_read_succeeds(self):
        calls = []

        def provider(_session, method, url, **kwargs):
            calls.append((method, kwargs['headers'].get('authorization'), url, kwargs))
            if len(calls) == 1:
                return self.response(401, url)
            return self.response(200, url, b'content')

        with patch.object(requests.sessions.Session, 'request', autospec=True, side_effect=provider):
            data = self.adapter().get('files/example', params={'alt':'media'}, max_bytes=7)

        self.assertEqual(data, b'content')
        self.assertEqual(self.credential.refresh_count, 2)
        self.assertEqual([x[1] for x in calls], ['Bearer first-readonly-token','Bearer second-readonly-token'])
        self.assertTrue(all(x[0] == 'GET' and x[3]['allow_redirects'] is False and x[3]['stream'] is True for x in calls))
        self.assertTrue(all(x[3]['timeout'] == 7 and x[3]['headers']['Accept-Encoding'] == 'identity' for x in calls))
        self.assertTrue(self.responses[-1].was_closed)

    def test_factory_closes_first_streamed_401_before_the_retry(self):
        from session_adapter import create_isolated_transport
        credential = SyntheticCredentials()
        seen = []
        def fake_send(_adapter, prepared, **kwargs):
            if self.responses:
                seen.append(self.responses[0].was_closed)
            response = self.response(401 if not self.responses else 200, prepared.url, b'body')
            response.request = prepared
            return response
        client = create_isolated_transport(credential, timeout=7)
        try:
            with patch.object(requests.adapters.HTTPAdapter, 'send', autospec=True, side_effect=fake_send):
                self.assertEqual(client.get('files/example', params={}, max_bytes=4), b'body')
            self.assertEqual(seen, [True])
            self.assertTrue(all(r.was_closed for r in self.responses))
        finally:
            client.close()

    def test_factory_uses_an_independent_credential_object_for_refresh(self):
        from session_adapter import create_isolated_transport
        original = SyntheticCredentials()
        calls = []
        def fake_send(_adapter, prepared, **kwargs):
            calls.append(prepared.headers.get('Authorization'))
            response=self.response(401 if len(calls)==1 else 200, prepared.url, b'ok')
            response.request=prepared
            return response
        client=create_isolated_transport(original,timeout=7)
        try:
            with patch.object(requests.adapters.HTTPAdapter,'send',autospec=True,side_effect=fake_send):
                self.assertEqual(client.get('files/example',params={},max_bytes=2),b'ok')
            self.assertEqual(original.token, 'old-synthetic-token')
            self.assertEqual(calls, ['Bearer first-readonly-token','Bearer second-readonly-token'])
            self.assertNotIn('Bearer old-synthetic-token',calls)
        finally:
            client.close()

    def test_factory_rejects_shared_or_wrong_scope_credential(self):
        from session_adapter import create_isolated_transport
        class Shared(SyntheticCredentials):
            def with_scopes(self, scopes): return self
        class WrongScope(SyntheticCredentials):
            @property
            def scopes(self): return ['https://example.invalid/other']
        for credential in (Shared(), WrongScope()):
            with self.subTest(credential=type(credential).__name__):
                with self.assertRaises(DocumentAccessError):
                    create_isolated_transport(credential, timeout=7)

    def test_factory_narrows_scope_without_changing_the_broker_credential(self):
        from session_adapter import create_isolated_transport
        class Narrowable(SyntheticCredentials):
            def __init__(self):
                super().__init__();self._scope=['https://www.googleapis.com/auth/drive']
            @property
            def scopes(self):return self._scope
            def with_scopes(self, scopes):
                clone=copy.copy(self);clone._scope=list(scopes);clone.token=None;return clone
        original=Narrowable()
        client=create_isolated_transport(original,timeout=7)
        try:
            self.assertEqual(original.scopes,['https://www.googleapis.com/auth/drive'])
            self.assertEqual(original.token,'old-synthetic-token')
            self.assertIsNot(client._session.credentials,original)
            self.assertEqual(client._session.credentials.scopes,['https://www.googleapis.com/auth/drive.readonly'])
            self.assertIsNone(client._session.credentials.token)
        finally:client.close()

    def test_factory_rejects_clone_that_retains_an_existing_token(self):
        from session_adapter import create_isolated_transport
        class CachedClone(SyntheticCredentials):
            def __init__(self):
                super().__init__();self._scope=['https://www.googleapis.com/auth/drive']
            @property
            def scopes(self):return self._scope
            def with_scopes(self,scopes):
                clone=copy.copy(self);clone._scope=list(scopes);return clone
        with self.assertRaises(DocumentAccessError):
            create_isolated_transport(CachedClone(),timeout=7)

    def test_factory_rejects_clone_that_remains_broad(self):
        from session_adapter import create_isolated_transport
        class BroadClone(SyntheticCredentials):
            def with_scopes(self,scopes):
                clone=super().with_scopes(scopes)
                clone._test_scopes=['https://www.googleapis.com/auth/drive']
                return clone
        with self.assertRaises(DocumentAccessError):
            create_isolated_transport(BroadClone(),timeout=7)

    def test_service_account_clone_creates_readonly_assertion_without_cached_token(self):
        class SyntheticSigner(Signer):
            @property
            def key_id(self):return 'fixture-key'
            def sign(self,message):return b'fixture-signature'
        original=ServiceAccountCredentials(SyntheticSigner(),
            service_account_email='fixture@fixture-project.iam.gserviceaccount.com',
            token_uri='https://oauth2.googleapis.com/token',
            scopes=['https://www.googleapis.com/auth/drive'])
        original.token='fixture-broad-token'
        clone=original.with_scopes(['https://www.googleapis.com/auth/drive.readonly'])
        self.assertIsNone(clone.token)
        self.assertEqual(original.token,'fixture-broad-token')
        assertion=clone._make_authorization_grant_assertion()
        encoded=assertion.split(b'.')[1]
        claims=json.loads(base64.urlsafe_b64decode(encoded+b'='*(-len(encoded)%4)))
        self.assertEqual(claims['scope'],'https://www.googleapis.com/auth/drive.readonly')

    def test_factory_blocks_unqualified_regional_policy_for_service_account(self):
        from session_adapter import create_isolated_transport
        class SyntheticSigner(Signer):
            @property
            def key_id(self): return 'synthetic-key-id'
            def sign(self, message): return b'synthetic-signature'
        credential=ServiceAccountCredentials(SyntheticSigner(),
            service_account_email='synthetic@example.invalid',
            token_uri='https://oauth2.googleapis.com/token',
            scopes=['https://www.googleapis.com/auth/drive'])
        with self.assertRaises(DocumentAccessError):
            create_isolated_transport(credential,timeout=7)
        self.assertIsNone(credential.token)

    def test_cookies_from_401_do_not_reappear_on_the_retry(self):
        from session_adapter import create_isolated_transport
        calls=[]
        def fake_send(_adapter, prepared, **kwargs):
            calls.append(prepared.headers.get('Cookie'))
            response=self.response(401 if len(calls)==1 else 200, prepared.url, b'ok')
            response.request=prepared
            if len(calls)==1:
                msg=Message();msg.add_header('Set-Cookie','synthetic_cookie=value; Path=/')
                response.raw._original_response=SimpleNamespace(msg=msg)
            return response
        client=create_isolated_transport(SyntheticCredentials(),timeout=7)
        try:
            with patch.object(requests.adapters.HTTPAdapter,'send',autospec=True,side_effect=fake_send):
                self.assertEqual(client.get('files/example',params={},max_bytes=2),b'ok')
            self.assertEqual(calls,[None,None])
        finally:
            client.close()

    def test_response_is_closed_when_soft_guard_clock_expires_after_headers(self):
        import google.auth.transport.requests as google_requests
        from session_adapter import create_isolated_transport
        client=create_isolated_transport(SyntheticCredentials(),timeout=1)
        def fake_send(_adapter, prepared, **kwargs):
            response=self.response(200,prepared.url,b'ok');response.request=prepared
            return response
        try:
            with patch.object(requests.adapters.HTTPAdapter,'send',autospec=True,side_effect=fake_send):
                with patch.object(google_requests.time,'time',side_effect=[100,100,100,102]+[102]*30):
                    try:
                        data=client.get('files/example',params={},max_bytes=2)
                    except DocumentAccessError:
                        self.fail('o guard suave perdeu a resposta antes de poder fechá-la')
            self.assertEqual(data,b'ok')
            self.assertTrue(self.responses[-1].was_closed)
        finally:
            client.close()

    def test_sanitized_failure_does_not_retain_provider_exception(self):
        from session_adapter import create_isolated_transport
        client=create_isolated_transport(SyntheticCredentials(),timeout=7)
        try:
            with patch.object(requests.adapters.HTTPAdapter,'send',autospec=True,side_effect=RuntimeError('synthetic-sensitive-provider-error')):
                with self.assertRaises(DocumentAccessError) as caught:
                    client.get('files/example',params={},max_bytes=2)
            self.assertNotIn('synthetic-sensitive-provider-error',str(caught.exception))
            self.assertIsNone(caught.exception.__context__)
        finally:
            client.close()

    def test_large_redirect_bodies_are_not_read_for_data_or_token_requests(self):
        from session_adapter import create_isolated_transport
        class RefreshAt(SyntheticCredentials):
            def __init__(self): super().__init__(token=None)
            def refresh(self, request):
                response = request('https://oauth2.googleapis.com/token', method='POST', body=b'assertion=synthetic')
                if response.status != 200: raise RuntimeError('synthetic token denied')
                self.token = 'new-synthetic-token'
        observations = []
        def fake_send(_adapter, prepared, **kwargs):
            response = self.response(307, prepared.url, b'', {'Location':'https://untrusted.invalid/'})
            response.raw = CountedRaw(b'x'*200_000)
            response.request = prepared
            observations.append(response.raw)
            return response
        for credential in (SyntheticCredentials(), RefreshAt()):
            client = create_isolated_transport(credential, timeout=7)
            try:
                with patch.object(requests.adapters.HTTPAdapter, 'send', autospec=True, side_effect=fake_send):
                    with self.assertRaises(DocumentAccessError):
                        client.get('files/example', params={}, max_bytes=2)
            finally:
                client.close()
        self.assertEqual([x.total_read for x in observations], [0,0])

    def test_token_response_is_bounded_before_the_oauth_client_can_parse_it(self):
        from session_adapter import create_isolated_transport
        class Refresh(SyntheticCredentials):
            def __init__(self): super().__init__(token=None)
            def refresh(self, request):
                request('https://oauth2.googleapis.com/token', method='POST', body=b'assertion=synthetic')
                self.token='new-synthetic-token'
        observations=[]
        def fake_send(_adapter,prepared,**kwargs):
            response=self.response(200,prepared.url,b'')
            response.raw=CountedRaw(b'x'*200_000);response.request=prepared
            observations.append(response.raw)
            return response
        client=create_isolated_transport(Refresh(),timeout=7)
        try:
            with patch.object(requests.adapters.HTTPAdapter,'send',autospec=True,side_effect=fake_send):
                with self.assertRaises(DocumentAccessError):
                    client.get('files/example',params={},max_bytes=2)
            self.assertEqual([x.total_read for x in observations],[65537])
            self.assertTrue(self.responses[-1].was_closed)
        finally:
            client.close()

    def test_oauth_assertion_is_not_emitted_to_google_debug_logs(self):
        from session_adapter import create_isolated_transport
        class Refresh(SyntheticCredentials):
            def __init__(self): super().__init__(token=None)
            def refresh(self, request):
                reply=request('https://oauth2.googleapis.com/token', method='POST',
                              body=b'assertion=synthetic-sensitive-assertion',
                              headers={'Content-Type':'application/x-www-form-urlencoded'})
                if reply.status != 200: raise RuntimeError('synthetic token denied')
                self.token=json.loads(reply.data)['access_token']
        records=[]
        class Sink(logging.Handler):
            def emit(self, record): records.append(record.__dict__.copy())
        logger=logging.getLogger('google.auth.transport.requests')
        handler=Sink(); old_level=logger.level
        logger.addHandler(handler); logger.setLevel(logging.DEBUG)
        def fake_send(_adapter, prepared, **kwargs):
            body=b'{"access_token":"new-synthetic-token"}' if prepared.url.endswith('/token') else b'ok'
            response=self.response(200,prepared.url,body); response.request=prepared
            return response
        client=create_isolated_transport(Refresh(),timeout=7)
        try:
            with patch.object(requests.adapters.HTTPAdapter, 'send', autospec=True, side_effect=fake_send):
                self.assertEqual(client.get('files/example',params={},max_bytes=2),b'ok')
        finally:
            client.close();logger.removeHandler(handler);logger.setLevel(old_level)
        self.assertNotIn('synthetic-sensitive-assertion',str(records))

    def test_invalid_resources_and_limits_never_reach_the_session(self):
        calls = []
        def provider(*args, **kwargs):
            calls.append(1)
            raise AssertionError('unsupported request reached provider')
        bad = [
            ('https://other.invalid/files/x', {}, 1), ('../files/x', {}, 1),
            ('files/x?token=bad', {}, 1), ('files/x/permissions/extra', {}, 1),
            ('files/x', {'alt': 1}, 1), ('files/x', {'alt': 'x'*8193}, 1),
            ('files/x', {}, True), ('files/x', {}, 0), ('files/x', {}, 64*1024*1024+1),
        ]
        with patch.object(requests.sessions.Session, 'request', autospec=True, side_effect=provider):
            for path, params, limit in bad:
                with self.subTest(path=path, limit=limit):
                    with self.assertRaises(DocumentAccessError):
                        self.adapter().get(path, params=params, max_bytes=limit)
        self.assertEqual(calls, [])

    def test_environment_inheritance_enabled_after_construction_blocks_requests(self):
        client = self.adapter()
        self.session.trust_env = True
        calls = []
        def provider(*args, **kwargs):
            calls.append(1)
            raise AssertionError('unsafe session reached provider')
        with patch.object(requests.sessions.Session, 'request', autospec=True, side_effect=provider):
            with self.assertRaises(DocumentAccessError):
                client.get('files/example', params={}, max_bytes=5)
        self.assertEqual(calls, [])

    def test_tls_keylog_and_wire_debug_are_rejected_before_io(self):
        from session_adapter import create_isolated_transport
        cases=[(http.client.HTTPConnection,'debuglevel',1),
               (urllib3.connection.HTTPConnection,'debuglevel',1),
               (urllib3.connection.HTTPSConnection,'debuglevel',1)]
        with tempfile.TemporaryDirectory() as tmp:
            keylog=str(pathlib.Path(tmp)/'fixture-keys')
            with patch.dict(os.environ,{'SSLKEYLOGFILE':keylog}), \
                 patch.object(requests.adapters.HTTPAdapter,'send',autospec=True,side_effect=AssertionError('network')) as send:
                with self.assertRaises(DocumentAccessError):create_isolated_transport(SyntheticCredentials(),timeout=7)
                with self.assertRaises(DocumentAccessError):self.adapter().get('files/example',params={},max_bytes=2)
                send.assert_not_called()
            self.assertFalse(pathlib.Path(keylog).exists())
        for owner,name,value in cases:
            with self.subTest(owner=str(owner)):
                with patch.object(owner,name,value), \
                     patch.object(requests.adapters.HTTPAdapter,'send',autospec=True,side_effect=AssertionError('network')) as send:
                    with self.assertRaises(DocumentAccessError):create_isolated_transport(SyntheticCredentials(),timeout=7)
                    with self.assertRaises(DocumentAccessError):self.adapter().get('files/example',params={},max_bytes=2)
                    send.assert_not_called()

    def test_factory_checks_unsafe_environment_before_copying_credential(self):
        from session_adapter import create_isolated_transport
        class CountCopies(SyntheticCredentials):
            calls=0
            def with_scopes(self,scopes):
                self.calls+=1
                return super().with_scopes(scopes)
        credential=CountCopies()
        with patch.dict(os.environ,{'SSLKEYLOGFILE':'fixture'}):
            with self.assertRaises(DocumentAccessError):create_isolated_transport(credential,timeout=7)
        self.assertEqual(credential.calls,0)

    def test_environment_change_during_oauth_blocks_the_following_drive_send(self):
        from session_adapter import create_isolated_transport
        class RefreshAt(SyntheticCredentials):
            def __init__(self):super().__init__(token=None)
            def refresh(self,request):
                reply=request('https://oauth2.googleapis.com/token',method='POST',body=b'assertion=fixture')
                self.token=json.loads(reply.data)['access_token']
        calls=[]
        def provider(_adapter,prepared,**kwargs):
            calls.append(prepared.url)
            if prepared.url.endswith('/token'):
                os.environ['SSLKEYLOGFILE']='fixture-changed-after-check'
                body=b'{"access_token":"fixture-token"}'
            else:body=b'ok'
            response=self.response(200,prepared.url,body);response.request=prepared;return response
        with patch.dict(os.environ,{},clear=True):
            client=create_isolated_transport(RefreshAt(),timeout=7)
            try:
                with patch.object(requests.adapters.HTTPAdapter,'send',autospec=True,side_effect=provider):
                    with self.assertRaises(DocumentAccessError):client.get('files/example',params={},max_bytes=2)
            finally:client.close()
        self.assertEqual(calls,['https://oauth2.googleapis.com/token'])

    def test_oauth_response_with_broader_scope_never_reaches_drive(self):
        from session_adapter import create_isolated_transport
        calls=[]
        class RefreshAt(SyntheticCredentials):
            def __init__(self):super().__init__(token=None)
            def refresh(self,request):
                reply=request('https://oauth2.googleapis.com/token',method='POST',body=b'assertion=fixture')
                self.token=json.loads(reply.data)['access_token']
        def provider(_adapter,prepared,**kwargs):
            calls.append(prepared.url)
            body=b'{"access_token":"fixture-token","scope":"https://www.googleapis.com/auth/drive"}'
            response=self.response(200,prepared.url,body);response.request=prepared;return response
        client=create_isolated_transport(RefreshAt(),timeout=7)
        try:
            with patch.object(requests.adapters.HTTPAdapter,'send',autospec=True,side_effect=provider):
                with self.assertRaises(DocumentAccessError):client.get('files/example',params={},max_bytes=2)
        finally:client.close()
        self.assertEqual(calls,['https://oauth2.googleapis.com/token'])

    def test_oauth_response_accepts_readonly_and_rejects_duplicate_scope(self):
        from session_adapter import create_isolated_transport
        class RefreshAt(SyntheticCredentials):
            def __init__(self):super().__init__(token=None)
            def refresh(self,request):
                reply=request('https://oauth2.googleapis.com/token',method='POST',body=b'assertion=fixture')
                self.token=json.loads(reply.data)['access_token']
        bodies=[(b'{"access_token":"fixture","scope":"https://www.googleapis.com/auth/drive.readonly"}',True),
                (b'{"access_token":"fixture","scope":"https://www.googleapis.com/auth/drive.readonly","scope":"https://www.googleapis.com/auth/drive"}',False)]
        for oauth_body,accepted in bodies:
            with self.subTest(accepted=accepted):
                calls=[]
                def provider(_adapter,prepared,**kwargs):
                    calls.append(prepared.url)
                    body=oauth_body if prepared.url.endswith('/token') else b'ok'
                    response=self.response(200,prepared.url,body);response.request=prepared;return response
                client=create_isolated_transport(RefreshAt(),timeout=7)
                try:
                    with patch.object(requests.adapters.HTTPAdapter,'send',autospec=True,side_effect=provider):
                        if accepted:self.assertEqual(client.get('files/example',params={},max_bytes=2),b'ok')
                        else:
                            with self.assertRaises(DocumentAccessError):client.get('files/example',params={},max_bytes=2)
                finally:client.close()
                self.assertEqual(len(calls),2 if accepted else 1)

    def test_replacing_the_bound_credential_blocks_the_next_request(self):
        client=self.adapter();self.session.credentials=SyntheticCredentials()
        calls=[]
        def provider(*args,**kwargs):
            calls.append(1);raise AssertionError('unexpected provider access')
        with patch.object(requests.sessions.Session,'request',autospec=True,side_effect=provider):
            with self.assertRaises(DocumentAccessError):
                client.get('files/example',params={},max_bytes=5)
        self.assertEqual(calls,[])

    def test_owned_factory_ignores_environment_for_both_oauth_and_data(self):
        try:
            from session_adapter import create_isolated_transport
        except ImportError:
            self.fail('factory isolada de autenticação ainda não implementada')

        class TokenRoundTrip(SyntheticCredentials):
            def __init__(self):
                super().__init__(token=None)
            def refresh(self, request):
                reply = request('https://oauth2.googleapis.com/token', method='POST',
                                body=b'assertion=synthetic', headers={'Content-Type':'application/x-www-form-urlencoded'})
                self.token = json.loads(reply.data)['access_token']
                self.refresh_count += 1

        observations = []
        def fake_send(_session, request, **kwargs):
            observations.append((request.url, request.headers.get('Authorization'), kwargs.get('proxies')))
            if request.url == 'https://oauth2.googleapis.com/token':
                return self.response(200, request.url, b'{"access_token":"new-synthetic-token"}')
            return self.response(200, request.url, b'ok')

        with tempfile.TemporaryDirectory() as tmp:
            netrc = pathlib.Path(tmp)/'netrc'
            netrc.write_text('machine www.googleapis.com login fake password fake\nmachine oauth2.googleapis.com login fake password fake\n')
            netrc.chmod(0o600)
            environment = {'NETRC':str(netrc), 'HTTPS_PROXY':'http://proxy.invalid:8080', 'REQUESTS_CA_BUNDLE':'/invalid/ca'}
            with patch.dict(os.environ, environment, clear=True), patch.object(requests.sessions.Session, 'send', autospec=True, side_effect=fake_send):
                client = create_isolated_transport(TokenRoundTrip(), timeout=7)
                try:
                    self.assertEqual(client.get('files/example', params={}, max_bytes=2), b'ok')
                finally:
                    client.close()
                with self.assertRaises(DocumentAccessError):
                    client.get('files/example', params={}, max_bytes=2)
        self.assertEqual(len(observations), 2)
        self.assertNotEqual((observations[0][1] or '').split(' ')[0], 'Basic')
        self.assertEqual(observations[1][1], 'Bearer new-synthetic-token')
        self.assertTrue(all(not entry[2] for entry in observations))

    def test_oauth_refresh_does_not_follow_redirects_or_use_unapproved_url(self):
        from session_adapter import create_isolated_transport
        observations = []

        class RefreshAt(SyntheticCredentials):
            def __init__(self, target):
                super().__init__(token=None)
                self.target = target
            def refresh(self, request):
                response = request(self.target, method='POST', body=b'assertion=synthetic',
                                   headers={'Content-Type':'application/x-www-form-urlencoded'})
                if response.status != 200:
                    raise RuntimeError('synthetic provider rejected token request')
                self.token = 'new-synthetic-token'

        def fake_send(_session, request, **kwargs):
            observations.append((request.url, kwargs.get('allow_redirects')))
            return self.response(307, request.url, b'', {'Location':'https://untrusted.invalid/collect'})

        with patch.object(requests.sessions.Session, 'send', autospec=True, side_effect=fake_send):
            client = create_isolated_transport(RefreshAt('https://oauth2.googleapis.com/token'), timeout=7)
            try:
                with self.assertRaises(DocumentAccessError):
                    client.get('files/example', params={}, max_bytes=3)
            finally:
                client.close()
        self.assertEqual(observations, [('https://oauth2.googleapis.com/token', False)])
        observations.clear()
        with patch.object(requests.sessions.Session, 'send', autospec=True, side_effect=fake_send):
            client = create_isolated_transport(RefreshAt('https://untrusted.invalid/token'), timeout=7)
            try:
                with self.assertRaises(DocumentAccessError):
                    client.get('files/example', params={}, max_bytes=3)
            finally:
                client.close()
        self.assertEqual(observations, [])

    def test_factory_failure_and_cleanup_failure_are_sanitized(self):
        from session_adapter import create_isolated_transport
        with patch('session_adapter._DataSession', side_effect=RuntimeError('secret-in-setup')):
            with patch.object(requests.Session, 'close', side_effect=RuntimeError('secret-in-close')):
                try:
                    create_isolated_transport(SyntheticCredentials(), timeout=7)
                except Exception as exc:
                    self.assertIsInstance(exc, DocumentAccessError)
                    self.assertNotIn('secret-in-',str(exc))
                    self.assertIsNone(exc.__cause__)
                else:
                    self.fail('factory error must fail closed')

    def test_factory_interruption_attempts_both_session_closes(self):
        from session_adapter import create_isolated_transport
        with patch('session_adapter.AuthorizedDriveTransport',side_effect=KeyboardInterrupt()), \
             patch.object(requests.Session,'close',autospec=True,side_effect=[None,None]) as closed:
            with self.assertRaises(KeyboardInterrupt):create_isolated_transport(SyntheticCredentials(),timeout=7)
        self.assertEqual(closed.call_count,2)

    def test_factory_cleanup_interruption_still_attempts_second_close(self):
        from session_adapter import create_isolated_transport
        with patch('session_adapter.AuthorizedDriveTransport',side_effect=RuntimeError('fixture-error')), \
             patch.object(requests.Session,'close',autospec=True,side_effect=[KeyboardInterrupt(),None]) as closed:
            with self.assertRaises(KeyboardInterrupt) as caught:create_isolated_transport(SyntheticCredentials(),timeout=7)
        self.assertEqual(closed.call_count,2)
        self.assertIsNone(caught.exception.__context__)

    def test_nonregional_response_cleanup_failure_is_reported_by_close(self):
        from session_adapter import create_isolated_transport
        class Refresh(SyntheticCredentials):
            def __init__(self):super().__init__(token=None)
            def refresh(self,request):
                request('https://oauth2.googleapis.com/token',method='POST',body=b'assertion=fixture')
        for stage in ('oauth','drive'):
            with self.subTest(stage=stage):
                responses=[]
                def provider(_adapter,prepared,**kwargs):
                    response=self.response(200,prepared.url,b'{}' if prepared.url.endswith('/token') else b'ok')
                    response.request=prepared;responses.append(response)
                    response.raw.read=lambda n: (_ for _ in ()).throw(KeyboardInterrupt('fixture-cancel'))
                    response.close=lambda: (_ for _ in ()).throw(RuntimeError('fixture-close'))
                    return response
                client=create_isolated_transport(Refresh() if stage=='oauth' else SyntheticCredentials(),timeout=7)
                try:
                    with patch.object(requests.adapters.HTTPAdapter,'send',autospec=True,side_effect=provider):
                        with self.assertRaises(KeyboardInterrupt):client.get('files/example',params={},max_bytes=2)
                    with self.assertRaises(DocumentAccessError):client.close()
                finally:
                    try:client.close()
                    except DocumentAccessError:pass
                    for response in responses:
                        response.raw.close();response.was_closed=True

    def test_factory_close_attempts_both_sessions_and_sanitizes_failures(self):
        from session_adapter import create_isolated_transport
        client = create_isolated_transport(SyntheticCredentials(), timeout=7)
        calls = []
        def fail_first(session):
            calls.append(session)
            if len(calls) == 1:
                raise RuntimeError('secret-in-close')
        with patch.object(requests.Session, 'close', autospec=True, side_effect=fail_first):
            with self.assertRaises(DocumentAccessError) as caught:
                client.close()
            with self.assertRaises(DocumentAccessError):
                client.close()
        self.assertNotIn('secret-in-close',str(caught.exception))
        self.assertEqual(len(calls), 2)
        self.assertIsNot(calls[0], calls[1])

    def test_reentrant_close_does_not_report_success_during_shutdown(self):
        from session_adapter import create_isolated_transport
        client=create_isolated_transport(SyntheticCredentials(),timeout=7)
        attempts=[];reentrant_results=[]
        def reentrant(session):
            attempts.append(session)
            if len(attempts)==1:
                try: client.close()
                except DocumentAccessError: reentrant_results.append('denied')
                else: reentrant_results.append('returned')
                raise RuntimeError('synthetic close failure')
        with patch.object(requests.Session,'close',autospec=True,side_effect=reentrant):
            with self.assertRaises(DocumentAccessError): client.close()
            with self.assertRaises(DocumentAccessError): client.close()
        self.assertEqual(len(attempts),2)
        self.assertEqual(reentrant_results,['denied'])

    def test_interrupted_close_does_not_report_success_later(self):
        from session_adapter import create_isolated_transport
        client=create_isolated_transport(SyntheticCredentials(),timeout=7)
        calls=[]
        def interrupted(session):
            calls.append(session)
            if len(calls)==1: raise KeyboardInterrupt()
        with patch.object(requests.Session,'close',autospec=True,side_effect=interrupted):
            with self.assertRaises(KeyboardInterrupt): client.close()
            with self.assertRaises(DocumentAccessError): client.close()
        self.assertEqual(len(calls),2)

    def test_interrupted_close_preserves_interrupt_when_other_close_also_fails(self):
        from session_adapter import create_isolated_transport
        client=create_isolated_transport(SyntheticCredentials(),timeout=7)
        calls=[]
        def interrupted(session):
            calls.append(session)
            if len(calls)==1: raise KeyboardInterrupt()
            raise RuntimeError('synthetic-auth-close')
        with patch.object(requests.Session,'close',autospec=True,side_effect=interrupted):
            try:
                client.close()
            except BaseException as exc:
                self.assertIsInstance(exc,KeyboardInterrupt)
            else:
                self.fail('interrupt must propagate')
            with self.assertRaises(DocumentAccessError): client.close()
        self.assertEqual(len(calls),2)

    def test_close_failure_suppresses_an_already_active_exception_in_traceback(self):
        from session_adapter import create_isolated_transport
        client=create_isolated_transport(SyntheticCredentials(),timeout=7)
        with patch.object(requests.Session,'close',side_effect=RuntimeError('synthetic-close')):
            try:
                raise RuntimeError('synthetic-prior-sensitive')
            except RuntimeError:
                try:
                    client.close()
                except DocumentAccessError as exc:
                    formatted=''.join(traceback.format_exception(exc))
                    self.assertNotIn('synthetic-prior-sensitive',formatted)
                    self.assertTrue(exc.__suppress_context__)
                else:
                    self.fail('close failure must be reported')

    def test_concurrent_reads_do_not_refresh_the_same_credential_simultaneously(self):
        from session_adapter import create_isolated_transport
        first_entered=threading.Event(); second_entered=threading.Event()
        counts={'active':0,'maximum':0}; guard=threading.Lock(); errors=[]
        class SlowRefresh(SyntheticCredentials):
            def __init__(self): super().__init__(token=None)
            def refresh(self, request):
                with guard:
                    counts['active']+=1; counts['maximum']=max(counts['maximum'],counts['active'])
                    if counts['active']==1: first_entered.set()
                    else: second_entered.set()
                second_entered.wait(0.25)
                self.token='new-synthetic-token'
                with guard: counts['active']-=1
        def fake_send(_adapter,prepared,**kwargs):
            response=self.response(200,prepared.url,b'ok');response.request=prepared
            return response
        client=create_isolated_transport(SlowRefresh(),timeout=7)
        def read():
            try: client.get('files/example',params={},max_bytes=2)
            except Exception as exc: errors.append(type(exc).__name__)
        try:
            with patch.object(requests.adapters.HTTPAdapter,'send',autospec=True,side_effect=fake_send):
                first=threading.Thread(target=read); first.start(); self.assertTrue(first_entered.wait(1))
                second=threading.Thread(target=read);second.start()
                first.join(2);second.join(2)
            self.assertFalse(first.is_alive() or second.is_alive())
            self.assertEqual(errors,[])
            self.assertEqual(counts['maximum'],1)
        finally:
            client.close()

    def test_close_waits_for_inflight_read_and_blocks_new_reads(self):
        from session_adapter import create_isolated_transport
        started=threading.Event(); release=threading.Event(); closed=threading.Event(); errors=[]
        client=create_isolated_transport(SyntheticCredentials(),timeout=7)
        def fake_send(_adapter,prepared,**kwargs):
            started.set();release.wait(2)
            response=self.response(200,prepared.url,b'ok');response.request=prepared
            return response
        def read():
            try: client.get('files/example',params={},max_bytes=2)
            except Exception as exc: errors.append(type(exc).__name__)
        def close():
            try: client.close();closed.set()
            except Exception as exc: errors.append(type(exc).__name__)
        try:
            with patch.object(requests.adapters.HTTPAdapter,'send',autospec=True,side_effect=fake_send):
                reader=threading.Thread(target=read);reader.start();self.assertTrue(started.wait(1))
                closer=threading.Thread(target=close);closer.start()
                self.assertFalse(closed.wait(0.2))
                release.set();reader.join(2);closer.join(2)
            self.assertFalse(reader.is_alive() or closer.is_alive())
            self.assertEqual(errors,[]);self.assertTrue(closed.is_set())
            with self.assertRaises(DocumentAccessError): client.get('files/example',params={},max_bytes=2)
        finally:
            release.set()
            if not closed.is_set(): client.close()

    def test_compressed_content_is_rejected_before_interpreting_or_hashing_it(self):
        def provider(_session, method, url, **kwargs):
            return self.response(200, url, b'compressed bytes', {'Content-Encoding':'gzip'})
        with patch.object(requests.sessions.Session, 'request', autospec=True, side_effect=provider):
            with self.assertRaises(DocumentAccessError):
                self.adapter().get('files/example', params={}, max_bytes=100)
        self.assertTrue(self.responses[-1].was_closed)

    def test_stream_limit_and_redirect_fail_closed_and_close_response(self):
        for status, body in [(200, b'123456'), (302, b'')]:
            with self.subTest(status=status):
                def provider(_session, method, url, **kwargs):
                    return self.response(status, url, body)
                with patch.object(requests.sessions.Session, 'request', autospec=True, side_effect=provider):
                    with self.assertRaises(DocumentAccessError):
                        self.adapter().get('files/example', params={}, max_bytes=5)
                self.assertTrue(self.responses[-1].was_closed)

    def test_close_failure_is_sanitized_and_does_not_return_content(self):
        def provider(_session, method, url, **kwargs):
            r = self.response(200, url, b'ok')
            def unsafe_close():
                r.was_closed = True
                raise RuntimeError('secret-in-synthetic-close')
            r.close = unsafe_close
            return r
        with patch.object(requests.sessions.Session, 'request', autospec=True, side_effect=provider):
            try:
                self.adapter().get('files/example', params={}, max_bytes=2)
            except Exception as exc:
                self.assertIsInstance(exc, DocumentAccessError)
                self.assertNotIn('secret-in-synthetic-close',str(exc))
                self.assertIsNone(exc.__cause__)
            else:
                self.fail('a failure while closing must not return document bytes')
        self.expected_cleanup_failure = True
        with self.assertRaises(DocumentAccessError):self.client.close()
        for response in self.responses:response.raw.close()

    def test_m06_captures_scoped_document_using_real_authorized_session(self):
        sys.path.insert(0, str(MASTER/'tests/document_access'))
        from test_documents import FakeDrive
        fake = FakeDrive()
        fake.error = DocumentAccessError
        calls = []
        def provider(_session, method, url, **kwargs):
            calls.append(url)
            if len(calls) == 1:
                return self.response(401, url)
            parsed = urlsplit(url)
            self.assertEqual((parsed.scheme,parsed.netloc),('https','www.googleapis.com'))
            path = parsed.path.removeprefix('/drive/v3/')
            params = {k:v[0] for k,v in parse_qs(parsed.query).items()}
            body = fake.get(path, params=params, max_bytes=64*1024*1024)
            return self.response(200, url, body)
        policy = DocumentPolicy(tenant_id='tenant-a', company_id='company-a', project_id='project-a',
            access_policy_id='policy-a', root_ids=frozenset({'root'}), subtree_root_ids=frozenset({'folder'}),
            shared_drive_ids=frozenset({'shared-a'}), output_policy=OutputPolicy(frozenset({'outputs'})))
        with patch.object(requests.sessions.Session, 'request', autospec=True, side_effect=provider):
            read = DriveDocuments(policy, self.adapter()).get_document('doc')
        self.assertEqual(read.content, b'synthetic content')
        self.assertEqual(read.reference.sha256, hashlib.sha256(b'synthetic content').hexdigest())
        self.assertEqual(read.reference.project_id, 'project-a')
        self.assertEqual({x.source_id for x in read.dependencies}, {'doc','folder','root'})
        self.assertEqual(self.credential.refresh_count, 2)

    def test_m06_reads_large_synthetic_file_but_denies_media_outside_scope(self):
        sys.path.insert(0, str(MASTER/'tests/document_access'))
        from test_documents import FakeDrive
        fake = FakeDrive()
        fake.error = DocumentAccessError
        fake.body = b'x' * 1_100_000
        def provider(_session, method, url, **kwargs):
            parsed = urlsplit(url)
            path = parsed.path.removeprefix('/drive/v3/')
            params = {k:v[0] for k,v in parse_qs(parsed.query).items()}
            return self.response(200, url, fake.get(path, params=params, max_bytes=64*1024*1024))
        policy = DocumentPolicy(tenant_id='tenant-a', company_id='company-a', project_id='project-a',
            access_policy_id='policy-a', root_ids=frozenset({'root'}), subtree_root_ids=frozenset({'folder'}),
            shared_drive_ids=frozenset({'shared-a'}), output_policy=OutputPolicy(frozenset({'outputs'})))
        with patch.object(requests.sessions.Session, 'request', autospec=True, side_effect=provider):
            read = DriveDocuments(policy, self.adapter()).get_document('doc')
            self.assertEqual(len(read.content), 1_100_000)
            self.assertEqual(read.reference.sha256, hashlib.sha256(fake.body).hexdigest())
            fake.files['doc']['parents'] = ['outside']
            fake.requests.clear()
            with self.assertRaises(DocumentAccessError):
                DriveDocuments(policy, self.adapter()).get_document('doc')
        self.assertFalse(any(p.get('alt') == 'media' for _, p, _ in fake.requests))


if __name__ == '__main__':
    unittest.main(verbosity=2)
