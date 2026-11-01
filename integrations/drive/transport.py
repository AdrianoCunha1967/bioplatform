"""Bounded, GET-only Google Drive v3 transport. No credential discovery or logging."""
import re
from urllib.parse import urlencode
from urllib.request import HTTPRedirectHandler, Request, build_opener


class DocumentAccessError(ValueError):
    """Sanitized fail-closed document boundary error."""


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


class DriveHTTPTransport:
    """Construct only in a trusted consumer; supplier and opener are private dependencies.

    The optional opener is a testing seam, not a caller-selected network plugin.
    The default opener refuses redirects before credentials can be forwarded.
    """
    def __init__(self, token_supplier, *, timeout=20, opener=None):
        if not callable(token_supplier) or type(timeout) not in (int, float) or not 0 < timeout <= 60:
            raise DocumentAccessError('invalid transport configuration')
        self._token_supplier = token_supplier
        self._timeout = timeout
        self._opener = opener if opener is not None else build_opener(NoRedirect())

    def get(self, path, *, params, max_bytes):
        """Legacy materialized read; shares all HTTP checks with streaming."""
        chunks = []

        def collect(chunk):
            chunks.append(chunk)
            return len(chunk)

        self._request_to(path, params=params, max_bytes=max_bytes, write=collect)
        return b''.join(chunks)

    def stream_to(self, path, *, params, max_bytes, write):
        """Write bounded chunks to a trusted private stage; never commit it.

        A transport overriding get may enforce an additional regional or policy
        boundary. It must implement its own qualified streaming path explicitly.
        Inheriting this method must not silently bypass that boundary.
        """
        if getattr(self.get, '__func__', None) is not DriveHTTPTransport.get:
            raise DocumentAccessError('transport streaming requires explicit qualification')
        self._request_to(path, params=params, max_bytes=max_bytes, write=write)

    def _request_to(self, path, *, params, max_bytes, write):
        if type(path) is not str or re.fullmatch(r'files(?:/[A-Za-z0-9_-]{1,256}(?:/(?:export|permissions))?)?', path) is None:
            raise DocumentAccessError('unsupported Drive resource')
        if type(max_bytes) is not int or not 1 <= max_bytes <= 64 * 1024 * 1024:
            raise DocumentAccessError('invalid response limit')
        if type(params) is not dict or any(type(k) is not str or type(v) is not str or len(v) > 8192 for k, v in params.items()):
            raise DocumentAccessError('invalid Drive parameters')
        if not callable(write):
            raise DocumentAccessError('invalid stage writer')
        url = 'https://www.googleapis.com/drive/v3/' + path
        if params:
            url += '?' + urlencode(params)
        try:
            secret = self._token_supplier()
            if type(secret) is not str or not secret or any(ord(c) <= 32 or ord(c) > 126 for c in secret):
                raise DocumentAccessError('credential unavailable')
            request = Request(url, headers={'Authorization': 'Bearer ' + secret}, method='GET')
            with self._opener.open(request, timeout=self._timeout) as response:
                if response.getcode() != 200 or response.geturl() != url:
                    raise DocumentAccessError('unexpected Drive response')
                size = 0
                while True:
                    read_size = min(65536, max_bytes - size + 1)
                    chunk = response.read(read_size)
                    if type(chunk) is not bytes or len(chunk) > read_size:
                        raise DocumentAccessError('invalid stream chunk')
                    if not chunk:
                        break
                    size += len(chunk)
                    if size > max_bytes:
                        raise DocumentAccessError('response exceeds byte limit')
                    written = write(chunk)
                    if type(written) is not int or written != len(chunk):
                        raise DocumentAccessError('incomplete stage write')
        except Exception:
            # Provider/supplier exceptions can contain token, URL, headers and body.
            # Do not retain their textual details or expose chained tracebacks.
            raise DocumentAccessError('Drive request failed or response rejected') from None
