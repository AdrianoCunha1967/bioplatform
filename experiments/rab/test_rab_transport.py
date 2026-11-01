#!/usr/bin/env python3
"""Synthetic tests for native RAB handling; no credential file or network."""
import io
import datetime
import copy
import json
import logging
import hashlib
import pathlib
import socket
import sys
import threading
import traceback
from types import SimpleNamespace
import unittest
from unittest.mock import patch
from urllib.parse import parse_qs,urlsplit

HERE=pathlib.Path(__file__).resolve().parent
MASTER=HERE.parents[1]
sys.path[:0]=[str(HERE),str(MASTER)]

import requests
import google.auth
import urllib3
from google.auth.crypt import Signer
from google.oauth2.service_account import Credentials
from integrations.drive import DocumentAccessError

EMAIL='fixture@fixture-project.iam.gserviceaccount.com'
TOKEN='https://oauth2.googleapis.com/token'
IAM='https://iamcredentials.googleapis.com/v1/projects/-/serviceAccounts/'+EMAIL+'/allowedLocations'
DRIVE='https://www.googleapis.com/drive/v3/files/fixture'
FULL='https://www.googleapis.com/auth/drive'
READ='https://www.googleapis.com/auth/drive.readonly'


class SyntheticSigner(Signer):
    @property
    def key_id(self):return 'fixture-key'
    def sign(self,message):return b'fixture-signature'


class Raw(io.BytesIO):
    def __init__(self,value):super().__init__(value);self.read_bytes=0
    def read(self,n=-1):
        data=super().read(n);self.read_bytes+=len(data);return data


class NativeRABTests(unittest.TestCase):
    def setUp(self):
        self.guards=[patch.object(socket.socket,n,side_effect=AssertionError('network forbidden'))
                     for n in ('connect','connect_ex','bind','sendto')]
        self.guards.extend([patch.object(socket,'create_connection',side_effect=AssertionError('network forbidden')),
                            patch.object(socket,'getaddrinfo',side_effect=AssertionError('DNS forbidden'))])
        for guard in self.guards:guard.start();self.addCleanup(guard.stop)
        self.credential=Credentials(SyntheticSigner(),service_account_email=EMAIL,token_uri=TOKEN,scopes=[FULL])
        self.calls=[];self.responses=[];self.lock=threading.Lock()

    def response(self,prepared,status,body,headers=None):
        result=requests.Response();result.status_code=status;result.url=prepared.url;result.request=prepared
        result.raw=Raw(body);result.headers.update(headers or {});self.responses.append(result)
        return result

    def provider(self,iam_status=200,iam_body=b'{"encodedLocations":"0x2","locations":["fixture-region"]}',iam_headers=None):
        def send(_adapter,prepared,**kwargs):
            with self.lock:self.calls.append((prepared.method,prepared.url,dict(prepared.headers)))
            if prepared.url==TOKEN:
                return self.response(prepared,200,json.dumps({'access_token':'fixture-token','expires_in':3600,
                                                              'token_type':'Bearer','scope':READ}).encode())
            if prepared.url==IAM:return self.response(prepared,iam_status,iam_body,iam_headers)
            if prepared.url==DRIVE:return self.response(prepared,200,b'ok')
            raise AssertionError('unexpected endpoint')
        return send

    def make_transport(self,credential=None,expected_email=EMAIL):
        from session_adapter import RegionalPolicy,create_isolated_transport
        return create_isolated_transport(credential or self.credential,timeout=1,
                                         regional_policy=RegionalPolicy(expected_email,lookup_wait=0.3))

    def test_native_service_account_performs_bounded_lookup_before_drive(self):
        client=self.make_transport()
        try:
            with patch.object(requests.adapters.HTTPAdapter,'send',autospec=True,side_effect=self.provider()):
                self.assertEqual(client.get('files/fixture',params={},max_bytes=2),b'ok')
            with self.lock:calls=list(self.calls)
            self.assertEqual([x[1] for x in calls],[TOKEN,IAM,DRIVE])
            self.assertEqual(calls[-1][2].get('x-allowed-locations'),'0x2')
            self.assertEqual(calls[-1][2].get('authorization'),'Bearer fixture-token')
            self.assertIsNone(self.credential.token)
            self.assertEqual(tuple(client._session.credentials.scopes),(READ,))
        finally:client.close()

    def test_regional_wait_rejects_ready_boundary_at_or_after_deadline(self):
        # Catch a late wakeup admitting Drive after the regional wait expired.
        # Replace external credential/network work, retaining the real get path.
        for ready_at, denied in ((10.2, False), (10.3, True), (10.4, True)):
            with self.subTest(ready_at=ready_at):
                client=self.make_transport()
                clock=[10.0]
                admitted_at=[]

                def sleep(_delay):
                    clock[0]=ready_at

                def request(method,url,**kwargs):
                    self.assertEqual((method,url),('GET',DRIVE))
                    admitted_at.append(clock[0])
                    return self.response(requests.Request(method,url).prepare(),200,b'ok')

                try:
                    with patch.object(Credentials,'before_request',return_value=None), \
                         patch('session_adapter.time.monotonic',side_effect=lambda:clock[0]), \
                         patch('session_adapter.time.sleep',side_effect=sleep), \
                         patch('session_adapter._boundary_ready',side_effect=lambda _, headers=None:clock[0]>=ready_at), \
                         patch.object(client._session,'request',side_effect=request):
                        if denied:
                            with self.assertRaises(DocumentAccessError):
                                client.get('files/fixture',params={},max_bytes=2)
                            self.assertEqual(admitted_at,[])
                        else:
                            self.assertEqual(client.get('files/fixture',params={},max_bytes=2),b'ok')
                            self.assertEqual(admitted_at,[10.2])
                finally:client.close()

    def test_iam_denial_or_redirect_cannot_trigger_drive_or_read_error_body(self):
        for status,headers in ((403,{}),(307,{'Location':'https://untrusted.invalid/'})):
            with self.subTest(status=status):
                self.credential=Credentials(SyntheticSigner(),service_account_email=EMAIL,token_uri=TOKEN,scopes=[FULL])
                self.calls=[];self.responses=[]
                client=self.make_transport()
                try:
                    with patch.object(requests.adapters.HTTPAdapter,'send',autospec=True,
                                      side_effect=self.provider(iam_status=status,iam_body=b'fixture-secret',iam_headers=headers)):
                        with self.assertRaises(DocumentAccessError):client.get('files/fixture',params={},max_bytes=2)
                    with self.lock:calls=list(self.calls)
                    self.assertEqual([x[1] for x in calls],[TOKEN,IAM])
                    self.assertEqual(self.responses[-1].raw.read_bytes,0)
                finally:client.close()

    def test_policy_identity_mismatch_and_delegation_fail_before_network(self):
        delegated=self.credential.with_subject('fixture-user@example.invalid')
        with patch.object(requests.adapters.HTTPAdapter,'send',autospec=True,side_effect=self.provider()):
            with self.assertRaises(DocumentAccessError):self.make_transport(expected_email='other@fixture-project.iam.gserviceaccount.com')
            with self.assertRaises(DocumentAccessError):self.make_transport(credential=delegated)
        self.assertEqual(self.calls,[])

    def test_boundary_does_not_mix_value_and_expiry_from_different_snapshots(self):
        from session_adapter import _boundary_ready
        now=datetime.datetime.now(datetime.timezone.utc).replace(tzinfo=None)
        old=SimpleNamespace(encoded_locations='0x1',expiry=now-datetime.timedelta(seconds=1))
        new=SimpleNamespace(encoded_locations='0x2',expiry=now+datetime.timedelta(hours=1))
        class SwappingManager:
            calls=0
            @property
            def _data(self):
                self.calls+=1
                return old if self.calls==1 else new
        class FixtureCredential:
            _rab_manager=SwappingManager()
            @property
            def regional_access_boundary(self):return self._rab_manager._data.encoded_locations
            @property
            def regional_access_boundary_expiry(self):return self._rab_manager._data.expiry
        self.assertFalse(_boundary_ready(FixtureCredential(),{'x-allowed-locations':'0x1'}))

    def test_boundary_rechecks_snapshot_after_comparing_header(self):
        from session_adapter import _boundary_ready
        now=datetime.datetime.now(datetime.timezone.utc).replace(tzinfo=None)
        old=SimpleNamespace(encoded_locations='0x1',expiry=now+datetime.timedelta(hours=1))
        new=SimpleNamespace(encoded_locations='0x2',expiry=now+datetime.timedelta(hours=1))
        manager=SimpleNamespace(_data=old)
        class FixtureCredential:
            _rab_manager=manager
            @property
            def regional_access_boundary(self):return self._rab_manager._data.encoded_locations
            @property
            def regional_access_boundary_expiry(self):return self._rab_manager._data.expiry
        class ChangingHeaders(dict):
            def get(self,key,default=None):
                manager._data=new
                return super().get(key,default)
        self.assertFalse(_boundary_ready(FixtureCredential(),ChangingHeaders({'x-allowed-locations':'0x1'})))

    def test_empty_oauth_token_cannot_reach_iam_or_drive(self):
        def provider(_adapter,prepared,**kwargs):
            with self.lock:self.calls.append((prepared.method,prepared.url,dict(prepared.headers)))
            if prepared.url==TOKEN:
                return self.response(prepared,200,json.dumps({'access_token':'','expires_in':3600,'scope':READ}).encode())
            return self.response(prepared,200,b'{"encodedLocations":"0x2"}' if prepared.url==IAM else b'ok')
        client=self.make_transport()
        try:
            with patch.object(requests.adapters.HTTPAdapter,'send',autospec=True,side_effect=provider):
                with self.assertRaises(DocumentAccessError):client.get('files/fixture',params={},max_bytes=2)
            with self.lock:calls=list(self.calls)
            self.assertEqual([x[1] for x in calls],[TOKEN])
        finally:client.close()

    def test_factory_sanitizes_malformed_regional_state(self):
        def broken(_):raise RuntimeError('fixture-sensitive-state')
        with patch.object(Credentials,'regional_access_boundary',property(broken)):
            with self.assertRaises(DocumentAccessError) as caught:self.make_transport()
        self.assertNotIn('fixture-sensitive-state',str(caught.exception))
        self.assertIsNone(caught.exception.__context__)

    def test_cancellation_survives_simultaneous_response_close_failure(self):
        for stage in ('oauth','drive'):
            with self.subTest(stage=stage):
                self.credential=Credentials(SyntheticSigner(),service_account_email=EMAIL,token_uri=TOKEN,scopes=[FULL])
                self.calls=[];self.responses=[]
                basic=self.provider()
                def provider(adapter,prepared,**kwargs):
                    r=basic(adapter,prepared,**kwargs)
                    if (stage=='oauth' and prepared.url==TOKEN) or (stage=='drive' and prepared.url==DRIVE):
                        r.raw.read=lambda n: (_ for _ in ()).throw(KeyboardInterrupt('fixture-cancel'))
                        r.close=lambda: (_ for _ in ()).throw(RuntimeError('fixture-close'))
                    return r
                client=self.make_transport()
                try:
                    with patch.object(requests.adapters.HTTPAdapter,'send',autospec=True,side_effect=provider):
                        with self.assertRaises(KeyboardInterrupt):client.get('files/fixture',params={},max_bytes=2)
                    with self.assertRaises(DocumentAccessError):client.close()
                finally:
                    try:client.close()
                    except DocumentAccessError:pass
                    for response in self.responses:
                        response.raw.close()

    def test_regional_failure_does_not_log_token_even_with_captured_locals(self):
        captured=[]
        class Sink(logging.Handler):
            def emit(self,record):
                captured.append(record.getMessage())
                if record.exc_info:
                    captured.extend(traceback.TracebackException(*record.exc_info,capture_locals=True).format())
        logger=logging.getLogger('google.auth._regional_access_boundary_utils')
        sink=Sink();old=logger.level;logger.addHandler(sink);logger.setLevel(logging.DEBUG)
        client=self.make_transport()
        try:
            with patch.object(requests.adapters.HTTPAdapter,'send',autospec=True,
                              side_effect=self.provider(iam_body=b'{"invalid":"fixture"}')):
                with self.assertRaises(DocumentAccessError):client.get('files/fixture',params={},max_bytes=2)
        finally:
            logger.removeHandler(sink);logger.setLevel(old);client.close()
        self.assertNotIn('fixture-token',str(captured))

    def test_worker_interruption_does_not_reach_thread_hook_with_token(self):
        captured=[];basic=self.provider()
        def provider(adapter,prepared,**kwargs):
            response=basic(adapter,prepared,**kwargs)
            if prepared.url==IAM:
                response.raw.read=lambda n: (_ for _ in ()).throw(KeyboardInterrupt('fixture-cancel'))
            return response
        def hook(args):
            captured.extend(traceback.TracebackException(args.exc_type,args.exc_value,args.exc_traceback,
                                                         capture_locals=True).format())
        client=self.make_transport()
        try:
            with patch.object(threading,'excepthook',hook), \
                 patch.object(requests.adapters.HTTPAdapter,'send',autospec=True,side_effect=provider):
                with self.assertRaises(DocumentAccessError):client.get('files/fixture',params={},max_bytes=2)
        finally:client.close()
        self.assertNotIn('fixture-token',str(captured))
        with self.lock:self.assertFalse(any(x[1]==DRIVE for x in self.calls))

    def test_malformed_or_oversized_regional_response_is_sanitized(self):
        records=[]
        class Sink(logging.Handler):
            def emit(self,record):
                records.append(record.getMessage())
                if record.exc_info:
                    exc=record.exc_info[1]
                    while exc is not None:
                        records.append(str(exc));exc=exc.__context__
        logger=logging.getLogger('google.auth._regional_access_boundary_utils')
        sink=Sink();old=logger.level;logger.addHandler(sink);logger.setLevel(logging.DEBUG)
        try:
            for body in (b'{"bad":"fixture-sensitive-value"}',b'x'*200_000):
                with self.subTest(length=len(body)):
                    self.credential=Credentials(SyntheticSigner(),service_account_email=EMAIL,token_uri=TOKEN,scopes=[FULL])
                    self.calls=[];self.responses=[]
                    client=self.make_transport()
                    try:
                        with patch.object(requests.adapters.HTTPAdapter,'send',autospec=True,side_effect=self.provider(iam_body=body)):
                            with self.assertRaises(DocumentAccessError):client.get('files/fixture',params={},max_bytes=2)
                        with self.lock:calls=list(self.calls)
                        self.assertEqual([x[1] for x in calls],[TOKEN,IAM])
                        self.assertLessEqual(self.responses[-1].raw.read_bytes,65537)
                    finally:client.close()
        finally:
            logger.removeHandler(sink);logger.setLevel(old)
        self.assertNotIn('fixture-sensitive-value',str(records))

    def test_extra_claims_and_self_signed_jwt_configuration_are_rejected(self):
        variants=[Credentials(SyntheticSigner(),service_account_email=EMAIL,token_uri=TOKEN,scopes=[FULL],
                              additional_claims={'scope':'fixture-unapproved'}),
                  Credentials(SyntheticSigner(),service_account_email=EMAIL,token_uri=TOKEN,scopes=[FULL],
                              always_use_jwt_access=True)]
        with patch.object(requests.adapters.HTTPAdapter,'send',autospec=True,side_effect=self.provider()):
            for credential in variants:
                with self.subTest(credential=type(credential).__name__):
                    with self.assertRaises(DocumentAccessError):self.make_transport(credential=credential)
        self.assertEqual(self.calls,[])

    def test_unreviewed_library_versions_are_rejected_before_network(self):
        for module in (google.auth,requests,urllib3):
            with self.subTest(module=module.__name__):
                with patch.object(module,'__version__','0.0.0'), \
                     patch.object(requests.adapters.HTTPAdapter,'send',autospec=True,side_effect=self.provider()):
                    with self.assertRaises(DocumentAccessError):self.make_transport()
        self.assertEqual(self.calls,[])

    def test_copied_lookup_cannot_start_after_transport_closes(self):
        client=self.make_transport()
        callback=copy.deepcopy(client._bound_auth_request)
        client.close()
        with patch.object(requests.adapters.HTTPAdapter,'send',autospec=True,side_effect=self.provider()):
            response=callback(IAM,method='GET',headers={'Authorization':'Bearer fixture-token'},timeout=None)
            self.assertEqual(response.status,400)
        self.assertEqual(self.calls,[])

    def test_iam_session_close_error_is_sanitized_and_blocks_drive(self):
        import session_adapter
        client=self.make_transport()
        original_close=session_adapter._AuthSession.close
        messages=[]
        class Sink(logging.Handler):
            def emit(self,record):messages.append(record.getMessage())
        logger=logging.getLogger('google.auth._regional_access_boundary_utils')
        sink=Sink();old=logger.level;logger.addHandler(sink);logger.setLevel(logging.DEBUG)
        def close(session):
            original_close(session)
            if session is not client._owned_auth_session:raise RuntimeError('fixture-sensitive-close')
        try:
            with patch.object(session_adapter._AuthSession,'close',close), \
                 patch.object(requests.adapters.HTTPAdapter,'send',autospec=True,side_effect=self.provider()):
                with self.assertRaises(DocumentAccessError):client.get('files/fixture',params={},max_bytes=2)
                with self.lock:calls=list(self.calls)
                self.assertEqual([x[1] for x in calls],[TOKEN,IAM])
        finally:
            logger.removeHandler(sink);logger.setLevel(old)
            with self.assertRaises(DocumentAccessError):client.close()
        self.assertNotIn('fixture-sensitive-close',str(messages))

    def test_iam_response_close_failure_is_reported_by_transport_close(self):
        basic=self.provider()
        def provider(adapter,prepared,**kwargs):
            response=basic(adapter,prepared,**kwargs)
            if prepared.url==IAM:
                response.raw.read=lambda n: (_ for _ in ()).throw(KeyboardInterrupt('fixture-cancel'))
                response.close=lambda: (_ for _ in ()).throw(RuntimeError('fixture-close'))
            return response
        client=self.make_transport()
        try:
            with patch.object(requests.adapters.HTTPAdapter,'send',autospec=True,side_effect=provider):
                with self.assertRaises(DocumentAccessError):client.get('files/fixture',params={},max_bytes=2)
            with self.assertRaises(DocumentAccessError):client.close()
        finally:
            try:client.close()
            except DocumentAccessError:pass
            for response in self.responses:response.raw.close()

    def test_missing_header_or_expired_boundary_cannot_reach_drive(self):
        import session_adapter
        original_apply=Credentials.apply
        original_send=session_adapter._DataSession.send
        def no_header(credential,headers,token=None):
            original_apply(credential,headers,token)
            headers.pop('x-allowed-locations',None)
        def expired(data_session,request,**kwargs):
            manager=data_session.credentials._rab_manager
            now=datetime.datetime.now(datetime.timezone.utc).replace(tzinfo=None)
            manager._data=manager._data._replace(expiry=now-datetime.timedelta(seconds=1))
            return original_send(data_session,request,**kwargs)
        for owner,name,implementation in ((Credentials,'apply',no_header),(session_adapter._DataSession,'send',expired)):
            with self.subTest(name=name):
                self.credential=Credentials(SyntheticSigner(),service_account_email=EMAIL,token_uri=TOKEN,scopes=[FULL])
                self.calls=[];self.responses=[]
                client=self.make_transport()
                try:
                    with patch.object(owner,name,implementation), \
                         patch.object(requests.adapters.HTTPAdapter,'send',autospec=True,side_effect=self.provider()):
                        with self.assertRaises(DocumentAccessError):client.get('files/fixture',params={},max_bytes=2)
                    with self.lock:calls=list(self.calls)
                    self.assertEqual([x[1] for x in calls],[TOKEN,IAM])
                finally:client.close()

    def test_401_with_regional_header_fails_without_retry(self):
        responses=[];self.calls=[]
        def provider(_adapter,prepared,**kwargs):
            with self.lock:self.calls.append((prepared.method,prepared.url,dict(prepared.headers)))
            if prepared.url==TOKEN:
                return self.response(prepared,200,json.dumps({'access_token':'fixture-token','expires_in':3600,'token_type':'Bearer','scope':READ}).encode())
            if prepared.url==IAM:return self.response(prepared,200,b'{"encodedLocations":"0x2"}')
            if prepared.url==DRIVE:
                response=self.response(prepared,401,b'');responses.append(response);return response
            raise AssertionError('unexpected endpoint')
        client=self.make_transport()
        try:
            with patch.object(requests.adapters.HTTPAdapter,'send',autospec=True,side_effect=provider):
                with self.assertRaises(DocumentAccessError):client.get('files/fixture',params={},max_bytes=2)
            with self.lock:requests_to_drive=[x for x in self.calls if x[1]==DRIVE]
            self.assertEqual(len(requests_to_drive),1)
            self.assertEqual(requests_to_drive[0][2].get('x-allowed-locations'),'0x2')
            self.assertTrue(responses[0].raw.closed)
        finally:client.close()

    def test_401_hook_close_failure_is_reported_by_transport_close(self):
        basic=self.provider()
        def provider(adapter,prepared,**kwargs):
            if prepared.url!=DRIVE:return basic(adapter,prepared,**kwargs)
            with self.lock:self.calls.append((prepared.method,prepared.url,dict(prepared.headers)))
            response=self.response(prepared,401,b'fixture')
            response.close=lambda: (_ for _ in ()).throw(RuntimeError('fixture-close'))
            return response
        client=self.make_transport()
        try:
            with patch.object(requests.adapters.HTTPAdapter,'send',autospec=True,side_effect=provider):
                with self.assertRaises(DocumentAccessError):client.get('files/fixture',params={},max_bytes=2)
            with self.assertRaises(DocumentAccessError):client.close()
        finally:
            try:client.close()
            except DocumentAccessError:pass
            for response in self.responses:response.raw.close()

    def test_native_credentials_compose_with_m06_document_policy(self):
        from integrations.drive import DocumentPolicy,DriveDocuments,OutputPolicy
        sys.path.insert(0,str(MASTER/'tests/document_access'))
        try:from test_documents import FakeDrive
        finally:sys.path.pop(0)
        fake=FakeDrive();fake.error=DocumentAccessError
        def provider(_adapter,prepared,**kwargs):
            with self.lock:self.calls.append((prepared.method,prepared.url,dict(prepared.headers)))
            if prepared.url==TOKEN:
                return self.response(prepared,200,json.dumps({'access_token':'fixture-token','expires_in':3600,
                                                              'token_type':'Bearer','scope':READ}).encode())
            if prepared.url==IAM:return self.response(prepared,200,b'{"encodedLocations":"0x2"}')
            parsed=urlsplit(prepared.url)
            self.assertEqual((parsed.scheme,parsed.netloc),('https','www.googleapis.com'))
            self.assertEqual(prepared.headers.get('x-allowed-locations'),'0x2')
            path=parsed.path.removeprefix('/drive/v3/')
            params={k:v[0] for k,v in parse_qs(parsed.query).items()}
            return self.response(prepared,200,fake.get(path,params=params,max_bytes=64*1024*1024))
        policy=DocumentPolicy(tenant_id='tenant-a',company_id='company-a',project_id='project-a',
                              access_policy_id='policy-a',root_ids=frozenset({'root'}),
                              subtree_root_ids=frozenset({'folder'}),shared_drive_ids=frozenset({'shared-a'}),
                              output_policy=OutputPolicy(frozenset({'outputs'})))
        client=self.make_transport()
        try:
            with patch.object(requests.adapters.HTTPAdapter,'send',autospec=True,side_effect=provider):
                read=DriveDocuments(policy,client).get_document('doc')
            self.assertEqual(read.content,b'synthetic content')
            self.assertEqual(read.reference.sha256,hashlib.sha256(b'synthetic content').hexdigest())
            self.assertEqual(read.reference.project_id,'project-a')
            with self.lock:calls=list(self.calls)
            self.assertEqual(sum(x[1]==IAM for x in calls),1)
            self.assertTrue(any('/drive/v3/files/doc' in x[1] for x in calls))
        finally:client.close()

    def test_close_does_not_report_success_while_native_worker_is_still_alive(self):
        from session_adapter import RegionalPolicy,create_isolated_transport
        manager_type=type(self.credential._rab_manager)
        original=manager_type.process_regional_access_boundary_info
        entered=threading.Event();release=threading.Event()
        def hold(manager,info):
            if info is not None:
                entered.set();release.wait(2)
            return original(manager,info)
        client=create_isolated_transport(self.credential,timeout=0.15,
                                         regional_policy=RegionalPolicy(EMAIL,lookup_wait=0.1))
        try:
            with patch.object(manager_type,'process_regional_access_boundary_info',hold), \
                 patch.object(requests.adapters.HTTPAdapter,'send',autospec=True,side_effect=self.provider()):
                with self.assertRaises(DocumentAccessError):client.get('files/fixture',params={},max_bytes=2)
                self.assertTrue(entered.wait(1))
                with self.assertRaises(DocumentAccessError):client.close()
        finally:
            release.set()
            worker=client._session.credentials._rab_manager.refresh_manager._worker
            if worker is not None:worker.join(2)
        self.assertFalse(worker.is_alive())

    def test_close_waits_for_original_worker_after_credential_reference_changes(self):
        from session_adapter import RegionalPolicy,create_isolated_transport
        manager_type=type(self.credential._rab_manager)
        original=manager_type.process_regional_access_boundary_info
        entered=threading.Event();release=threading.Event()
        def hold(manager,info):
            if info is not None:entered.set();release.wait(2)
            return original(manager,info)
        client=create_isolated_transport(self.credential,timeout=0.15,
                                         regional_policy=RegionalPolicy(EMAIL,lookup_wait=0.1))
        worker=None
        try:
            with patch.object(manager_type,'process_regional_access_boundary_info',hold), \
                 patch.object(requests.adapters.HTTPAdapter,'send',autospec=True,side_effect=self.provider()):
                with self.assertRaises(DocumentAccessError):client.get('files/fixture',params={},max_bytes=2)
                self.assertTrue(entered.wait(1))
                worker=client._bound_credential._rab_manager.refresh_manager._worker
                client._session.credentials=self.credential
                with self.assertRaises(DocumentAccessError):client.close()
        finally:
            release.set()
            if worker is not None:worker.join(2)
        self.assertFalse(worker.is_alive())

    def test_close_reports_timeout_while_iam_request_is_stalled(self):
        from session_adapter import RegionalPolicy,create_isolated_transport
        entered=threading.Event();release=threading.Event()
        basic=self.provider()
        def provider(adapter,prepared,**kwargs):
            if prepared.url==IAM:
                entered.set();release.wait(2)
            return basic(adapter,prepared,**kwargs)
        client=create_isolated_transport(self.credential,timeout=0.15,
                                         regional_policy=RegionalPolicy(EMAIL,lookup_wait=0.1))
        try:
            with patch.object(requests.adapters.HTTPAdapter,'send',autospec=True,side_effect=provider):
                with self.assertRaises(DocumentAccessError):client.get('files/fixture',params={},max_bytes=2)
                self.assertTrue(entered.is_set())
                with self.assertRaises(DocumentAccessError):client.close()
                with self.assertRaises(DocumentAccessError):client.get('files/fixture',params={},max_bytes=2)
        finally:
            release.set()
            worker=client._session.credentials._rab_manager.refresh_manager._worker
            if worker is not None:worker.join(2)
        self.assertFalse(worker.is_alive())
        with self.lock:self.assertFalse(any(x[1]==DRIVE for x in self.calls))


    def test_oauth_retryable_responses_fail_once_without_retry(self):
        for status,body in ((429,b'{}'),(500,b'{}'),(400,b'{"error":"temporarily_unavailable"}')):
            with self.subTest(status=status):
                self.credential=Credentials(SyntheticSigner(),service_account_email=EMAIL,token_uri=TOKEN,scopes=[FULL])
                self.calls=[];self.responses=[]
                def provider(_adapter,prepared,**kwargs):
                    with self.lock:self.calls.append(prepared.url)
                    return self.response(prepared,status,body)
                client=self.make_transport()
                try:
                    with patch.object(requests.adapters.HTTPAdapter,'send',autospec=True,side_effect=provider):
                        with self.assertRaises(DocumentAccessError):client.get('files/fixture',params={},max_bytes=2)
                    with self.lock:self.assertEqual(self.calls,[TOKEN])
                    self.assertTrue(self.responses[0].raw.closed)
                finally:client.close()

    def test_oauth_timeout_fails_once_without_retry(self):
        calls=[]
        def provider(_adapter,prepared,**kwargs):
            calls.append(prepared.url)
            raise requests.exceptions.ReadTimeout('synthetic timeout')
        client=self.make_transport()
        try:
            with patch.object(requests.adapters.HTTPAdapter,'send',autospec=True,side_effect=provider):
                with self.assertRaises(DocumentAccessError):client.get('files/fixture',params={},max_bytes=2)
            self.assertEqual(calls,[TOKEN])
        finally:client.close()

    def test_retry_policy_mutation_fails_closed_before_network(self):
        from session_adapter import create_isolated_transport
        for mutation in ('oauth_adapter','data_adapter','refresh_attempts'):
            with self.subTest(mutation=mutation):
                self.credential=Credentials(SyntheticSigner(),service_account_email=EMAIL,token_uri=TOKEN,scopes=[FULL])
                client=self.make_transport()
                try:
                    if mutation=='oauth_adapter':client._session._auth_request._session.mount('https://',requests.adapters.HTTPAdapter(max_retries=1))
                    elif mutation=='data_adapter':client._session.mount('https://',requests.adapters.HTTPAdapter(max_retries=1))
                    else:client._session._max_refresh_attempts=1
                    with patch.object(requests.adapters.HTTPAdapter,'send',autospec=True,side_effect=AssertionError('network forbidden')) as send:
                        with self.assertRaises(DocumentAccessError):client.get('files/fixture',params={},max_bytes=2)
                        send.assert_not_called()
                finally:client.close()


    def test_iam_timeout_does_not_repeat_or_call_drive(self):
        calls=[]
        def provider(_adapter,prepared,**kwargs):
            calls.append(prepared.url)
            if prepared.url==TOKEN:
                return self.response(prepared,200,json.dumps({'access_token':'fixture-token','expires_in':3600,'token_type':'Bearer','scope':READ}).encode())
            if prepared.url==IAM:raise requests.exceptions.ReadTimeout('synthetic IAM timeout')
            raise AssertionError('Drive must not be called')
        client=self.make_transport()
        try:
            with patch.object(requests.adapters.HTTPAdapter,'send',autospec=True,side_effect=provider):
                with self.assertRaises(DocumentAccessError):client.get('files/fixture',params={},max_bytes=2)
            self.assertEqual(calls,[TOKEN,IAM])
        finally:client.close()

    def test_drive_timeout_does_not_repeat(self):
        calls=[]
        def provider(_adapter,prepared,**kwargs):
            calls.append(prepared.url)
            if prepared.url==TOKEN:
                return self.response(prepared,200,json.dumps({'access_token':'fixture-token','expires_in':3600,'token_type':'Bearer','scope':READ}).encode())
            if prepared.url==IAM:return self.response(prepared,200,b'{"encodedLocations":"0x2"}')
            if prepared.url==DRIVE:raise requests.exceptions.ReadTimeout('synthetic Drive timeout')
            raise AssertionError('unexpected request')
        client=self.make_transport()
        try:
            with patch.object(requests.adapters.HTTPAdapter,'send',autospec=True,side_effect=provider):
                with self.assertRaises(DocumentAccessError):client.get('files/fixture',params={},max_bytes=2)
            self.assertEqual(calls,[TOKEN,IAM,DRIVE])
        finally:client.close()


if __name__=='__main__':unittest.main(verbosity=2)
