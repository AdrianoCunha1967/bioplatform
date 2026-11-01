"""Scope-checked reads and prepared output proposals; no write/dispatch operation."""
import base64
from dataclasses import asdict, dataclass
from datetime import UTC, datetime, timedelta
import hashlib
import re

from integrations.common import ContractError, canonical_json, make_effect_intent, parse_json
from .models import (AccessDependency, DocumentCapture, DocumentInspection, DocumentRead, DocumentRef, EvidenceResult,
                     EvidenceSpan, SearchHit, SearchPage, mime_type, source_id, text)
from .policy import DocumentPolicy
from .transport import DocumentAccessError

_FOLDER = 'application/vnd.google-apps.folder'
_SHORTCUT = 'application/vnd.google-apps.shortcut'
_EXPORTS = {
    'application/vnd.google-apps.document': 'text/plain',
    'application/vnd.google-apps.spreadsheet': 'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet',
    'application/vnd.google-apps.presentation': 'application/pdf',
}
_BLOBS = frozenset({
    'application/pdf', 'application/octet-stream', 'application/zip',
    'text/plain', 'text/csv', 'text/html', 'application/json',
    'image/jpeg', 'image/png', 'image/tiff', 'image/webp',
    'audio/mpeg', 'audio/mp4', 'audio/wav', 'audio/x-wav', 'audio/ogg',
    'video/mp4', 'video/webm',
    'application/vnd.openxmlformats-officedocument.wordprocessingml.document',
    'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet',
    'application/vnd.openxmlformats-officedocument.presentationml.presentation',
})
_FIELDS = ('id,name,version,mimeType,parents,trashed,driveId,capabilities(canDownload),'
           'shortcutDetails(targetId,targetMimeType),'
           'permissions(id,type,role,deleted,allowFileDiscovery,permissionDetails(inherited,inheritedFrom,permissionType,role))')


@dataclass
class _Derivative:
    requested_source_id: str
    reference: DocumentRef
    dependencies: tuple[AccessDependency, ...]
    binding_sha256: str
    valid: bool = True


class _CaptureCollision(Exception):
    pass


class DriveDocuments:
    """One trusted consumer and immutable policy per instance; no ACL decision cache.

    Transport/extractor/clock are construction dependencies of the trusted runtime,
    never arguments accepted from an agent request. Instances are synchronous and
    not thread-safe. Dependency invalidation is process-local, not a durable catalog.
    """
    def __init__(self, policy, transport, *, extractor=None, clock=None):
        if type(policy) is not DocumentPolicy or not callable(getattr(transport, 'get', None)):
            raise DocumentAccessError('invalid document consumer configuration')
        if extractor is not None and not callable(extractor):
            raise DocumentAccessError('invalid trusted extractor')
        self._policy = policy
        self._transport = transport
        self._extractor = extractor
        self._clock = clock if clock is not None else lambda: datetime.now(UTC)
        self._observed = {}
        self._derivatives = {}
        self._captures = {}
        self._capture_requests = {}
        self._invalid_captures = set()

    def _invalidate(self, identity, *, captures=False):
        for derivative in self._derivatives.values():
            if any(item.source_id == identity for item in derivative.dependencies):
                derivative.valid = False
        if captures:
            for ref, dependencies in tuple(self._captures.items()):
                if any(item.source_id == identity for item in dependencies):
                    self._invalid_captures.add(ref)
                    self._captures.pop(ref, None)
                    self._capture_requests.pop(ref, None)

    def _json(self, path, params):
        try:
            raw = self._transport.get(path, params=params, max_bytes=1_048_576)
            if type(raw) is not bytes:
                raise DocumentAccessError('invalid transport response')
            return parse_json(raw)
        except Exception:
            raise DocumentAccessError('Drive metadata unavailable or invalid') from None

    def _permissions(self, identity):
        # Shared Drive files omit inline permissions. Snapshot their paginated ACL
        # separately, with a hard bound; inaccessible/oversized ACLs fail closed.
        permissions, seen = [], set()
        token = None
        for _ in range(10):
            params = {'fields': 'nextPageToken,permissions(id,type,role,deleted,allowFileDiscovery,permissionDetails(inherited,inheritedFrom,permissionType,role))',
                      'supportsAllDrives': 'true', 'pageSize': '100'}
            if token is not None:
                params['pageToken'] = token
            data = self._json('files/' + identity + '/permissions', params)
            if type(data) is not dict or type(data.get('permissions')) is not list or len(data['permissions']) > 100:
                raise DocumentAccessError('invalid ACL page')
            for entry in data['permissions']:
                if type(entry) is not dict or not all(type(entry.get(key)) is str and entry[key] for key in ('id', 'type', 'role')):
                    raise DocumentAccessError('invalid ACL entry')
            permissions.extend(data['permissions'])
            token = data.get('nextPageToken')
            if token is None:
                return sorted(permissions, key=canonical_json)
            if type(token) is not str or not token or len(token) > 4096 or token in seen:
                raise DocumentAccessError('invalid ACL cursor')
            seen.add(token)
        raise DocumentAccessError('ACL exceeds snapshot limit')

    def _metadata(self, identity):
        try:
            source_id(identity)
            meta = self._json('files/' + identity, {'fields': _FIELDS, 'supportsAllDrives': 'true'})
            if type(meta) is not dict or meta.get('id') != identity:
                raise DocumentAccessError('invalid file metadata')
            if meta.get('trashed') is not False:
                raise DocumentAccessError('file is unavailable')
            mime_type(meta.get('mimeType'))
            text(meta.get('name'), 'file name', 32768)
            if type(meta.get('version')) is not str or re.fullmatch(r'[0-9]+', meta['version']) is None:
                raise DocumentAccessError('file revision unavailable')
            parents = meta.get('parents', [])
            if type(parents) is not list or len(parents) > 1:
                raise DocumentAccessError('unsupported ancestry')
            for parent in parents:
                source_id(parent)
            drive = meta.get('driveId')
            if drive is not None and drive not in self._policy.shared_drive_ids:
                raise DocumentAccessError('shared drive is outside policy')
            if drive is not None or 'permissions' not in meta:
                meta['permissions'] = self._permissions(identity)
            if type(meta['permissions']) is not list:
                raise DocumentAccessError('invalid source ACL')
            # Treat the outer list as unordered for snapshot comparison while
            # preserving entries and multiplicity; provider semantics need review.
            meta['permissions'] = sorted(meta['permissions'], key=canonical_json)
            digest = hashlib.sha256(canonical_json(meta)).hexdigest()
            if identity in self._observed and self._observed[identity] != digest:
                self._invalidate(identity, captures=True)
            self._observed[identity] = digest
            return meta, AccessDependency(identity, meta['version'], digest)
        except Exception:
            self._invalidate(identity, captures=True)
            raise DocumentAccessError('source access denied or metadata unavailable') from None

    def _walk(self, identity):
        dependencies = {}
        first = None
        expected_drive = None
        allowed_subtree_reached = not self._policy.subtree_root_ids
        checked_roots = set()
        for _ in range(self._policy.max_ancestry_depth):
            if identity in dependencies:
                raise DocumentAccessError('cyclic source ancestry')
            meta, dependency = self._metadata(identity)
            if first is None:
                first = meta
                expected_drive = meta.get('driveId')
            elif meta.get('driveId') != expected_drive:
                raise DocumentAccessError('source ancestry crosses drive boundary')
            elif meta['mimeType'] != _FOLDER:
                raise DocumentAccessError('invalid source ancestor')
            dependencies[identity] = dependency
            if identity in self._policy.subtree_root_ids and meta['mimeType'] == _FOLDER:
                allowed_subtree_reached = True
            if identity in self._policy.root_ids:
                if allowed_subtree_reached:
                    return first, dependencies
                checked_roots.add(identity)
                if len(checked_roots) == len(self._policy.root_ids):
                    raise DocumentAccessError('source is outside permitted subtrees')
            parents = meta.get('parents', [])
            if not parents:
                raise DocumentAccessError('source is outside policy roots')
            identity = parents[0]
        raise DocumentAccessError('source ancestry exceeds policy limit')

    def _resolve(self, identity):
        try:
            original, deps = self._walk(identity)
            effective = original
            if original['mimeType'] == _SHORTCUT:
                details = original.get('shortcutDetails')
                if type(details) is not dict:
                    raise DocumentAccessError('invalid shortcut')
                target = details.get('targetId')
                source_id(target)
                effective, target_deps = self._walk(target)
                if effective['mimeType'] in (_SHORTCUT, _FOLDER):
                    raise DocumentAccessError('unsupported shortcut target')
                for key, dependency in target_deps.items():
                    if key in deps and deps[key] != dependency:
                        raise DocumentAccessError('ancestry changed while resolving shortcut')
                    deps[key] = dependency
            return original, effective, tuple(deps[key] for key in sorted(deps))
        except Exception:
            raise DocumentAccessError('source access denied or changed') from None

    @staticmethod
    def _download_allowed(meta):
        capability = meta.get('capabilities')
        if type(capability) is not dict or capability.get('canDownload') is not True:
            raise DocumentAccessError('source download is not permitted')

    def _verify_snapshot(self, identity, dependencies):
        _, effective, current = self._resolve(identity)
        self._download_allowed(effective)
        expected = {item.source_id: item for item in dependencies}
        observed = {item.source_id: item for item in current}
        # Additional dependencies preserve shortcut provenance from the original
        # capture even when the reference names its effective target. Rechecking
        # every old edge and root snapshot establishes that original path again.
        for key in expected.keys() - observed.keys():
            _, observed[key] = self._metadata(key)
        if observed != expected:
            self._invalidate(identity, captures=True)
            raise DocumentAccessError('source changed during operation')

    def _clock_string(self):
        now = self._clock()
        if not isinstance(now, datetime) or now.tzinfo is None or now.utcoffset() != timedelta(0):
            raise DocumentAccessError('capture clock must return aware UTC')
        return now.isoformat().replace('+00:00', 'Z')

    def _prepare_read(self, source_id_value):
        """Shared policy/path/MIME resolution for inspection and both read APIs."""
        _, effective, dependencies = self._resolve(source_id_value)
        self._download_allowed(effective)
        identity, mime = effective['id'], effective['mimeType']
        if mime in _EXPORTS:
            content_mime = _EXPORTS[mime]
            path, params, limit = 'files/' + identity + '/export', {'mimeType': content_mime}, self._policy.export_limit
        elif mime in _BLOBS:
            content_mime = mime
            path, params, limit = 'files/' + identity, {'alt': 'media', 'supportsAllDrives': 'true'}, self._policy.blob_limit
        else:
            raise DocumentAccessError('unsupported source content type')
        inspection = DocumentInspection(
            source_id_value, identity, effective['version'], mime, content_mime,
            self._policy.tenant_id, self._policy.company_id, self._policy.project_id,
            self._policy.access_policy_id, dependencies)
        return inspection, path, params, limit

    def inspect_document(self, source_id_value):
        """Inspect scoped source metadata without reading or returning content."""
        try:
            inspection, _, _, _ = self._prepare_read(source_id_value)
            self._verify_snapshot(source_id_value, inspection.dependencies)
            return inspection
        except Exception:
            raise DocumentAccessError('document unavailable, denied or changed') from None

    def _reference(self, inspection, digest):
        return DocumentRef('google_drive', inspection.effective_source_id, inspection.revision,
            digest, inspection.content_mime, inspection.company_id, inspection.project_id,
            inspection.access_policy_id, self._clock_string())

    def _check_capture_collision(self, ref, inspection):
        previous = self._captures.get(ref)
        if ref in self._invalid_captures:
            raise _CaptureCollision()
        if previous is not None and (previous != inspection.dependencies
                or self._capture_requests.get(ref) != inspection.requested_source_id):
            self._invalid_captures.add(ref)
            self._captures.pop(ref, None)
            self._capture_requests.pop(ref, None)
            self._invalidate(ref.source_id)
            raise _CaptureCollision()

    def _record_capture(self, ref, inspection):
        self._captures[ref] = inspection.dependencies
        self._capture_requests[ref] = inspection.requested_source_id

    def get_document(self, source_id_value):
        """Legacy materialized read, preserving actual DocumentRead.content."""
        media_started = False
        try:
            inspection, path, params, limit = self._prepare_read(source_id_value)
            media_started = True
            try:
                content = self._transport.get(path, params=params, max_bytes=limit)
                if type(content) is not bytes or len(content) > limit:
                    raise DocumentAccessError('invalid or oversized content response')
            except Exception:
                if inspection.effective_source_id != source_id_value:
                    self._invalidate(inspection.effective_source_id, captures=True)
                raise
            self._verify_snapshot(source_id_value, inspection.dependencies)
            ref = self._reference(inspection, hashlib.sha256(content).hexdigest())
            self._check_capture_collision(ref, inspection)
            self._record_capture(ref, inspection)
            return DocumentRead(ref, content, source_id_value, inspection.dependencies)
        except _CaptureCollision:
            self._invalidate(source_id_value)
            raise DocumentAccessError('document unavailable, denied or changed') from None
        except Exception:
            if media_started:
                self._invalidate(source_id_value, captures=True)
            raise DocumentAccessError('document unavailable, denied or changed') from None

    def capture_to_sink(self, source_id_value, sink_factory):
        """Capture to a trusted transaction, returning metadata only after commit.

        sink_factory(inspection) must return a private CaptureSink. Neither the
        factory nor stage is request-supplied; the trusted runtime owns its scope,
        storage, quotas and atomic verified commit/abort behavior. No backend is
        installed here. Unsupported streaming transports fail closed, never fall
        back to get(). Calls are synchronous; interruption cannot preempt blocked
        provider/sink I/O. Sequential revalidation is not a provider transaction.
        """
        sink = None
        commit_started = False
        media_started = False
        inspection = None
        try:
            if not callable(sink_factory) or not callable(getattr(self._transport, 'stream_to', None)):
                raise DocumentAccessError('streaming capture unavailable')
            inspection, path, params, limit = self._prepare_read(source_id_value)
            self._verify_snapshot(source_id_value, inspection.dependencies)
            sink = sink_factory(inspection)
            if any(not callable(getattr(sink, method, None)) for method in ('write', 'commit', 'abort')):
                raise DocumentAccessError('invalid capture transaction')
            digest, size = hashlib.sha256(), 0

            def write(chunk):
                nonlocal size
                if type(chunk) is not bytes or not 1 <= len(chunk) <= 65536 or size + len(chunk) > limit:
                    raise DocumentAccessError('invalid or oversized stream')
                written = sink.write(chunk)
                if type(written) is not int or written != len(chunk):
                    raise DocumentAccessError('incomplete capture write')
                digest.update(chunk)
                size += len(chunk)
                return written

            media_started = True
            self._transport.stream_to(path, params=params, max_bytes=limit, write=write)
            ref = self._reference(inspection, digest.hexdigest())
            capture = DocumentCapture(ref, inspection, size)
            self._check_capture_collision(ref, inspection)
            # No publication until the entire original path, ACL and capability
            # have been checked again after the last staged byte.
            self._verify_snapshot(source_id_value, inspection.dependencies)
            commit_started = True
            sink.commit(capture)
            self._record_capture(ref, inspection)
            return capture
        except BaseException as error:
            if media_started:
                self._invalidate(source_id_value, captures=True)
                if inspection.effective_source_id != source_id_value:
                    self._invalidate(inspection.effective_source_id, captures=True)
            if commit_started:
                # Commit may already have published the complete immutable object.
                # Never abort/retry it or claim an exception proves absence.
                raise DocumentAccessError('capture commit outcome unknown; reconciliation required') from None
            if not isinstance(error, Exception):
                raise
            raise DocumentAccessError('stream capture unavailable, denied or changed') from None
        finally:
            if sink is not None and not commit_started:
                try:
                    sink.abort()
                except BaseException:
                    raise DocumentAccessError('capture rollback failed; reconciliation required') from None

    def _check_ref(self, reference):
        if type(reference) is not DocumentRef or (reference.company_id, reference.project_id, reference.access_policy_id) != (
            self._policy.company_id, self._policy.project_id, self._policy.access_policy_id):
            raise DocumentAccessError('reference is outside consumer policy')

    @staticmethod
    def _same_content(left, right):
        return all(getattr(left, name) == getattr(right, name) for name in (
            'source_system', 'source_id', 'revision', 'sha256', 'mime', 'company_id', 'project_id', 'access_policy_id'))

    def _read_ref(self, reference):
        self._check_ref(reference)
        if reference in self._invalid_captures or reference not in self._captures:
            raise DocumentAccessError('reference requires a fresh capture in this consumer')
        original_dependencies = self._captures[reference]
        requested_source_id = self._capture_requests.get(reference)
        if requested_source_id is None:
            raise DocumentAccessError('capture provenance unavailable')
        read = None
        try:
            # Validate the originally requested path (including any shortcut)
            # before fetching the effective target again.
            self._verify_snapshot(requested_source_id, original_dependencies)
            read = self.get_document(requested_source_id)
            if not self._same_content(reference, read.reference):
                raise DocumentAccessError('reference is stale')
            combined = {item.source_id: item for item in original_dependencies}
            for item in read.dependencies:
                if item.source_id in combined and item != combined[item.source_id]:
                    raise DocumentAccessError('reference access path is stale')
                combined[item.source_id] = item
            dependencies = tuple(combined[key] for key in sorted(combined))
            self._verify_snapshot(requested_source_id, dependencies)
            if reference in self._invalid_captures or read.reference in self._invalid_captures:
                raise DocumentAccessError('reference was invalidated')
            self._captures[read.reference] = dependencies
            return DocumentRead(read.reference, read.content, read.requested_source_id, dependencies)
        except Exception:
            # Failures invalidate the issued reference in this consumer; do not
            # let restoring old metadata revive it without a fresh capture.
            refs = {reference}
            if read is not None:
                refs.add(read.reference)
            for stale in refs:
                self._invalid_captures.add(stale)
                self._captures.pop(stale, None)
                self._capture_requests.pop(stale, None)
            self._invalidate(reference.source_id)
            self._invalidate(requested_source_id)
            raise DocumentAccessError('reference unavailable or stale') from None

    def search_documents(self, *, page_token=None, page_size=25):
        """One bounded Drive identifier page, filtered by fresh ancestry metadata.

        Sparse/empty pages can have a next token. No snippets or document bytes.
        A token grants no scope: every hit is checked under this instance's policy.
        """
        if type(page_size) is not int or not 1 <= page_size <= 100:
            raise DocumentAccessError('invalid search page size')
        if page_token is not None and (type(page_token) is not str or not page_token or len(page_token) > 4096):
            raise DocumentAccessError('invalid search page token')
        params = {'q': 'trashed = false', 'fields': 'nextPageToken,files(id)', 'pageSize': str(page_size),
                  'supportsAllDrives': 'true', 'includeItemsFromAllDrives': 'true'}
        if page_token is not None:
            params['pageToken'] = page_token
        data = self._json('files', params)
        if type(data) is not dict or type(data.get('files')) is not list or len(data['files']) > page_size:
            raise DocumentAccessError('invalid search page')
        next_token = data.get('nextPageToken')
        if next_token is not None and (type(next_token) is not str or not next_token or len(next_token) > 4096):
            raise DocumentAccessError('invalid search cursor')
        hits = []
        for item in data['files']:
            if type(item) is not dict or type(item.get('id')) is not str:
                raise DocumentAccessError('invalid search item')
            try:
                original, effective, dependencies = self._resolve(item['id'])
                if effective['mimeType'] == _FOLDER:
                    continue
                # Recheck every ancestry/ACL before releasing source metadata.
                _, _, current = self._resolve(item['id'])
                if current != dependencies:
                    raise DocumentAccessError('search source changed')
                hits.append(SearchHit(original['id'], effective['id'], effective['version'], effective['mimeType'],
                    original['name'], self._policy.company_id, self._policy.project_id, self._policy.access_policy_id))
            except DocumentAccessError:
                continue
        return SearchPage(tuple(hits), next_token)

    def _register(self, identity, read, binding_sha256):
        if identity in self._derivatives:
            existing = self._derivatives[identity]
            if not existing.valid or existing.reference != read.reference or existing.dependencies != read.dependencies or existing.binding_sha256 != binding_sha256:
                raise DocumentAccessError('derivative identifier already registered')
        self._derivatives[identity] = _Derivative(read.requested_source_id, read.reference, read.dependencies, binding_sha256)

    def get_evidence(self, reference):
        """Use a trusted construction-time extractor; no OCR or invented text here."""
        read = self._read_ref(reference)
        if self._extractor is None:
            raise DocumentAccessError('trusted extractor is not connected')
        try:
            extracted = self._extractor(read)
            # Require a bounded materialized collection, never an unbounded iterator.
            if type(extracted) not in (tuple, list) or not 1 <= len(extracted) <= 1000:
                raise DocumentAccessError('invalid evidence collection')
            spans = tuple(extracted)
            for span in spans:
                if type(span) is not EvidenceSpan or span.document != read.reference:
                    raise DocumentAccessError('evidence is bound to a different document capture')
            payload = [span.to_record() for span in spans]
            encoded = canonical_json(payload)
            self._verify_snapshot(read.requested_source_id, read.dependencies)
            derivative_id = 'evidence:' + hashlib.sha256(encoded).hexdigest()
            self._register(derivative_id, read, hashlib.sha256(encoded).hexdigest())
            return EvidenceResult(spans, derivative_id)
        except Exception:
            self._invalidate(read.reference.source_id)
            raise DocumentAccessError('evidence unavailable, invalid or source changed') from None

    def submit_output(self, reference, *, destination_id, content, content_mime,
                      intent_id, idempotency_key, procedure_version, now):
        """Prepare the common EffectIntent only. There is no caller approval input."""
        self._check_ref(reference)
        if destination_id not in self._policy.output_policy.destination_ids:
            raise DocumentAccessError('output destination is outside policy')
        if type(content) is not bytes or len(content) > 512 * 1024:
            raise DocumentAccessError('output content exceeds proposal limit')
        mime_type(content_mime)
        read = self._read_ref(reference)
        if destination_id in {item.source_id for item in read.dependencies}:
            raise DocumentAccessError('original source is read-only')
        payload = {'source': asdict(read.reference),
                   'source_dependencies': [asdict(item) for item in read.dependencies],
                   'destination_id': destination_id, 'company_id': self._policy.company_id,
                   'project_id': self._policy.project_id,
                   'output': {'mime': content_mime, 'sha256': hashlib.sha256(content).hexdigest(),
                              'content_base64': base64.b64encode(content).decode('ascii')}}
        intent = make_effect_intent(intent_id=intent_id, tenant_id=self._policy.tenant_id,
            operation_type='drive.submit_output', idempotency_key=idempotency_key,
            payload=payload, procedure_version=procedure_version, now=now)
        self._verify_snapshot(read.requested_source_id, read.dependencies)
        self._register(intent_id, read, intent['payload_sha256'])
        return intent

    def registered_output_is_current(self, *, intent_id, tenant_id, binding_sha256, company_id, project_id, access_policy_id):
        """Recheck a registered proposal; process-local snapshot, not permission to dispatch.

        Call only from a trusted admission service. This may read through the
        configured document transport and invalidate local derivative state. It does
        not authenticate the caller, serialize policy changes, persist evidence,
        or dispatch a business action.
        """
        values = (intent_id, tenant_id, binding_sha256, company_id, project_id, access_policy_id)
        if any(type(value) is not str or not value for value in values):
            return False
        derivative = self._derivatives.get(intent_id)
        if derivative is None or not derivative.valid or derivative.binding_sha256 != binding_sha256:
            return False
        if tenant_id != self._policy.tenant_id:
            return False
        ref = derivative.reference
        if (company_id, project_id, access_policy_id) != (ref.company_id, ref.project_id, ref.access_policy_id):
            return False
        return self.is_derivative_current(intent_id) is True

    def is_derivative_current(self, derivative_id):
        """Revalidate every dependency; once invalid, a derivative stays invalid."""
        derivative = self._derivatives.get(derivative_id)
        if derivative is None or not derivative.valid:
            return False
        try:
            self._verify_snapshot(derivative.requested_source_id, derivative.dependencies)
            return derivative.valid
        except DocumentAccessError:
            derivative.valid = False
            return False
