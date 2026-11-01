"""Experimental authenticated-session transport for the offline M06 contract.

Not connected to the broker factory or any production runtime.
"""
import http.client
import datetime
import json
import os
import re
import threading
import time
from contextlib import contextmanager
from dataclasses import dataclass
from http.cookiejar import DefaultCookiePolicy
from urllib.parse import urlencode

import requests
import google.auth
import urllib3.connection
from google.auth.credentials import Credentials, CredentialsWithRegionalAccessBoundary
from google.auth.transport import Response as GoogleResponse
from google.auth.transport.requests import AuthorizedSession
from google.oauth2.service_account import Credentials as ServiceAccountCredentials
from integrations.drive.transport import DocumentAccessError

_TOKEN_URL = 'https://oauth2.googleapis.com/token'
_TOKEN_RESPONSE_LIMIT = 65536
_DRIVE_SCOPE = 'https://www.googleapis.com/auth/drive'
_READONLY_SCOPE = 'https://www.googleapis.com/auth/drive.readonly'
_IAM_PREFIX = 'https://iamcredentials.googleapis.com/v1/projects/-/serviceAccounts/'
_FACTORY_KEY = object()
_CLAIM_LOCK = threading.Lock()


class _NoRedirect:
    def resolve_redirects(self, *args, **kwargs):
        return iter(())

    def send(self, request, **kwargs):
        if not _safe_runtime():
            raise DocumentAccessError('invalid transport environment') from None
        return super().send(request, **kwargs)


class _AuthSession(_NoRedirect, requests.Session):
    pass


class _DataSession(_NoRedirect, AuthorizedSession):
    def send(self, request, **kwargs):
        policy = self._auth_request._policy
        if policy is not None and (not _native_creds_ok(self.credentials, policy, _READONLY_SCOPE)
                                   or not _boundary_ready(self.credentials, request.headers)):
            raise DocumentAccessError('regional boundary unavailable') from None
        return super().send(request, **kwargs)


class _NoCookies(DefaultCookiePolicy):
    def set_ok(self, cookie, request):
        return False

    def return_ok(self, cookie, request):
        return False


class _TokenResponse(GoogleResponse):
    def __init__(self, status, headers, data):
        self._status = status
        self._headers = headers
        self._data = data

    @property
    def status(self):
        return self._status

    @property
    def headers(self):
        return self._headers

    @property
    def data(self):
        return self._data


def _stream_bounded(response, limit, write, validate=lambda: None):
    size = 0
    while True:
        validate()
        read_size = min(65536, limit - size + 1)
        chunk = response.raw.read(read_size)
        validate()
        if type(chunk) is not bytes or len(chunk) > read_size:
            raise DocumentAccessError('invalid response body') from None
        if not chunk:
            return
        size += len(chunk)
        if size > limit:
            raise DocumentAccessError('response exceeds byte limit') from None
        written = write(chunk)
        validate()
        if type(written) is not int or written != len(chunk):
            raise DocumentAccessError('incomplete stage write') from None


def _read_bounded(response, limit, validate=lambda: None):
    chunks = []
    def write(chunk):
        chunks.append(chunk)
        return len(chunk)
    _stream_bounded(response, limit, write, validate)
    return b''.join(chunks)


class _CloseUnauthorized:
    def __init__(self, state):
        self._state = state

    def __call__(self, response, *args, **kwargs):
        if response.status_code == 401:
            try:response.close()
            except BaseException:
                self._state.mark_failure()
                raise
        return response


def _safe_runtime():
    try:
        return ('SSLKEYLOGFILE' not in os.environ
                and http.client.HTTPConnection.debuglevel == 0
                and urllib3.connection.HTTPConnection.debuglevel == 0
                and urllib3.connection.HTTPSConnection.debuglevel == 0)
    except Exception:
        return False


def _unique_pairs(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError('duplicate field')
        result[key] = value
    return result


@contextmanager
def _owned(resource, on_failure=None):
    try:
        yield resource
    except BaseException as active:
        try:resource.close()
        except BaseException as closing:
            if on_failure is not None:on_failure()
            if isinstance(active, Exception) and not isinstance(closing, Exception):raise
        raise
    else:
        try:resource.close()
        except BaseException:
            if on_failure is not None:on_failure()
            raise


@dataclass(frozen=True)
class RegionalPolicy:
    """Trusted caller opt-in; this object is not proof of external authorization."""
    expected_email: str
    lookup_wait: float = 3.0

    def __post_init__(self):
        if (type(self.expected_email) is not str
                or re.fullmatch(r'[a-z0-9][a-z0-9-]{0,62}@[a-z0-9][a-z0-9-]{0,62}\.iam\.gserviceaccount\.com', self.expected_email) is None
                or type(self.lookup_wait) not in (int, float) or not 0 < self.lookup_wait <= 3):
            raise DocumentAccessError('invalid regional policy') from None


class _LookupState:
    def __init__(self):
        self._cv = threading.Condition()
        self._active = 0
        self._closing = False
        self._cleanup_failed = False

    def begin(self):
        with self._cv:
            if self._closing:
                raise DocumentAccessError('regional lookup closed') from None
            self._active += 1

    def end(self):
        with self._cv:
            self._active -= 1
            self._cv.notify_all()

    def mark_failure(self):
        with self._cv:
            self._cleanup_failed = True

    def stop(self, timeout):
        with self._cv:
            self._closing = True
            drained = self._cv.wait_for(lambda: self._active == 0, timeout=timeout)
            return drained and not self._cleanup_failed


def _native_creds_ok(credentials, policy, scope):
    try:
        return (google.auth.__version__ == '2.62.0' and requests.__version__ == '2.34.2'
                and urllib3.__version__ == '2.8.0'
                and type(policy) is RegionalPolicy and type(credentials) is ServiceAccountCredentials
                and credentials.service_account_email == policy.expected_email
                and tuple(credentials.scopes or ()) == (scope,)
                and credentials._subject is None and credentials._token_uri == _TOKEN_URL
                and credentials.universe_domain == 'googleapis.com'
                and credentials.quota_project_id is None and credentials._additional_claims == {}
                and credentials._always_use_jwt_access is False and credentials._jwt_credentials is None
                and credentials._use_non_blocking_refresh is False
                and credentials._rab_manager._use_blocking_regional_access_boundary_lookup is False)
    except Exception:
        return False


def _boundary_ready(credentials, headers=None):
    try:
        manager = credentials._rab_manager
        snapshot = manager._data
        value = snapshot.encoded_locations
        expiry = snapshot.expiry
        now = datetime.datetime.now(datetime.timezone.utc).replace(tzinfo=None)
        if (type(value) is not str or re.fullmatch(r'0x[0-9A-Fa-f]{1,512}', value) is None
                or type(expiry) is not datetime.datetime or expiry.tzinfo is not None or expiry <= now):
            return False
        if headers is not None and headers.get('x-allowed-locations') != value:
            return False
        return manager._data is snapshot
    except Exception:
        return False


class _TokenRequest:
    def __init__(self, session, timeout, policy=None, lookups=None, worker=False):
        self._session = session
        self._timeout = timeout
        self._policy = policy
        self._lookups = lookups
        self._worker = worker

    def __deepcopy__(self, memo):
        # The worker never uses the shared OAuth session; each IAM call owns a session.
        return type(self)(self._session, self._timeout, self._policy, self._lookups, worker=True)

    def _lookup(self, url, method, body, headers, kwargs):
        if (not self._worker or type(self._policy) is not RegionalPolicy
                or type(self._lookups) is not _LookupState or method != 'GET' or body is not None
                or url != _IAM_PREFIX + self._policy.expected_email + '/allowedLocations'
                or set(kwargs) - {'timeout'}):
            raise DocumentAccessError('unsupported regional request') from None
        outbound = requests.structures.CaseInsensitiveDict(headers or {})
        authorization = outbound.get('Authorization')
        if (set(k.lower() for k in outbound) != {'authorization'} or type(authorization) is not str
                or not authorization.startswith('Bearer ') or not 8 <= len(authorization) <= 8200
                or any(ord(c) < 33 or ord(c) > 126 for c in authorization[7:])):
            raise DocumentAccessError('invalid regional authorization') from None
        self._lookups.begin()
        try:
            with _owned(_AuthSession(), self._lookups.mark_failure) as session:
                session.trust_env = False
                session.cookies = requests.cookies.RequestsCookieJar(policy=_NoCookies())
                session.mount('https://', requests.adapters.HTTPAdapter(max_retries=0))
                with _owned(session.request('GET', url, headers={'Authorization':authorization,
                                                'Accept-Encoding':'identity'},
                                             timeout=min(self._timeout, 3), allow_redirects=False, stream=True),
                            self._lookups.mark_failure) as response:
                    if (response.url != url or response.status_code != 200
                            or response.headers.get('Content-Encoding', '').strip().lower() not in ('', 'identity')):
                        raise DocumentAccessError('regional lookup unavailable') from None
                    payload = json.loads(_read_bounded(response, _TOKEN_RESPONSE_LIMIT),
                                         object_pairs_hook=_unique_pairs,
                                         parse_constant=lambda _: (_ for _ in ()).throw(ValueError()))
                    value = payload.get('encodedLocations') if type(payload) is dict else None
                    if type(value) is not str or re.fullmatch(r'0x[0-9A-Fa-f]{1,512}', value) is None:
                        raise DocumentAccessError('invalid regional response') from None
                    content = json.dumps({'encodedLocations':value}, separators=(',', ':')).encode()
                    return _TokenResponse(200, {}, content)
        except Exception:
            pass
        finally:
            self._lookups.end()
        raise DocumentAccessError('regional lookup unavailable') from None

    def __call__(self, url, method='GET', body=None, headers=None, **kwargs):
        if self._worker:
            try:
                if _safe_runtime():
                    return self._lookup(url, method, body, headers, kwargs)
            except BaseException:
                pass
            # Internal failure signal to google-auth; not a claim about provider status.
            return _TokenResponse(400, {}, b'{}')
        if not _safe_runtime():
            raise DocumentAccessError('invalid transport environment') from None
        if url != _TOKEN_URL or method != 'POST' or set(kwargs) - {'timeout'}:
            raise DocumentAccessError('unsupported credential request') from None
        requested = kwargs.get('timeout', self._timeout)
        if type(requested) not in (int, float) or not 0 < requested <= 60:
            raise DocumentAccessError('invalid credential request timeout') from None
        if type(body) is not bytes or len(body) > _TOKEN_RESPONSE_LIMIT:
            raise DocumentAccessError('invalid credential request') from None
        try:
            outbound_headers = requests.structures.CaseInsensitiveDict(headers or {})
            outbound_headers['Accept-Encoding'] = 'identity'
            on_failure = self._lookups.mark_failure if self._lookups is not None else None
            with _owned(self._session.request('POST', url, data=body, headers=outbound_headers,
                                              timeout=min(self._timeout, requested),
                                              allow_redirects=False, stream=True), on_failure) as response:
                if response.url != url or type(response.status_code) is not int or not 100 <= response.status_code <= 599:
                    raise DocumentAccessError('unexpected credential response') from None
                if 300 <= response.status_code < 400:
                    raise DocumentAccessError('credential redirect rejected') from None
                if response.headers.get('Content-Encoding', '').strip().lower() not in ('', 'identity'):
                    raise DocumentAccessError('unsupported credential encoding') from None
                if response.status_code != 200:
                    raise DocumentAccessError('credential response rejected') from None
                content = _read_bounded(response, _TOKEN_RESPONSE_LIMIT)
                if response.status_code == 200:
                    payload = json.loads(content, object_pairs_hook=_unique_pairs,
                                         parse_constant=lambda _: (_ for _ in ()).throw(ValueError()))
                    if type(payload) is not dict:
                        raise DocumentAccessError('invalid credential response') from None
                    token = payload.get('access_token')
                    if (type(token) is not str or not 1 <= len(token) <= 8192
                            or any(ord(c) < 33 or ord(c) > 126 for c in token)):
                        raise DocumentAccessError('invalid credential token') from None
                    if 'scope' in payload and (type(payload['scope']) is not str
                                               or payload['scope'].split() != [_READONLY_SCOPE]):
                        raise DocumentAccessError('invalid credential scope') from None
                return _TokenResponse(response.status_code, dict(response.headers), content)
        except Exception:
            pass
        raise DocumentAccessError('credential request unavailable') from None


def _secure_session(session):
    try:
        if not _safe_runtime() or type(session) is not _DataSession or type(session._auth_request) is not _TokenRequest:
            return False
        if type(session._auth_request._lookups) is not _LookupState:
            return False
        policy = session._auth_request._policy
        if not isinstance(session.credentials, Credentials):
            return False
        if policy is not None:
            if (not _native_creds_ok(session.credentials, policy, _READONLY_SCOPE)
                    or type(session._auth_request._lookups) is not _LookupState):
                return False
        elif (isinstance(session.credentials, CredentialsWithRegionalAccessBoundary)
              or tuple(session.credentials.scopes or ()) != (_READONLY_SCOPE,)):
            return False
        auth = session._auth_request._session
        if (type(auth) is not _AuthSession or session._max_refresh_attempts != 0
                or any(type(item.adapters.get('https://')) is not requests.adapters.HTTPAdapter
                       or item.adapters['https://'].max_retries.total != 0
                       for item in (session, auth))):
            return False
        for item in (session, auth):
            if (item.trust_env is not False or item.verify is not True or item.cert is not None
                    or item.auth is not None or item.proxies or item.params or len(item.cookies)
                    or type(item.cookies.get_policy()) is not _NoCookies
                    or 'Authorization' in item.headers or 'Cookie' in item.headers):
                return False
        hooks = session.hooks.get('response')
        return (type(hooks) is list and len(hooks) == 1 and type(hooks[0]) is _CloseUnauthorized
                and hooks[0]._state is session._auth_request._lookups and auth.hooks.get('response') == [])
    except Exception:
        return False


class AuthorizedDriveTransport:
    def __init__(self, session, *, timeout=20, _factory_token=None):
        if (_factory_token is not _FACTORY_KEY or not _secure_session(session) or type(timeout) not in (int, float)
                or not 0 < timeout <= 60):
            raise DocumentAccessError('invalid transport configuration') from None
        with _CLAIM_LOCK:
            if getattr(session, '_bioplatform_m06_claimed', False):
                raise DocumentAccessError('transport session already owned') from None
            session._bioplatform_m06_claimed = True
        self._session = session
        self._bound_credential = session.credentials
        self._bound_auth_request = session._auth_request
        self._bound_policy = session._auth_request._policy
        self._bound_lookups = session._auth_request._lookups
        self._timeout = timeout
        self._closed = False
        self._close_failed = False
        self._inflight = False
        self._closing = False
        self._lock = threading.RLock()
        self._owns_session = True
        self._owned_auth_session = session._auth_request._session

    def close(self):
        with self._lock:
            if self._inflight or self._closing:
                raise DocumentAccessError('transport close during operation') from None
            self._closing = True
            try:
                return self._close()
            finally:
                self._closing = False

    def _close(self):
        if self._closed:
            if self._close_failed:
                raise DocumentAccessError('transport close failed') from None
            return
        self._close_failed = True
        self._closed = True
        failed = False
        interruption = None
        lookups = self._bound_lookups
        if lookups is not None:
            deadline = time.monotonic() + min(self._timeout, 3)
            try:
                if not lookups.stop(max(0, deadline - time.monotonic())):
                    failed = True
                if self._bound_policy is not None:
                    worker = self._bound_credential._rab_manager.refresh_manager._worker
                    if worker is not None:
                        if worker is threading.current_thread():
                            failed = True
                        else:
                            worker.join(max(0, deadline - time.monotonic()))
                            if worker.is_alive():
                                failed = True
            except Exception:
                failed = True
            except BaseException as exc:
                failed = True
                interruption = exc
        for session in (self._session, self._owned_auth_session):
            if session is None:
                continue
            try:
                session.close()
            except Exception:
                failed = True
            except BaseException as exc:
                failed = True
                if interruption is None:
                    interruption = exc
        if not failed:
            self._close_failed = False
            return
        if interruption is not None:
            raise interruption from None
        raise DocumentAccessError('transport close failed') from None

    def get(self, path, *, params, max_bytes):
        return self._request(path, params=params, max_bytes=max_bytes)

    def stream_to(self, path, *, params, max_bytes, write):
        if not callable(write):
            raise DocumentAccessError('invalid stage writer') from None
        return self._request(path, params=params, max_bytes=max_bytes, write=write)

    def _request(self, path, *, params, max_bytes, write=None):
        with self._lock:
            if self._inflight:
                raise DocumentAccessError('reentrant transport request') from None
            self._inflight = True
            try:
                return self._get(path, params=params, max_bytes=max_bytes, write=write)
            finally:
                self._inflight = False

    def _validate_session(self):
        if (self._closed or not _secure_session(self._session)
                or self._session.credentials is not self._bound_credential
                or self._session._auth_request is not self._bound_auth_request
                or self._bound_auth_request._session is not self._owned_auth_session
                or self._bound_auth_request._policy is not self._bound_policy
                or self._bound_auth_request._lookups is not self._bound_lookups):
            raise DocumentAccessError('invalid transport configuration') from None

    def _get(self, path, *, params, max_bytes, write=None):
        self._validate_session()
        if type(path) is not str or re.fullmatch(r'files(?:/[A-Za-z0-9_-]{1,256}(?:/(?:export|permissions))?)?', path) is None:
            raise DocumentAccessError('unsupported Drive resource') from None
        if type(max_bytes) is not int or not 1 <= max_bytes <= 64 * 1024 * 1024:
            raise DocumentAccessError('invalid response limit') from None
        if type(params) is not dict or any(type(k) is not str or type(v) is not str or len(v) > 8192 for k, v in params.items()):
            raise DocumentAccessError('invalid Drive parameters') from None
        try:
            url = 'https://www.googleapis.com/drive/v3/' + path
            if params:
                url += '?' + urlencode(params)
            policy = self._bound_auth_request._policy
            if policy is not None:
                self._session.credentials.before_request(self._bound_auth_request, 'GET', url, {})
                deadline = time.monotonic() + policy.lookup_wait
                while not _boundary_ready(self._session.credentials):
                    remaining = deadline - time.monotonic()
                    if remaining <= 0:
                        raise DocumentAccessError('regional boundary unavailable') from None
                    time.sleep(min(remaining, 0.01))
                if time.monotonic() >= deadline:
                    raise DocumentAccessError('regional boundary unavailable') from None
            lookups = self._bound_auth_request._lookups
            on_failure = lookups.mark_failure if lookups is not None else None
            with _owned(self._session.request('GET', url, headers={'Accept-Encoding':'identity'},
                                              timeout=self._timeout,
                                              allow_redirects=False, stream=True), on_failure) as response:
                if response.status_code != 200 or response.url != url:
                    raise DocumentAccessError('unexpected response') from None
                encoding = response.headers.get('Content-Encoding', '').strip().lower()
                if encoding not in ('', 'identity'):
                    raise DocumentAccessError('unsupported content encoding') from None
                regional_header = response.request.headers.get('x-allowed-locations') if policy is not None else None
                def validate():
                    # User writers and response readers may change shared state.
                    # These sequential checks are not an atomic provider/sink boundary.
                    self._validate_session()
                    if policy is not None and (
                            response.request.headers.get('x-allowed-locations') != regional_header
                            or not _boundary_ready(self._bound_credential, {'x-allowed-locations':regional_header})):
                        raise DocumentAccessError('regional boundary unavailable') from None
                if write is None:
                    return _read_bounded(response, max_bytes, validate)
                return _stream_bounded(response, max_bytes, write, validate)
        except Exception:
            pass
        raise DocumentAccessError('Drive request failed or response rejected') from None


def create_isolated_transport(credentials, *, timeout=20, regional_policy=None):
    """Build two in-memory sessions for one supplied, already trusted identity."""
    if (not _safe_runtime() or not isinstance(credentials, Credentials)
            or type(timeout) not in (int, float)
            or not 0 < timeout <= 60):
        raise DocumentAccessError('invalid transport configuration or unqualified regional policy') from None
    native = regional_policy is not None
    if native:
        native_ok = False
        try:
            native_ok = (_native_creds_ok(credentials, regional_policy, _DRIVE_SCOPE)
                         and credentials.regional_access_boundary is None
                         and credentials.regional_access_boundary_expiry is None)
        except Exception:
            pass
        if not native_ok:
            raise DocumentAccessError('invalid regional identity') from None
    elif isinstance(credentials, CredentialsWithRegionalAccessBoundary):
        raise DocumentAccessError('unqualified regional policy') from None
    auth_session = None
    data_session = None
    interruption = None
    try:
        if tuple(credentials.scopes or ()) != (_DRIVE_SCOPE,):
            raise DocumentAccessError('invalid credential scope') from None
        dedicated = credentials.with_scopes([_READONLY_SCOPE])
        if (not isinstance(dedicated, Credentials) or dedicated is credentials
                or tuple(credentials.scopes or ()) != (_DRIVE_SCOPE,)
                or tuple(dedicated.scopes or ()) != (_READONLY_SCOPE,)
                or dedicated.token is not None):
            raise DocumentAccessError('invalid credential copy') from None
        if native:
            if (not _native_creds_ok(dedicated, regional_policy, _READONLY_SCOPE)
                    or dedicated.regional_access_boundary is not None
                    or dedicated.regional_access_boundary_expiry is not None):
                raise DocumentAccessError('invalid regional credential copy') from None
        elif isinstance(dedicated, CredentialsWithRegionalAccessBoundary):
            raise DocumentAccessError('unqualified regional policy') from None
        auth_session = _AuthSession()
        auth_session.trust_env = False
        auth_session.cookies = requests.cookies.RequestsCookieJar(policy=_NoCookies())
        auth_session.mount('https://', requests.adapters.HTTPAdapter(max_retries=0))
        lookups = _LookupState()
        data_session = _DataSession(dedicated, max_refresh_attempts=0,
                                    auth_request=_TokenRequest(auth_session, timeout,
                                                               regional_policy, lookups))
        data_session.trust_env = False
        data_session.cookies = requests.cookies.RequestsCookieJar(policy=_NoCookies())
        data_session.hooks['response'].append(_CloseUnauthorized(lookups))
        transport = AuthorizedDriveTransport(data_session, timeout=timeout, _factory_token=_FACTORY_KEY)
        return transport
    except BaseException as active:
        interruption = active if not isinstance(active, Exception) else None
        for session in (data_session, auth_session):
            if session is not None:
                try:
                    session.close()
                except BaseException as closing:
                    if interruption is None and not isinstance(closing, Exception):
                        interruption = closing
    if interruption is not None:
        interruption.__context__ = None
        raise interruption from None
    raise DocumentAccessError('invalid transport configuration') from None
