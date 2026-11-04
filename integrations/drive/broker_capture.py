"""Fail-closed broker adapter seam for the private M06 capture operation.

This module is an offline integration candidate. It deliberately has no concrete
authority provider, PostgreSQL connection, credentials, or storage backend.
Those must be supplied by a separately qualified trusted runtime.
"""
from dataclasses import dataclass, field
from datetime import UTC, datetime
from contextlib import contextmanager
from functools import wraps
import re
from threading import Lock
from uuid import UUID, uuid4
from typing import Protocol

from integrations.drive.documents import DriveDocuments
from integrations.drive.models import (CaptureSink, DocumentCapture, DocumentInspection,
                                       source_id as validate_source_id, text as validate_text)
from integrations.drive.policy import DocumentPolicy


class BrokerCaptureError(RuntimeError):
    """Sanitized error; never carries payload, token, URL, or provider details."""


_OPERATION = 'drive.capture_to_sink'


def _serialized(method):
    @wraps(method)
    def guarded(self, *args, **kwargs):
        if not self._operation_lock.acquire(blocking=False):
            raise BrokerCaptureError('another operation is active in this capture consumer')
        try:
            return method(self, *args, **kwargs)
        finally:
            self._operation_lock.release()
    return guarded


def _expiry_datetime(value):
    if isinstance(value, datetime):
        if value.tzinfo is None or value.utcoffset() != UTC.utcoffset(value):
            raise BrokerCaptureError('authorization expiry must be UTC')
        return value.astimezone(UTC)
    if type(value) is str:
        try:
            parsed = datetime.fromisoformat(value)
        except ValueError:
            raise BrokerCaptureError('authorization expiry is invalid') from None
        if parsed.tzinfo is None or parsed.utcoffset() != UTC.utcoffset(parsed):
            raise BrokerCaptureError('authorization expiry must be UTC')
        return parsed.astimezone(UTC)
    raise BrokerCaptureError('authorization expiry is invalid')


def _expiry_key(value):
    return _expiry_datetime(value).isoformat()


def _attempt_version_binding_matches(authorization, attempt):
    return (type(attempt) is dict
            and type(authorization.intent_version) is int
            and type(attempt.get('authorized_version')) is int
            and attempt.get('authorized_version') == authorization.intent_version
            and type(attempt.get('dispatch_version')) is int
            and attempt.get('dispatch_version') == authorization.intent_version + 1)


def _is_safe_opaque_reference(value):
    if (type(value) is not str or not 1 <= len(value) <= 512
            or re.fullmatch(r'[A-Za-z0-9._/-]+', value) is None):
        return False
    parts = value.split('.')
    if (len(parts) == 3 and all(re.fullmatch(r'[A-Za-z0-9_-]+', part) for part in parts)
            and all(len(part) >= 8 for part in parts)):
        return False
    return True


@dataclass(frozen=True)
class CaptureAuthorization:
    """Canonical binding returned only by the trusted native-authority adapter."""
    tenant_id: str
    intent_id: str
    operation_type: str
    idempotency_key: str
    payload_sha256: str
    procedure_version: str
    authorization_ref: str
    authorization_expires_at: datetime | str | None
    intent_version: int
    authorized_identity_email: str
    source_id: str
    source_revision: str
    company_id: str
    project_id: str
    access_policy_id: str
    region: str

    def __post_init__(self):
        try:
            if (type(self.intent_id) is not str
                    or str(UUID(self.intent_id)) != self.intent_id
                    or type(self.tenant_id) is not str
                    or re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9_.:-]{0,127}', self.tenant_id) is None
                    or self.operation_type != _OPERATION
                    or type(self.intent_version) is not int or self.intent_version < 0
                    or type(self.payload_sha256) is not str
                    or re.fullmatch(r'[0-9a-f]{64}', self.payload_sha256) is None
                    or type(self.source_revision) is not str
                    or re.fullmatch(r'[0-9]+', self.source_revision) is None):
                raise ValueError
            validate_source_id(self.source_id)
            for field_name, maximum in (
                    ('idempotency_key', 256), ('procedure_version', 128),
                    ('authorization_ref', 256), ('authorized_identity_email', 320),
                    ('company_id', 128), ('project_id', 128),
                    ('access_policy_id', 128), ('region', 128)):
                validate_text(getattr(self, field_name), field_name, maximum)
            _expiry_datetime(self.authorization_expires_at)
        except BrokerCaptureError:
            raise
        except Exception:
            raise BrokerCaptureError('invalid native authorization binding') from None

    def ledger_binding(self):
        return {
            'tenant_id': self.tenant_id,
            'intent_id': self.intent_id,
            'operation_type': self.operation_type,
            'idempotency_key': self.idempotency_key,
            'payload_sha256': self.payload_sha256,
            'procedure_version': self.procedure_version,
            'authorization_ref': self.authorization_ref,
            'authorization_expires_at': self.authorization_expires_at,
        }


@dataclass(frozen=True)
class PrivateCommitEvidence:
    """Opaque positive evidence returned by a qualified sink after same-key commit."""
    attempt_id: str
    object_id: str
    source_id: str
    source_revision: str
    content_sha256: str
    size_bytes: int
    storage_version: str
    evidence_ref: str

    def __post_init__(self):
        try:
            if type(self.attempt_id) is not str or str(UUID(self.attempt_id)) != self.attempt_id:
                raise ValueError
        except (TypeError, ValueError, AttributeError):
            raise BrokerCaptureError('invalid sink evidence')
        validate_source_id(self.source_id)
        if type(self.source_revision) is not str or re.fullmatch(r'[0-9]+', self.source_revision) is None:
            raise BrokerCaptureError('invalid sink evidence')
        if type(self.content_sha256) is not str or re.fullmatch(r'[0-9a-f]{64}', self.content_sha256) is None:
            raise BrokerCaptureError('invalid sink evidence')
        if type(self.size_bytes) is not int or not 0 <= self.size_bytes <= 64 * 1024 * 1024:
            raise BrokerCaptureError('invalid sink evidence')
        for field in ('object_id', 'storage_version', 'evidence_ref'):
            if not _is_safe_opaque_reference(getattr(self, field)):
                raise BrokerCaptureError('invalid opaque sink reference')


class NativeAuthority(Protocol):
    """Read native authority, not caller input.

    A concrete provider must prove that the native effect payload/hash binds the
    authorized source id/revision and regional identity. This protocol does not
    infer that relationship from the fields supplied by an implementation.
    """
    def load_authorized(self, intent_id: str) -> CaptureAuthorization: ...

    def revalidate(self, authorization: CaptureAuthorization,
                   inspection: DocumentInspection) -> bool: ...


class AttemptLedger(Protocol):
    """Trusted wrapper around integrations.common.attempt_ledger."""
    def load_current(self, authorization: CaptureAuthorization) -> dict: ...

    def reserve(self, authorization: CaptureAuthorization, attempt_id: str) -> dict: ...

    def finish(self, authorization: CaptureAuthorization, attempt_id: str,
               state: str, evidence: PrivateCommitEvidence | None) -> dict: ...


class PostgresAttemptLedger:
    """Trusted adapter over the reviewed common ledger; opens no connection at init."""
    def __init__(self, *, connection_factory, implementation_version, clock=None):
        if not callable(connection_factory):
            raise BrokerCaptureError('trusted ledger connection factory unavailable')
        if (type(implementation_version) is not str
                or re.fullmatch(r'[A-Za-z0-9._+-]{1,128}', implementation_version) is None):
            raise BrokerCaptureError('invalid implementation version label')
        self._connection_factory = connection_factory
        self._implementation_version = implementation_version
        self._clock = clock or (lambda: datetime.now(UTC))
        if not callable(self._clock):
            raise BrokerCaptureError('trusted UTC clock unavailable')

    @contextmanager
    def _connection(self):
        try:
            connection = self._connection_factory()
        except Exception:
            raise BrokerCaptureError('ledger connection unavailable') from None
        try:
            yield connection
        finally:
            try:
                connection.close()
            except Exception:
                raise BrokerCaptureError('ledger connection close failed; reconcile the same attempt') from None

    def load_current(self, authorization):
        try:
            from integrations.common import attempt_ledger
            with self._connection() as connection:
                return attempt_ledger.snapshot(connection, tenant_id=authorization.tenant_id,
                                               intent_id=authorization.intent_id)
        except BrokerCaptureError:
            raise
        except Exception:
            raise BrokerCaptureError('ledger read failed; retain the same attempt') from None

    def reserve(self, authorization, attempt_id):
        try:
            from integrations.common import attempt_ledger
            with self._connection() as connection:
                return attempt_ledger.claim(connection, binding=authorization.ledger_binding(),
                    expected_version=authorization.intent_version, attempt_id=attempt_id)
        except BrokerCaptureError:
            raise
        except Exception:
            raise BrokerCaptureError('attempt reservation unconfirmed; reconcile the same attempt') from None

    def finish(self, authorization, attempt_id, state, evidence):
        if state not in ('confirmed', 'outcome_unknown'):
            raise BrokerCaptureError('unsupported ledger result state')
        if state == 'confirmed':
            if (type(evidence) is not PrivateCommitEvidence
                    or evidence.attempt_id != attempt_id
                    or evidence.source_id != authorization.source_id
                    or evidence.source_revision != authorization.source_revision):
                raise BrokerCaptureError('positive same-attempt evidence required')
            external_refs = [{'system': 'private_capture_sink', 'id': evidence.object_id}]
            evidence_refs = [evidence.evidence_ref]
            version_refs = {'source_id': evidence.source_id,
                'source_revision': evidence.source_revision,
                'content_sha256': evidence.content_sha256,
                'size_bytes': evidence.size_bytes,
                'storage_version': evidence.storage_version}
        else:
            if evidence is not None:
                raise BrokerCaptureError('unknown result cannot claim positive evidence')
            external_refs, evidence_refs, version_refs = [], [], {}
        try:
            now = self._clock()
            if not isinstance(now, datetime) or now.tzinfo is None or now.utcoffset() != UTC.utcoffset(now):
                raise BrokerCaptureError('trusted UTC clock unavailable')
            from integrations.common import attempt_ledger
            with self._connection() as connection:
                current = attempt_ledger.snapshot(connection, tenant_id=authorization.tenant_id,
                                                   intent_id=authorization.intent_id)
                active = current.get('attempt') if type(current) is dict else None
                effect = current.get('effect') if type(current) is dict else None
                head = current.get('head') if type(current) is dict else None
                binding = authorization.ledger_binding()
                if (type(active) is not dict or type(effect) is not dict or type(head) is not dict
                        or active.get('attempt_id') != attempt_id
                        or head.get('active_attempt_id') != attempt_id
                        or effect.get('state') != active.get('state')
                        or effect.get('version') != active.get('current_version')
                        or head.get('effect_version') != effect.get('version')
                        or any(effect.get(key) != value for key, value in binding.items()
                               if key != 'authorization_expires_at')
                        or _expiry_key(effect.get('authorization_expires_at'))
                            != _expiry_key(authorization.authorization_expires_at)
                        or any(active.get(key) != binding[key] for key in (
                            'tenant_id', 'intent_id', 'operation_type', 'idempotency_key',
                            'payload_sha256', 'procedure_version', 'authorization_ref'))
                        or not _attempt_version_binding_matches(authorization, active)
                        or _expiry_key(active.get('authorization_expires_at'))
                            != _expiry_key(authorization.authorization_expires_at)
                        or (state == 'outcome_unknown' and effect.get('state') != 'dispatched')):
                    raise BrokerCaptureError('active attempt changed; retain the same attempt')
                receipt = {'receipt_id': str(uuid4()), 'state': state,
                    'occurred_at': now.astimezone(UTC),
                    'implementation_version': self._implementation_version,
                    'external_refs': external_refs, 'evidence_refs': evidence_refs,
                    'version_refs': version_refs}
                return attempt_ledger.record_result(connection,
                    tenant_id=authorization.tenant_id, intent_id=authorization.intent_id,
                    attempt_id=attempt_id, expected_version=current['effect']['version'],
                    target=state, receipt=receipt)
        except BrokerCaptureError:
            raise
        except Exception:
            raise BrokerCaptureError('ledger result unconfirmed; reconcile the same attempt') from None


@dataclass(frozen=True)
class AuthorizedDriveIdentity:
    """Credential result from a trusted source; never accepted in broker input."""
    email: str
    region: str
    credentials: object = field(repr=False, compare=False)


class RegionalIdentitySource(Protocol):
    """Resolve and continuously recheck a native authorized identity.

    ``transport_matches_region`` must prove that this exact transport's current
    Google RAB allowed-locations state covers the region authorized by the
    native intent. Matching an email or a provider-supplied region label alone
    is insufficient. A concrete provider must fail closed on stale, ambiguous,
    or unavailable location state, and must bind the inspected credentials to
    the exact transport created from them.
    """
    def resolve(self, authorization: CaptureAuthorization) -> AuthorizedDriveIdentity: ...

    def is_current(self, authorization: CaptureAuthorization,
                   email: str, region: str) -> bool: ...

    def transport_matches_region(self, authorization, identity, transport) -> bool: ...


def _close_regional_transport(transport):
    if transport is None:
        return False
    try:
        transport.close()
        return False
    except Exception:
        return True


class _BoundRegionalRuntime:
    def __init__(self, *, source, identity, email, region, policy, transport):
        self._source = source
        self._identity = identity
        self._email = email
        self._region = region
        self._policy = policy
        self._transport = transport

    def is_bound_to(self, authorization, email, region):
        if (type(authorization) is not CaptureAuthorization
                or authorization.authorized_identity_email != self._email
                or authorization.region != self._region
                or email != self._email or region != self._region):
            return False
        try:
            return (self._source.is_current(authorization, email, region) is True
                    and self._source.transport_matches_region(
                        authorization, self._identity, self._transport) is True)
        except Exception:
            return False

    def owns_transport(self, transport):
        return (transport is self._transport
                and getattr(transport, '_bound_policy', None) is self._policy)

    def close(self):
        try:
            self._transport.close()
        except Exception:
            raise BrokerCaptureError('regional Drive transport close failed') from None


def create_regional_drive_consumer(*, authorization, identity_source, document_policy,
                                  extractor=None, clock=None, timeout=20):
    """Build M06 with the qualified regional factory and no generic fallback.

    This is trusted service wiring only. The broker request cannot supply any of
    these dependencies. The regional factory is imported lazily so importing the
    offline contracts does not construct sessions or discover credentials.
    """
    if (type(authorization) is not CaptureAuthorization
            or authorization.operation_type != _OPERATION
            or not callable(getattr(identity_source, 'resolve', None))
            or not callable(getattr(identity_source, 'is_current', None))
            or not callable(getattr(identity_source, 'transport_matches_region', None))
            or type(document_policy) is not DocumentPolicy
            or (document_policy.tenant_id, document_policy.company_id,
                document_policy.project_id, document_policy.access_policy_id) != (
                authorization.tenant_id, authorization.company_id,
                authorization.project_id, authorization.access_policy_id)):
        raise BrokerCaptureError('authorized regional Drive configuration unavailable')
    transport = None
    try:
        identity = identity_source.resolve(authorization)
    except Exception:
        raise BrokerCaptureError('authorized regional Drive identity unavailable') from None
    if (type(identity) is not AuthorizedDriveIdentity
            or identity.email != authorization.authorized_identity_email
            or identity.region != authorization.region
            or identity.credentials is None):
        raise BrokerCaptureError('authorized regional Drive identity mismatch')
    try:
        identity_current = identity_source.is_current(
            authorization, identity.email, identity.region)
    except Exception:
        identity_current = False
    if identity_current is not True:
        raise BrokerCaptureError('authorized regional Drive identity is no longer current')
    try:
        from experiments.rab.session_adapter import (
            AuthorizedDriveTransport, RegionalPolicy, create_isolated_transport,
        )
        regional_policy = RegionalPolicy(expected_email=identity.email)
        transport = create_isolated_transport(identity.credentials, timeout=timeout,
                                              regional_policy=regional_policy)
        if type(transport) is not AuthorizedDriveTransport:
            raise BrokerCaptureError('regional Drive transport unavailable')
        runtime = _BoundRegionalRuntime(source=identity_source, identity=identity,
            email=identity.email, region=identity.region, policy=regional_policy,
            transport=transport)
        if runtime.is_bound_to(authorization, identity.email, identity.region) is not True:
            raise BrokerCaptureError('regional Drive identity is no longer authorized')
        documents = DriveDocuments(document_policy, transport, extractor=extractor, clock=clock)
        return documents, runtime
    except BrokerCaptureError:
        if _close_regional_transport(transport):
            raise BrokerCaptureError('regional Drive construction failed; transport cleanup unconfirmed') from None
        raise
    except Exception:
        if _close_regional_transport(transport):
            raise BrokerCaptureError('regional Drive construction failed; transport cleanup unconfirmed') from None
        raise BrokerCaptureError('regional Drive consumer construction failed') from None


class DurableCaptureSink(CaptureSink, Protocol):
    """A private sink that exposes positive evidence only after durable commit."""
    def commit_evidence(self) -> PrivateCommitEvidence | None: ...


class PrivateSinkFactory(Protocol):
    """Creates a private staged object under the durable attempt key."""
    def __call__(self, inspection: DocumentInspection, *, attempt_id: str) -> DurableCaptureSink: ...

    def reconcile(self, inspection: DocumentInspection, *, attempt_id: str) -> PrivateCommitEvidence | None: ...


class RegionalRuntime(Protocol):
    """Must attest the exact transport was built with pinned RegionalPolicy."""
    def is_bound_to(self, authorization: CaptureAuthorization,
                    email: str, region: str) -> bool: ...

    def owns_transport(self, transport) -> bool: ...

    def close(self) -> None: ...


class _GuardedSink:
    def __init__(self, wrapped, *, validate_before_commit, on_backend_start):
        self._wrapped = wrapped
        self._validate_before_commit = validate_before_commit
        self._on_backend_start = on_backend_start
        self._cleanup_failed = False

    @property
    def cleanup_failed(self):
        return self._cleanup_failed

    def write(self, chunk):
        return self._wrapped.write(chunk)

    def commit(self, capture: DocumentCapture):
        # DriveDocuments considers commit started before invoking us, so any
        # rejection here must clean our own stage. Backend invocation is the
        # point after which every exception is an unknown outcome.
        try:
            allowed = self._validate_before_commit()
        except BaseException:
            # M06 has already entered its commit boundary. It will not abort
            # for us, even though no backend was entered by this guard.
            self.abort()
            raise
        if allowed is not True:
            try:
                self._wrapped.abort()
            except BaseException:
                self._cleanup_failed = True
                raise BrokerCaptureError('private stage cleanup unconfirmed') from None
            raise BrokerCaptureError('capture authorization changed before publication') from None
        self._on_backend_start()
        self._wrapped.commit(capture)

    def abort(self):
        try:
            self._wrapped.abort()
        except BaseException:
            self._cleanup_failed = True
            raise BrokerCaptureError('private stage cleanup unconfirmed') from None


class BrokerCaptureAdapter:
    """One source/version -> one native authorization -> one reserved attempt.

    Construction is only for trusted service wiring. The adapter refuses generic
    or unqualified regional runtimes, and never accepts storage/transport choices
    from a broker request. A request only supplies stable IDs and a source ID.
    """
    def __init__(self, *, documents, authority, ledger, sink_factory,
                 regional_runtime, regional_email, region, clock=None):
        if (type(documents) is not DriveDocuments
                or not callable(getattr(authority, 'load_authorized', None))
                or not callable(getattr(authority, 'revalidate', None))
                or not callable(getattr(ledger, 'load_current', None))
                or not callable(getattr(ledger, 'reserve', None))
                or not callable(getattr(ledger, 'finish', None))
                or not callable(sink_factory)
                or not callable(getattr(regional_runtime, 'is_bound_to', None))
                or not callable(getattr(regional_runtime, 'owns_transport', None))
                or type(regional_email) is not str or not regional_email
                or type(region) is not str or not region):
            raise BrokerCaptureError('trusted regional capture runtime unavailable')
        try:
            transport_ready = regional_runtime.owns_transport(getattr(documents, '_transport', None))
        except Exception:
            transport_ready = False
        if transport_ready is not True:
            raise BrokerCaptureError('trusted regional capture runtime unavailable')
        self._documents = documents
        self._authority = authority
        self._ledger = ledger
        self._sink_factory = sink_factory
        self._regional_runtime = regional_runtime
        self._regional_email = regional_email
        self._region = region
        self._operation_lock = Lock()
        self._clock = clock or (lambda: datetime.now(UTC))
        if not callable(self._clock):
            raise BrokerCaptureError('trusted UTC clock unavailable')

    @_serialized
    def capture(self, *, intent_id, source_id, attempt_id):
        """Reserve before media I/O and never create a second attempt implicitly."""
        try:
            if str(UUID(intent_id)) != intent_id or str(UUID(attempt_id)) != attempt_id:
                raise ValueError
        except (TypeError, ValueError, AttributeError):
            raise BrokerCaptureError('canonical intent and attempt IDs required') from None
        try:
            authorization = self._authority.load_authorized(intent_id)
        except Exception:
            raise BrokerCaptureError('native authorization unavailable') from None
        if (type(authorization) is not CaptureAuthorization
                or authorization.intent_id != intent_id):
            raise BrokerCaptureError('native authorization unavailable')
        if (authorization.operation_type != _OPERATION
                or authorization.region != self._region
                or authorization.authorized_identity_email != self._regional_email):
            raise BrokerCaptureError('native authorization does not cover this regional operation')
        if not self._authorization_live(authorization):
            raise BrokerCaptureError('native authorization expired or has no deadline')
        try:
            identity_ready = self._regional_runtime.is_bound_to(
                authorization, self._regional_email, self._region)
        except Exception:
            identity_ready = False
        if identity_ready is not True:
            raise BrokerCaptureError('authorized regional identity unavailable')
        inspection = self._documents.inspect_document(source_id)
        self._check_binding(authorization, inspection)
        try:
            allowed = self._authority.revalidate(authorization, inspection) is True
        except Exception:
            allowed = False
        if allowed is not True:
            raise BrokerCaptureError('native authorization or source binding rejected')

        try:
            current = self._ledger.load_current(authorization)
        except Exception:
            raise BrokerCaptureError('ledger read failed; no capture was started') from None
        effect = current.get('effect') if type(current) is dict else None
        if type(effect) is not dict:
            raise BrokerCaptureError('intent is not currently authorized')
        self._check_effect_binding(authorization, effect, state='authorized')
        if effect.get('version') != authorization.intent_version:
            raise BrokerCaptureError('intent version changed')
        # A previous active attempt, unknown result, or readback blocks dispatch.
        if current.get('attempt') is not None:
            raise BrokerCaptureError('existing attempt requires same-attempt reconciliation')

        try:
            reserved = self._ledger.reserve(authorization, attempt_id)
        except Exception:
            raise BrokerCaptureError('attempt reservation unconfirmed; reconcile the same attempt') from None
        if type(reserved) is not dict:
            raise BrokerCaptureError('attempt reservation unconfirmed; reconcile the same attempt')
        reserved_effect = reserved.get('effect')
        reserved_attempt = reserved.get('attempt')
        reserved_head = reserved.get('head')
        if (type(reserved_effect) is not dict
                or type(reserved_attempt) is not dict
                or type(reserved_head) is not dict
                or type(reserved_effect.get('version')) is not int
                or reserved_effect.get('version') != authorization.intent_version + 1
                or reserved_effect.get('state') != 'dispatched'
                or reserved_head.get('active_attempt_id') != attempt_id
                or reserved_head.get('effect_version') != reserved_effect.get('version')
                or reserved_attempt.get('attempt_id') != attempt_id
                or reserved_attempt.get('state') != 'dispatched'
                or reserved_attempt.get('tenant_id') != authorization.tenant_id
                or reserved_attempt.get('intent_id') != authorization.intent_id
                or reserved_attempt.get('operation_type') != authorization.operation_type
                or reserved_attempt.get('idempotency_key') != authorization.idempotency_key
                or reserved_attempt.get('payload_sha256') != authorization.payload_sha256
                or reserved_attempt.get('procedure_version') != authorization.procedure_version
                or reserved_attempt.get('authorization_ref') != authorization.authorization_ref
                or _expiry_key(reserved_attempt.get('authorization_expires_at')) != _expiry_key(authorization.authorization_expires_at)
                or reserved_attempt.get('authorized_version') != authorization.intent_version
                or reserved_attempt.get('current_version') != reserved_effect.get('version')
                or reserved_attempt.get('dispatch_version') != reserved_effect.get('version')):
            raise BrokerCaptureError('attempt reservation unconfirmed; reconcile the same attempt')
        self._check_effect_binding(authorization, reserved_effect, state='dispatched')
        dispatch_version = reserved_effect['version']

        sink = None
        guarded_sink = None
        backend_started = False

        def authorization_and_fence_current(bound_inspection):
            try:
                return (self._regional_runtime.is_bound_to(
                            authorization, self._regional_email, self._region) is True
                        and self._authorization_live(authorization)
                        and self._authority.revalidate(authorization, bound_inspection) is True
                        and self._dispatch_is_current(authorization, attempt_id, dispatch_version)
                        # Provider/ledger reads above can block across expiry.
                        and self._authorization_live(authorization))
            except Exception:
                return False

        def guarded_factory(bound_inspection):
            nonlocal sink, guarded_sink
            self._check_binding(authorization, bound_inspection)
            # M06 calls the factory after rechecking source metadata/ACL and
            # immediately before starting media I/O. Revalidate native authority,
            # regional binding, expiry and the reserved attempt at this boundary.
            if authorization_and_fence_current(bound_inspection) is not True:
                raise BrokerCaptureError('authorization or attempt changed before streaming')
            sink = self._sink_factory(bound_inspection, attempt_id=attempt_id)
            if not all(callable(getattr(sink, method, None))
                       for method in ('write', 'commit', 'abort', 'commit_evidence')):
                raise BrokerCaptureError('private capture sink unavailable')
            guarded_sink = _GuardedSink(sink,
                                        validate_before_commit=lambda: authorization_and_fence_current(bound_inspection),
                                        on_backend_start=lambda: _mark_backend_started())
            return guarded_sink

        def _mark_backend_started():
            nonlocal backend_started
            backend_started = True

        try:
            capture = self._documents.capture_to_sink(source_id, guarded_factory)
            evidence = sink.commit_evidence()
            if (type(evidence) is not PrivateCommitEvidence
                    or evidence.attempt_id != attempt_id
                    or evidence.source_id != authorization.source_id
                    or evidence.source_revision != authorization.source_revision
                    or evidence.content_sha256 != capture.reference.sha256
                    or evidence.size_bytes != capture.size_bytes):
                raise BrokerCaptureError('capture published; positive sink evidence requires same-attempt reconciliation')
            receipt = self._ledger.finish(authorization, attempt_id, 'confirmed', evidence)
            if type(receipt) is not dict:
                raise BrokerCaptureError('capture published; ledger confirmation requires same-attempt reconciliation')
            return capture
        except BaseException as exc:
            if backend_started:
                try:
                    self._ledger.finish(authorization, attempt_id, 'outcome_unknown',
                        evidence=None)
                except BaseException:
                    pass
                raise BrokerCaptureError('capture outcome unknown; reconcile this attempt without retry') from None
            if sink is not None and guarded_sink is None:
                # A returned stage can fail interface validation before M06
                # receives it. Ownership and cleanup still belong to us.
                try:
                    sink.abort()
                except BaseException:
                    raise BrokerCaptureError('private stage cleanup unconfirmed; operator review required') from None
            if guarded_sink is not None and guarded_sink.cleanup_failed is True:
                raise BrokerCaptureError('private stage cleanup unconfirmed; operator review required') from None
            # No publication was entered. Do not silently re-arm or create a new
            # attempt; the current attempt remains reserved for explicit recovery.
            if isinstance(exc, Exception):
                raise BrokerCaptureError('capture stopped; reconcile this reserved attempt') from None
            raise

    @_serialized
    def reconcile(self, *, intent_id, source_id, attempt_id):
        """Read the same durable attempt key; never downloads media or re-sends."""
        try:
            if str(UUID(intent_id)) != intent_id or str(UUID(attempt_id)) != attempt_id:
                raise ValueError
        except (TypeError, ValueError, AttributeError):
            raise BrokerCaptureError('canonical intent and attempt IDs required') from None
        try:
            authorization = self._authority.load_authorized(intent_id)
        except Exception:
            raise BrokerCaptureError('native authorization unavailable for reconciliation') from None
        if (type(authorization) is not CaptureAuthorization
                or authorization.intent_id != intent_id):
            raise BrokerCaptureError('native authorization unavailable for reconciliation')
        if (authorization.operation_type != _OPERATION
                or authorization.region != self._region
                or authorization.authorized_identity_email != self._regional_email):
            raise BrokerCaptureError('native authorization does not cover this regional operation')
        try:
            validate_source_id(source_id)
        except Exception:
            raise BrokerCaptureError('source binding mismatch during reconciliation') from None
        if source_id != authorization.source_id:
            raise BrokerCaptureError('source binding mismatch during reconciliation')
        try:
            identity_ready = self._regional_runtime.is_bound_to(
                authorization, self._regional_email, self._region)
        except Exception:
            identity_ready = False
        if identity_ready is not True:
            raise BrokerCaptureError('authorization or regional identity requires review')
        try:
            current = self._ledger.load_current(authorization)
        except Exception:
            raise BrokerCaptureError('ledger read failed; retain the same attempt') from None
        effect = current.get('effect') if type(current) is dict else None
        active = current.get('attempt') if type(current) is dict else None
        if (type(effect) is dict and type(active) is dict
                and effect.get('state') == 'confirmed'
                and active.get('attempt_id') == attempt_id):
            self._check_confirmed_ledger_result(current, authorization, attempt_id)
            return {'state': 'confirmed', 'attempt_id': attempt_id}
        head = current.get('head') if type(current) is dict else None
        if (type(effect) is not dict or type(active) is not dict
                or type(head) is not dict
                or active.get('attempt_id') != attempt_id
                or active.get('state') != effect.get('state')
                or active.get('current_version') != effect.get('version')
                or head.get('active_attempt_id') != attempt_id
                or head.get('effect_version') != effect.get('version')
                or effect.get('state') not in ('dispatched', 'outcome_unknown')):
            raise BrokerCaptureError('same attempt is not eligible for reconciliation')
        if not self._authorization_live(authorization):
            raise BrokerCaptureError('native authorization expired before reconciliation')
        self._check_effect_binding(authorization, effect, state=effect['state'])
        if (active.get('tenant_id') != authorization.tenant_id
                or active.get('intent_id') != authorization.intent_id
                or active.get('operation_type') != authorization.operation_type
                or active.get('idempotency_key') != authorization.idempotency_key
                or active.get('payload_sha256') != authorization.payload_sha256
                or active.get('procedure_version') != authorization.procedure_version
                or active.get('authorization_ref') != authorization.authorization_ref
                or not _attempt_version_binding_matches(authorization, active)
                or _expiry_key(active.get('authorization_expires_at')) != _expiry_key(authorization.authorization_expires_at)):
            raise BrokerCaptureError('attempt binding changed; reconciliation requires review')
        inspection = self._documents.inspect_document(source_id)
        self._check_binding(authorization, inspection)
        try:
            allowed = self._authority.revalidate(authorization, inspection) is True
        except Exception:
            allowed = False
        if not allowed:
            raise BrokerCaptureError('authorization or regional identity requires review')
        readback = getattr(self._sink_factory, 'reconcile', None)
        if not callable(readback):
            raise BrokerCaptureError('sink does not support same-attempt readback')
        if not self._authorization_live(authorization):
            raise BrokerCaptureError('native authorization expired before private readback')
        try:
            evidence = readback(inspection, attempt_id=attempt_id)
        except Exception:
            raise BrokerCaptureError('same-attempt readback unavailable; retain unknown outcome') from None
        if evidence is None:
            return {'state': 'pending', 'attempt_id': attempt_id}
        if (type(evidence) is not PrivateCommitEvidence
                or evidence.attempt_id != attempt_id
                or evidence.source_id != authorization.source_id
                or evidence.source_revision != authorization.source_revision):
            raise BrokerCaptureError('same-attempt readback could not prove the captured version')
        try:
            receipt = self._ledger.finish(authorization, attempt_id, 'confirmed', evidence)
        except Exception:
            raise BrokerCaptureError('ledger confirmation unverified; retain the same attempt') from None
        if type(receipt) is not dict:
            raise BrokerCaptureError('ledger confirmation requires same-attempt reconciliation')
        return {'state': 'confirmed', 'attempt_id': attempt_id,
                'object_id': evidence.object_id, 'storage_version': evidence.storage_version}

    @classmethod
    def _check_confirmed_ledger_result(cls, current, authorization, attempt_id):
        effect, active, head = (current.get('effect'), current.get('attempt'), current.get('head'))
        if (type(effect) is not dict or type(active) is not dict or type(head) is not dict
                or effect.get('state') != 'confirmed'
                or active.get('state') != 'confirmed'
                or active.get('attempt_id') != attempt_id
                or head.get('active_attempt_id') != attempt_id
                or effect.get('version') != active.get('current_version')
                or head.get('effect_version') != effect.get('version')):
            raise BrokerCaptureError('confirmed ledger binding is inconsistent')
        cls._check_effect_binding(authorization, effect, state='confirmed')
        if (active.get('tenant_id') != authorization.tenant_id
                or active.get('intent_id') != authorization.intent_id
                or active.get('operation_type') != authorization.operation_type
                or active.get('idempotency_key') != authorization.idempotency_key
                or active.get('payload_sha256') != authorization.payload_sha256
                or active.get('procedure_version') != authorization.procedure_version
                or active.get('authorization_ref') != authorization.authorization_ref
                or not _attempt_version_binding_matches(authorization, active)
                or _expiry_key(active.get('authorization_expires_at'))
                    != _expiry_key(authorization.authorization_expires_at)):
            raise BrokerCaptureError('confirmed attempt binding is inconsistent')
        linked_receipts = current.get('receipts')
        if type(linked_receipts) is not list:
            raise BrokerCaptureError('confirmed ledger receipt collection is malformed')
        for item in linked_receipts:
            if type(item) is not dict:
                continue
            link, receipt = item.get('link'), item.get('receipt')
            try:
                receipt_id_valid = (type(receipt) is dict
                    and type(receipt.get('receipt_id')) is str
                    and str(UUID(receipt['receipt_id'])) == receipt['receipt_id'])
            except (ValueError, TypeError, AttributeError):
                receipt_id_valid = False
            try:
                timestamps_valid = (type(receipt) is dict
                    and all(type(receipt.get(key)) is str
                            and _expiry_datetime(receipt[key]) is not None
                            for key in ('occurred_at', 'recorded_at')))
            except BrokerCaptureError:
                timestamps_valid = False
            if (type(link) is not dict
                    or set(link) != {'receipt_id', 'tenant_id', 'intent_id', 'attempt_id', 'intent_version'}
                    or type(receipt) is not dict
                    or set(receipt) != {'schema', 'receipt_id', 'intent_id', 'tenant_id',
                                        'intent_version', 'state', 'occurred_at', 'recorded_at',
                                        'procedure_version', 'implementation_version',
                                        'external_refs', 'evidence_refs', 'version_refs'}
                    or link.get('attempt_id') != attempt_id
                    or link.get('tenant_id') != authorization.tenant_id
                    or link.get('intent_id') != authorization.intent_id
                    or link.get('intent_version') != effect.get('version')
                    or not receipt_id_valid
                    or link.get('receipt_id') != receipt.get('receipt_id')
                    or receipt.get('schema') != 'bioplatform.execution-receipt.v1'
                    or receipt.get('intent_id') != authorization.intent_id
                    or receipt.get('tenant_id') != authorization.tenant_id
                    or receipt.get('intent_version') != effect.get('version')
                    or receipt.get('state') != 'confirmed'
                    or receipt.get('procedure_version') != authorization.procedure_version
                    or not timestamps_valid
                    or type(receipt.get('implementation_version')) is not str
                    or re.fullmatch(r'[A-Za-z0-9._+-]{1,128}', receipt['implementation_version']) is None
                    or type(receipt.get('evidence_refs')) is not list
                    or len(receipt['evidence_refs']) != 1
                    or not _is_safe_opaque_reference(receipt['evidence_refs'][0])
                    or type(receipt.get('external_refs')) is not list
                    or len(receipt['external_refs']) != 1
                    or type(receipt['external_refs'][0]) is not dict
                    or set(receipt['external_refs'][0]) != {'system', 'id'}
                    or receipt['external_refs'][0].get('system') != 'private_capture_sink'
                    or not _is_safe_opaque_reference(receipt['external_refs'][0].get('id'))):
                continue
            versions = receipt.get('version_refs')
            if (type(versions) is dict
                    and set(versions) == {'source_id', 'source_revision', 'content_sha256',
                                          'size_bytes', 'storage_version'}
                    and versions.get('source_id') == authorization.source_id
                    and versions.get('source_revision') == authorization.source_revision
                    and type(versions.get('content_sha256')) is str
                    and re.fullmatch(r'[0-9a-f]{64}', versions['content_sha256']) is not None
                    and type(versions.get('size_bytes')) is int
                    and 0 <= versions['size_bytes'] <= 64 * 1024 * 1024
                    and _is_safe_opaque_reference(versions.get('storage_version'))):
                return
        raise BrokerCaptureError('confirmed ledger receipt lacks positive same-attempt evidence')

    def _authorization_live(self, authorization):
        if authorization.authorization_expires_at is None:
            return False
        expiry = _expiry_datetime(authorization.authorization_expires_at)
        current = self._clock()
        if not isinstance(current, datetime) or current.tzinfo is None or current.utcoffset() != UTC.utcoffset(current):
            raise BrokerCaptureError('trusted UTC clock unavailable')
        return expiry > current.astimezone(UTC)

    def _dispatch_is_current(self, authorization, attempt_id, dispatch_version):
        try:
            current = self._ledger.load_current(authorization)
        except Exception:
            return False
        effect = current.get('effect') if type(current) is dict else None
        attempt = current.get('attempt') if type(current) is dict else None
        head = current.get('head') if type(current) is dict else None
        if (type(effect) is not dict or type(attempt) is not dict or type(head) is not dict
                or attempt.get('attempt_id') != attempt_id
                or head.get('active_attempt_id') != attempt_id
                or effect.get('version') != dispatch_version
                or attempt.get('current_version') != dispatch_version
                or head.get('effect_version') != dispatch_version):
            return False
        try:
            self._check_effect_binding(authorization, effect, state='dispatched')
        except BrokerCaptureError:
            return False
        return (attempt.get('state') == 'dispatched'
                and effect.get('state') == 'dispatched'
                and attempt.get('tenant_id') == authorization.tenant_id
                and attempt.get('intent_id') == authorization.intent_id
                and attempt.get('operation_type') == authorization.operation_type
                and attempt.get('idempotency_key') == authorization.idempotency_key
                and attempt.get('payload_sha256') == authorization.payload_sha256
                and attempt.get('procedure_version') == authorization.procedure_version
                and attempt.get('authorized_version') == authorization.intent_version
                and attempt.get('dispatch_version') == dispatch_version
                and attempt.get('authorization_ref') == authorization.authorization_ref
                and _expiry_key(attempt.get('authorization_expires_at'))
                    == _expiry_key(authorization.authorization_expires_at))

    @staticmethod
    def _check_effect_binding(authorization, effect, *, state):
        if (effect.get('tenant_id') != authorization.tenant_id
                or effect.get('intent_id') != authorization.intent_id
                or effect.get('operation_type') != authorization.operation_type
                or effect.get('idempotency_key') != authorization.idempotency_key
                or effect.get('payload_sha256') != authorization.payload_sha256
                or effect.get('procedure_version') != authorization.procedure_version
                or effect.get('authorization_ref') != authorization.authorization_ref
                or _expiry_key(effect.get('authorization_expires_at')) != _expiry_key(authorization.authorization_expires_at)
                or effect.get('state') != state):
            raise BrokerCaptureError('intent binding changed; reconciliation requires review')

    @staticmethod
    def _check_binding(authorization, inspection):
        if (type(inspection) is not DocumentInspection
                or inspection.tenant_id != authorization.tenant_id
                or (inspection.requested_source_id, inspection.effective_source_id,
                    inspection.revision, inspection.company_id, inspection.project_id,
                    inspection.access_policy_id) != (
                    authorization.source_id, authorization.source_id,
                    authorization.source_revision, authorization.company_id,
                    authorization.project_id, authorization.access_policy_id)):
            raise BrokerCaptureError('authorized source/version binding mismatch')
