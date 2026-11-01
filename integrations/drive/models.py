"""Immutable, validated source/evidence records. References confer no access."""
from dataclasses import asdict, dataclass
from datetime import UTC, datetime
from decimal import Decimal
import re
from typing import Protocol

from integrations.common import ContractError, canonical_json


def text(value, field, maximum=256):
    if type(value) is not str or not value or value != value.strip() or len(value) > maximum:
        raise ContractError('invalid ' + field)
    canonical_json(value)
    if any(ord(c) < 32 or 127 <= ord(c) <= 159 for c in value):
        raise ContractError('invalid ' + field)


def source_id(value):
    if type(value) is not str or re.fullmatch(r'[A-Za-z0-9_-]{1,256}', value) is None:
        raise ContractError('invalid source identifier')


def mime_type(value):
    if type(value) is not str or re.fullmatch(r'[A-Za-z0-9!#$&^_.+-]+/[A-Za-z0-9!#$&^_.+-]+', value) is None:
        raise ContractError('invalid MIME type')


def timestamp(value):
    if type(value) is not str or re.fullmatch(r'\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}(?:\.\d{1,6})?(?:Z|\+00:00)', value) is None:
        raise ContractError('invalid UTC capture time')
    try:
        datetime.fromisoformat(value).astimezone(UTC)
    except ValueError:
        raise ContractError('invalid UTC capture time') from None


def decimal_string(value):
    if type(value) is not str or re.fullmatch(r'(?:0|[1-9][0-9]*)(?:\.[0-9]+)?', value) is None or len(value) > 64:
        raise ContractError('locator must be a nonnegative decimal string')
    return Decimal(value)


@dataclass(frozen=True)
class DocumentRef:
    source_system: str
    source_id: str
    revision: str
    sha256: str
    mime: str
    company_id: str
    project_id: str
    access_policy_id: str
    captured_at: str

    def __post_init__(self):
        if self.source_system != 'google_drive':
            raise ContractError('unsupported document source')
        source_id(self.source_id)
        if type(self.revision) is not str or re.fullmatch(r'[0-9]+', self.revision) is None:
            raise ContractError('invalid document revision')
        if type(self.sha256) is not str or re.fullmatch(r'[0-9a-f]{64}', self.sha256) is None:
            raise ContractError('invalid document hash')
        mime_type(self.mime)
        for name in ('company_id', 'project_id', 'access_policy_id'):
            text(getattr(self, name), name, 128)
        timestamp(self.captured_at)
        canonical_json(asdict(self))


@dataclass(frozen=True)
class EvidenceSpan:
    document: DocumentRef
    method: str
    extractor_version: str
    page: int | None = None
    excerpt: str | None = None
    coordinates: tuple[str, str, str, str] | None = None
    time_start: str | None = None
    time_end: str | None = None

    def __post_init__(self):
        if type(self.document) is not DocumentRef:
            raise ContractError('evidence requires a document reference')
        text(self.extractor_version, 'extractor version', 128)
        if self.method not in ('text', 'coordinates', 'transcript'):
            raise ContractError('unsupported evidence method')
        if self.excerpt is not None:
            if type(self.excerpt) is not str or not self.excerpt.strip():
                raise ContractError('evidence excerpt must be nonempty')
            canonical_json(self.excerpt)
        if self.method == 'transcript':
            if self.page is not None or self.coordinates is not None or self.excerpt is None:
                raise ContractError('transcript requires text and only a time locator')
            start, end = decimal_string(self.time_start), decimal_string(self.time_end)
            if end <= start:
                raise ContractError('time interval must increase')
        else:
            if type(self.page) is not int or self.page < 1 or self.page > 9_007_199_254_740_991:
                raise ContractError('page must be a positive safe integer')
            if self.time_start is not None or self.time_end is not None:
                raise ContractError('page evidence cannot have time coordinates')
            if self.method == 'text':
                if self.excerpt is None or self.coordinates is not None:
                    raise ContractError('text evidence requires excerpt and page')
            else:
                if type(self.coordinates) not in (tuple, list) or len(self.coordinates) != 4:
                    raise ContractError('coordinates require x0,y0,x1,y1 decimal strings')
                coords = tuple(self.coordinates)
                x0, y0, x1, y1 = (decimal_string(v) for v in coords)
                if x1 <= x0 or y1 <= y0:
                    raise ContractError('bounding box must have positive area')
                object.__setattr__(self, 'coordinates', coords)

    def to_record(self):
        record = asdict(self)
        if self.coordinates is not None:
            record['coordinates'] = list(self.coordinates)
        canonical_json(record)
        return record


@dataclass(frozen=True)
class AccessDependency:
    source_id: str
    revision: str
    metadata_sha256: str


@dataclass(frozen=True)
class DocumentInspection:
    requested_source_id: str
    effective_source_id: str
    revision: str
    source_mime: str
    content_mime: str
    tenant_id: str
    company_id: str
    project_id: str
    access_policy_id: str
    dependencies: tuple[AccessDependency, ...]

    def __post_init__(self):
        source_id(self.requested_source_id)
        source_id(self.effective_source_id)
        if type(self.revision) is not str or re.fullmatch(r'[0-9]+', self.revision) is None:
            raise ContractError('invalid document revision')
        mime_type(self.source_mime)
        mime_type(self.content_mime)
        for name in ('tenant_id', 'company_id', 'project_id', 'access_policy_id'):
            text(getattr(self, name), name, 128)
        if type(self.dependencies) not in (list, tuple):
            raise ContractError('invalid access dependencies')
        dependencies = tuple(self.dependencies)
        for dependency in dependencies:
            if type(dependency) is not AccessDependency:
                raise ContractError('invalid access dependency')
            source_id(dependency.source_id)
            if type(dependency.revision) is not str or re.fullmatch(r'[0-9]+', dependency.revision) is None:
                raise ContractError('invalid dependency revision')
            if (type(dependency.metadata_sha256) is not str
                    or re.fullmatch(r'[0-9a-f]{64}', dependency.metadata_sha256) is None):
                raise ContractError('invalid dependency hash')
        object.__setattr__(self, 'dependencies', dependencies)


@dataclass(frozen=True)
class DocumentRead:
    reference: DocumentRef
    content: bytes
    requested_source_id: str
    dependencies: tuple[AccessDependency, ...]


@dataclass(frozen=True)
class DocumentCapture:
    """Metadata for a committed stream; contains no materialized content."""
    reference: DocumentRef
    inspection: DocumentInspection
    size_bytes: int

    def __post_init__(self):
        if type(self.reference) is not DocumentRef or type(self.inspection) is not DocumentInspection:
            raise ContractError('invalid capture metadata')
        if type(self.size_bytes) is not int or not 0 <= self.size_bytes <= 64 * 1024 * 1024:
            raise ContractError('invalid capture size')
        if (self.reference.source_id, self.reference.revision, self.reference.mime,
                self.reference.company_id, self.reference.project_id, self.reference.access_policy_id) != (
                self.inspection.effective_source_id, self.inspection.revision, self.inspection.content_mime,
                self.inspection.company_id, self.inspection.project_id, self.inspection.access_policy_id):
            raise ContractError('capture metadata mismatch')


class CaptureSink(Protocol):
    """Trusted transaction supplied by the runtime, not an agent request.

    Factory creates an isolated private stage bound to DocumentInspection.
    write must accept the full chunk and return its exact byte count.
    commit must verify stored size/hash before atomic immutable publication.
    After commit starts, any exception/interruption means outcome unknown: no
    abort or retry is attempted. The runtime must reconcile the same transaction
    identity/version retained by the sink; no result is released by this method.
    abort must be idempotent and remove the private stage before commit starts.
    Backend implementations, reconciliation and durability are runtime gates.
    """
    def write(self, chunk: bytes) -> int: ...

    def commit(self, capture: DocumentCapture) -> None: ...

    def abort(self) -> None: ...


@dataclass(frozen=True)
class EvidenceResult:
    spans: tuple[EvidenceSpan, ...]
    derivative_id: str


@dataclass(frozen=True)
class SearchHit:
    source_id: str
    effective_source_id: str
    revision: str
    mime: str
    name: str
    company_id: str
    project_id: str
    access_policy_id: str


@dataclass(frozen=True)
class SearchPage:
    documents: tuple[SearchHit, ...]
    next_page_token: str | None
