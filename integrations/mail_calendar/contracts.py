"""Immutable synthetic communication contracts; no I/O or authority implementation.

The trusted runtime must load ConsumerPolicy independently of source content,
qualify account identity, and authenticate native approvals/evidence. These pure
records validate integrity only. Nothing here dispatches, retries or authorizes.
"""
from dataclasses import asdict, dataclass, field
from datetime import UTC, date, datetime
import hashlib
import re
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from integrations.common.protocol import (
    ContractError, approval_binding_matches, canonical_json, is_transition_allowed,
    make_effect_intent, parse_json, payload_hash, validate_effect_intent,
)


def _text(value, field_name):
    if type(value) is not str or not value or value != value.strip() or any(ord(x) < 32 for x in value):
        raise ContractError(f'invalid {field_name}')
    canonical_json(value)
    return value


def _address(value):
    _text(value, 'address')
    # Deliberately narrow, exact ASCII identity; no headers, display names or wildcards.
    if re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9._+\-]*@[A-Za-z0-9][A-Za-z0-9.\-]*\.[A-Za-z]{2,63}', value) is None:
        raise ContractError('address requires exact supported mailbox syntax')
    return value


def _tuple(value, field_name):
    if type(value) is not tuple:
        raise ContractError(f'{field_name} must be an immutable tuple')
    return value


def _utc(value):
    if type(value) is not str or re.fullmatch(r'\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}(?:\.\d{1,6})?(?:Z|\+00:00)', value) is None:
        raise ContractError('explicit UTC timestamp required')
    try:
        return datetime.fromisoformat(value).astimezone(UTC)
    except ValueError as exc:
        raise ContractError('invalid UTC time') from exc


def _now(value):
    if not isinstance(value, datetime) or value.tzinfo is None or value.utcoffset() is None or value.utcoffset().total_seconds() != 0:
        raise ContractError('aware UTC now required')
    return value


def _iso(value):
    return value.astimezone(UTC).isoformat().replace('+00:00', 'Z')


def _date(value):
    if type(value) is not str or re.fullmatch(r'\d{4}-\d{2}-\d{2}', value) is None:
        raise ContractError('date must be explicit YYYY-MM-DD')
    try:
        return date.fromisoformat(value)
    except ValueError as exc:
        raise ContractError('invalid date') from exc


@dataclass(frozen=True)
class ConsumerPolicy:
    """Trusted configuration, never client authorization. Exact allowlists only."""
    tenant_id: str
    mailbox_id: str
    project_id: str
    allowed_senders: tuple[str, ...]
    allowed_to: tuple[str, ...]
    allowed_cc: tuple[str, ...]
    allowed_bcc: tuple[str, ...]
    allowed_classes: tuple[str, ...]
    procedure_version: str
    max_to: int
    max_cc: int
    max_bcc: int
    max_total: int
    actual_provider: str = field(default='unqualified', init=False)

    def __post_init__(self):
        for key in ('tenant_id', 'mailbox_id', 'project_id', 'procedure_version'):
            _text(getattr(self, key), key)
        for key in ('allowed_senders', 'allowed_to', 'allowed_cc', 'allowed_bcc'):
            values = _tuple(getattr(self, key), key)
            for value in values:
                _address(value)
            if len(set(values)) != len(values):
                raise ContractError('duplicate configured address')
        for value in _tuple(self.allowed_classes, 'allowed_classes'):
            _text(value, 'procedure class')
        if not self.allowed_senders or not self.allowed_classes:
            raise ContractError('sender and class configuration required')
        for key in ('max_to', 'max_cc', 'max_bcc', 'max_total'):
            value = getattr(self, key)
            if type(value) is not int or value < 0:
                raise ContractError('nonnegative integer recipient limits required')

    def digest(self):
        # asdict returns tuples, convert using our canonical JSON domain explicitly.
        data = asdict(self)
        for key in ('allowed_senders', 'allowed_to', 'allowed_cc', 'allowed_bcc', 'allowed_classes'):
            data[key] = list(data[key])
        return payload_hash(data)

    def check_recipients(self, sender, to, cc, bcc, *, require_any=True):
        if _address(sender) not in self.allowed_senders:
            raise ContractError('sender outside consumer policy')
        count = 0
        for name, addresses in (('to', to), ('cc', cc), ('bcc', bcc)):
            _tuple(addresses, name)
            if len(addresses) > getattr(self, 'max_' + name):
                raise ContractError('recipient class limit exceeded')
            if len(set(addresses)) != len(addresses):
                raise ContractError('duplicate recipient in class')
            for address in addresses:
                if _address(address) not in getattr(self, 'allowed_' + name):
                    raise ContractError('recipient outside exact class policy')
            count += len(addresses)
        if count > self.max_total or (require_any and count == 0):
            raise ContractError('total recipient count outside policy')


@dataclass(frozen=True)
class DocumentRef:
    source_system: str
    tenant_id: str
    project_id: str
    document_id: str
    revision: str
    immutable_ref: str

    def __post_init__(self):
        for key, value in asdict(self).items():
            _text(value, key)


@dataclass(frozen=True)
class Attachment:
    name: str
    content_type: str
    content: bytes
    source: DocumentRef

    def __post_init__(self):
        _text(self.name, 'attachment name')
        _text(self.content_type, 'attachment content_type')
        if type(self.content) is not bytes or type(self.source) is not DocumentRef:
            raise ContractError('immutable bytes and DocumentRef required')

    def payload(self):
        return {'name': self.name, 'content_type': self.content_type,
                'bytes_sha256': hashlib.sha256(self.content).hexdigest(),
                'size_bytes': len(self.content), 'source': asdict(self.source)}


def _attachments(policy, attachments):
    _tuple(attachments, 'attachments')
    for attachment in attachments:
        if type(attachment) is not Attachment:
            raise ContractError('Attachment required')
        if (attachment.source.tenant_id, attachment.source.project_id) != (policy.tenant_id, policy.project_id):
            raise ContractError('attachment source outside tenant/project')
    return [attachment.payload() for attachment in attachments]


@dataclass(frozen=True)
class MailDraft:
    sender: str
    to: tuple[str, ...]
    cc: tuple[str, ...]
    bcc: tuple[str, ...]
    subject: str
    body: str
    body_content_type: str
    mime_bytes: bytes
    attachments: tuple[Attachment, ...]


@dataclass(frozen=True)
class InboundMessage:
    tenant_id: str
    project_id: str
    source_system: str
    mailbox_id: str
    message_id: str
    event_id: str
    original_ref: str
    original_bytes: bytes
    original_bytes_sha256: str
    attachments: tuple[Attachment, ...]
    claimed_sender: str
    sender_authenticated: bool = field(default=False, init=False)


def capture_inbound(policy, *, tenant_id, project_id, source_system, mailbox_id,
                    message_id, event_id, original_ref, original_bytes,
                    attachments, claimed_sender):
    if (tenant_id, mailbox_id, project_id) != (policy.tenant_id, policy.mailbox_id, policy.project_id):
        raise ContractError('inbound source outside consumer scope')
    for name, value in (('source_system', source_system), ('message_id', message_id),
        ('event_id', event_id), ('original_ref', original_ref), ('claimed_sender', claimed_sender)):
        _text(value, name)
    if type(original_bytes) is not bytes:
        raise ContractError('original bytes must be immutable bytes')
    _attachments(policy, attachments)
    return InboundMessage(tenant_id, project_id, source_system, mailbox_id,
        message_id, event_id, original_ref, original_bytes,
        hashlib.sha256(original_bytes).hexdigest(), attachments, claimed_sender)


def dedupe_inbound(records):
    """Pure event dedupe, scoped by tenant/mailbox/source/event, never file hash."""
    distinct = {}
    for record in records:
        if type(record) is not InboundMessage:
            raise ContractError('InboundMessage required')
        key = (record.tenant_id, record.mailbox_id, record.source_system, record.event_id)
        if key in distinct and distinct[key] != record:
            raise ContractError('same event identity has conflicting provenance')
        distinct[key] = record
    return tuple(distinct.values())


def _base(policy, procedure_class, expires_at, now):
    _now(now)
    if procedure_class not in policy.allowed_classes:
        raise ContractError('procedure class outside consumer policy')
    if _utc(expires_at) <= now:
        raise ContractError('expiration must be future')
    return {'schema': 'bioplatform.communications.v1', 'tenant_id': policy.tenant_id,
            'project_id': policy.project_id, 'mailbox_id': policy.mailbox_id,
            'actual_provider': policy.actual_provider, 'consumer_policy_sha256': policy.digest(),
            'procedure_class': procedure_class, 'procedure_version': policy.procedure_version,
            'expires_at': expires_at, 'destination': 'outlook'}


def prepare_mail(policy, draft, *, intent_id, idempotency_key, procedure_class,
                 expires_at, now):
    policy.check_recipients(draft.sender, draft.to, draft.cc, draft.bcc)
    _text(draft.subject, 'subject')
    if type(draft.body) is not str or type(draft.mime_bytes) is not bytes:
        raise ContractError('body string and exact MIME bytes required')
    if draft.body_content_type not in ('text/plain', 'text/html'):
        raise ContractError('unsupported body content type')
    payload = _base(policy, procedure_class, expires_at, now)
    payload.update(kind='mail', sender=draft.sender,
        recipients={'to': list(draft.to), 'cc': list(draft.cc), 'bcc': list(draft.bcc)},
        subject=draft.subject, body=draft.body, body_content_type=draft.body_content_type,
        mime_sha256=hashlib.sha256(draft.mime_bytes).hexdigest(), mime_size_bytes=len(draft.mime_bytes),
        attachments=_attachments(policy, draft.attachments))
    return make_effect_intent(intent_id=intent_id, tenant_id=policy.tenant_id,
        operation_type='communications.mail.send', idempotency_key=idempotency_key,
        payload=payload, procedure_version=policy.procedure_version, now=now)


def check_approved_payload(policy, intent, binding, *, now):
    """Necessary integrity check ONLY; even True never grants native authority."""
    try:
        validate_effect_intent(intent)
        payload = intent['payload']
        if intent['tenant_id'] != policy.tenant_id or intent['procedure_version'] != policy.procedure_version:
            return False
        if (payload['tenant_id'], payload['mailbox_id'], payload['project_id']) != (
                policy.tenant_id, policy.mailbox_id, policy.project_id):
            return False
        if payload['consumer_policy_sha256'] != policy.digest() or payload['procedure_version'] != policy.procedure_version:
            return False
        if payload['procedure_class'] not in policy.allowed_classes or _utc(payload['expires_at']) <= _now(now):
            return False
        return approval_binding_matches(intent, binding, now=now)
    except (ContractError, KeyError, TypeError):
        return False


def _local_utc(value, timezone, fold):
    if type(value) is not str or re.fullmatch(r'\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}', value) is None:
        raise ContractError('local wall time requires seconds and no UTC offset')
    if fold is not None and (type(fold) is not int or fold not in (0, 1)):
        raise ContractError('fold must be 0, 1 or unspecified')
    try:
        local = datetime.fromisoformat(value)
        zone = ZoneInfo(timezone)
    except (ValueError, ZoneInfoNotFoundError, TypeError) as exc:
        raise ContractError('invalid local datetime or IANA timezone') from exc
    candidates = {}
    for candidate_fold in (0, 1):
        aware = local.replace(tzinfo=zone, fold=candidate_fold)
        utc = aware.astimezone(UTC)
        if utc.astimezone(zone).replace(tzinfo=None) == local:
            candidates[candidate_fold] = utc
    if not candidates:
        raise ContractError('nonexistent DST wall time cannot be resolved by fold')
    if len(set(candidates.values())) > 1 and fold is None:
        raise ContractError('ambiguous DST wall time requires explicit fold')
    chosen = 0 if fold is None else fold
    if chosen not in candidates:
        raise ContractError('invalid fold for wall time')
    return candidates[chosen]


@dataclass(frozen=True)
class Attendee:
    address: str
    role: str


@dataclass(frozen=True)
class Recurrence:
    """Narrow structural recurrence, never expanded or serialized into provider RRULE."""
    frequency: str
    interval: int
    until_date_inclusive: str

    def __post_init__(self):
        if self.frequency not in ('daily', 'weekly') or type(self.interval) is not int or self.interval < 1:
            raise ContractError('supported recurrence requires positive daily/weekly interval')
        _date(self.until_date_inclusive)


@dataclass(frozen=True)
class LinearDeadline:
    tenant_id: str
    project_id: str
    issue_id: str
    revision: str
    due_date: str

    def __post_init__(self):
        for key in ('tenant_id', 'project_id', 'issue_id', 'revision'):
            _text(getattr(self, key), key)
        _date(self.due_date)


@dataclass(frozen=True)
class CalendarDraft:
    calendar_id: str
    meeting_id: str | None
    scope: str
    series_master_id: str | None
    occurrence_original_start: str | None
    operation: str
    event_version: str | None
    timezone: str
    local_start: str
    local_end: str
    all_day: bool
    start_fold: int | None
    end_fold: int | None
    recurrence: Recurrence | None
    attendees: tuple[Attendee, ...]
    organizer: str
    destination: str
    subject: str
    body: str
    transaction_id: str
    linear_deadline: LinearDeadline | None
    previous_attendees: tuple[Attendee, ...]


def prepare_calendar(policy, draft, *, intent_id, idempotency_key, expires_at, now):
    _text(draft.calendar_id, 'calendar_id')
    _text(draft.transaction_id, 'transaction_id')
    _text(draft.subject, 'subject')
    if type(draft.body) is not str:
        raise ContractError('body must be text')
    if draft.operation not in ('create', 'update', 'cancel') or draft.scope not in ('single', 'series_master', 'occurrence'):
        raise ContractError('unsupported operation or target scope')
    if draft.operation == 'create':
        if draft.meeting_id is not None or draft.event_version is not None or draft.scope == 'occurrence':
            raise ContractError('creation cannot target existing meeting/occurrence')
    else:
        _text(draft.meeting_id, 'meeting_id')
        _text(draft.event_version, 'event_version')
    if draft.scope == 'occurrence':
        _text(draft.series_master_id, 'series_master_id')
        _utc(draft.occurrence_original_start)
        if draft.meeting_id == draft.series_master_id:
            raise ContractError('occurrence cannot target its series master')
    elif draft.scope == 'single':
        if draft.series_master_id is not None or draft.occurrence_original_start is not None:
            raise ContractError('single instance cannot carry series/occurrence target')
    elif draft.occurrence_original_start is not None or (
            draft.operation != 'create' and draft.meeting_id != draft.series_master_id) or (
            draft.operation == 'create' and draft.series_master_id is not None):
        raise ContractError('series target identity must be explicit and consistent')
    if draft.recurrence is not None and (type(draft.recurrence) is not Recurrence or draft.scope != 'series_master'):
        raise ContractError('only explicit supported recurrence on series master')
    _text(draft.timezone, 'timezone')
    try:
        ZoneInfo(draft.timezone)
    except (ZoneInfoNotFoundError, ValueError) as exc:
        raise ContractError('IANA zone required for offline calculation') from exc
    if type(draft.all_day) is not bool:
        raise ContractError('all_day must be explicit boolean')
    if draft.all_day:
        start, end = _date(draft.local_start), _date(draft.local_end)
        if end <= start or draft.start_fold is not None or draft.end_fold is not None:
            raise ContractError('all-day requires increasing exclusive end and no folds')
        time = {'all_day': True, 'timezone': draft.timezone, 'start_date': draft.local_start,
                'end_date_exclusive': draft.local_end}
    else:
        start = _local_utc(draft.local_start, draft.timezone, draft.start_fold)
        end = _local_utc(draft.local_end, draft.timezone, draft.end_fold)
        if end <= start:
            raise ContractError('timed end must follow start in UTC')
        time = {'all_day': False, 'timezone': draft.timezone,
                'local_start': draft.local_start, 'local_end': draft.local_end,
                'start_fold': draft.start_fold, 'end_fold': draft.end_fold,
                'start_utc': _iso(start), 'end_utc': _iso(end)}
    if draft.recurrence is not None:
        local_start_date = _date(draft.local_start[:10])
        if _date(draft.recurrence.until_date_inclusive) < local_start_date:
            raise ContractError('recurrence ends before local start')
    _tuple(draft.attendees, 'attendees')
    _tuple(draft.previous_attendees, 'previous_attendees')
    if draft.operation == 'create' and draft.previous_attendees:
        raise ContractError('creation cannot carry an existing attendee snapshot')
    # Existing attendees also receive updates/removals/cancellation. The trusted
    # runtime must independently retrieve this complete snapshot for event_version.
    notifications = tuple(dict.fromkeys(draft.previous_attendees + draft.attendees))
    to, cc = [], []
    for attendee in notifications:
        if type(attendee) is not Attendee or attendee.role not in ('required', 'optional'):
            raise ContractError('unsupported attendee role')
        (to if attendee.role == 'required' else cc).append(attendee.address)
    policy.check_recipients(draft.organizer, tuple(to), tuple(cc), (), require_any=False)
    if draft.destination not in ('outlook', 'google_projection'):
        raise ContractError('unsupported calendar destination')
    deadline = draft.linear_deadline
    if deadline is not None and (type(deadline) is not LinearDeadline or (
            deadline.tenant_id, deadline.project_id) != (policy.tenant_id, policy.project_id)):
        raise ContractError('deadline source outside Linear tenant/project')
    if draft.destination == 'google_projection' and (notifications or deadline is None):
        raise ContractError('Google projection requires Linear source and forbids invitees')
    if deadline is not None and (not draft.all_day or draft.local_start != deadline.due_date or
            (end - start).days != 1):
        raise ContractError('deadline projection must preserve one canonical Linear date')
    payload = _base(policy, 'meeting_notification' if notifications else 'fixed_internal_report', expires_at, now)
    payload.update(kind='calendar', calendar_id=draft.calendar_id, meeting_id=draft.meeting_id,
        scope=draft.scope, series_master_id=draft.series_master_id,
        occurrence_original_start=draft.occurrence_original_start, operation=draft.operation,
        event_version=draft.event_version, time=time,
        recurrence=asdict(draft.recurrence) if draft.recurrence else None,
        attendees=[asdict(a) for a in draft.attendees], organizer=draft.organizer,
        previous_attendees=[asdict(a) for a in draft.previous_attendees],
        notification_recipients={'to': to, 'cc': cc, 'bcc': []},
        notification_effect=bool(notifications), destination=draft.destination,
        subject=draft.subject, body=draft.body, transaction_id=draft.transaction_id,
        provider_timezone_mapping='unqualified',
        linear_deadline=asdict(deadline) if deadline else None,
        deadline_authority='linear' if deadline else None,
        projection_direction='linear_to_calendar' if deadline else None,
        meeting_invitation_authority='outlook')
    return make_effect_intent(intent_id=intent_id, tenant_id=policy.tenant_id,
        operation_type='communications.calendar.' + draft.operation, idempotency_key=idempotency_key,
        payload=payload, procedure_version=policy.procedure_version, now=now)


def calendar_may_rewrite_linear(_payload):
    return False


@dataclass(frozen=True)
class ReconciliationQuery:
    tenant_id: str
    mailbox_id: str
    intent_id: str
    payload_sha256: str
    correlation_id: str
    external_id: str | None
    transaction_id: str | None
    provider: str = 'microsoft_graph_v1_conditional'

    @classmethod
    def from_intent(cls, intent, *, external_id):
        validate_effect_intent(intent)
        if intent['payload'].get('destination') != 'outlook':
            raise ContractError('conditional Graph evidence requires Outlook destination; other completion is gated')
        if external_id is not None:
            _text(external_id, 'external_id')
        return cls(intent['tenant_id'], intent['payload']['mailbox_id'], intent['intent_id'],
            intent['payload_sha256'], intent['idempotency_key'], external_id,
            intent['payload'].get('transaction_id'))


@dataclass(frozen=True)
class ProviderEvidence:
    """Synthetic evidence metadata. A real runtime must retrieve and authenticate it."""
    tenant_id: str
    mailbox_id: str
    intent_id: str
    payload_sha256: str
    correlation_id: str
    external_id: str
    provider: str
    outcome: str
    evidence_ref: str


def classify_graph_response(status):
    """Conditional Graph REST v1.0 sendMail semantics, no account qualification."""
    if type(status) is not int or status != 202:
        raise ContractError('only documented sendMail 202 fixture supported')
    return 'accepted_pending'


def recovery_action(intent, *, destination):
    """Describe the next gated step; never submit or authorize it."""
    validate_effect_intent(intent)
    if destination != intent['payload']['destination']:
        raise ContractError('destination change requires a separate intent and approval')
    if intent['state'] in ('dispatched', 'outcome_unknown'):
        return 'reconcile_existing_submission'
    if is_transition_allowed(intent['state'], 'dispatched'):
        return 'native_dispatch_gate'
    return 'no_submission_edge'


def submission_permitted(intent, *, destination):
    """This package cannot dispatch. Unknown/dispatched also have no retry edge."""
    validate_effect_intent(intent)
    return False


def reconcile_evidence(intent, query, evidence):
    """Return a proposed common state after exact fixture identity validation only."""
    validate_effect_intent(intent)
    if intent['state'] not in ('dispatched', 'outcome_unknown'):
        raise ContractError('reconciliation requires submitted or unknown state')
    expected = ReconciliationQuery.from_intent(intent, external_id=query.external_id)
    if query != expected or query.provider != 'microsoft_graph_v1_conditional':
        raise ContractError('query differs from exact effect identity')
    for key in ('tenant_id', 'mailbox_id', 'intent_id', 'payload_sha256', 'correlation_id', 'provider'):
        if getattr(evidence, key) != getattr(query, key):
            raise ContractError('evidence identity mismatch')
    _text(evidence.evidence_ref, 'evidence_ref')
    _text(evidence.external_id, 'external_id')
    if query.external_id is None or evidence.external_id != query.external_id:
        raise ContractError('external ID must be resolved and bound before confirming')
    if evidence.outcome == 'accepted_pending':
        return intent['state']
    payload = intent['payload']
    completion = 'delivered' if payload['kind'] == 'mail' else {
        'create': 'event_created', 'update': 'event_updated', 'cancel': 'event_cancelled'
    }[payload['operation']]
    target = 'confirmed' if evidence.outcome == completion else (
        'failed_confirmed' if evidence.outcome == 'failed_confirmed' else None)
    if target is None or not is_transition_allowed(intent['state'], target):
        raise ContractError('evidence does not permit a common state transition')
    return target
