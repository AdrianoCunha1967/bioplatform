"""Internal PostgreSQL16/psycopg3 persistence; no provider or authority adapter.

Caller MUST independently authenticate the native decision, verify source/target
freshness and binding, then revalidate authorization immediately before external
I/O. A supplied binding/evidence dictionary is integrity input, never authority.
Only a fresh successful claim COMMIT can permit the caller's separately gated
single dispatch. Readback is observation and NEVER permission to resend.
"""
from contextlib import contextmanager
from datetime import UTC, datetime, timedelta
from uuid import UUID
from functools import wraps

from psycopg import Error as PsycopgError

from psycopg.pq import TransactionStatus, PipelineStatus
from psycopg.types.json import Jsonb

from .protocol import canonical_json, validate_effect_intent, is_transition_allowed


class LedgerError(Exception):
    """Invalid persistence context or inconsistent stored data."""


class StorageError(LedgerError):
    """Sanitized driver error; no SQL, payload, DSN or driver detail is exposed."""
    def __init__(self, sqlstate):
        super().__init__('database operation failed; reconcile before further action')
        self.sqlstate = sqlstate if sqlstate in {
            '23505','23503','23514','23502','40001','40P01','55P03','57014',
            '08000','08003','08006','08007','08P01','57P01','25P02',
        } else None


def _safe_driver(function):
    @wraps(function)
    def wrapped(*args, **kwargs):
        try:
            return function(*args, **kwargs)
        except PsycopgError as exc:
            raise StorageError(exc.sqlstate) from None
    return wrapped


class FenceRejected(LedgerError):
    """No mutation; caller must reconcile current state, never blindly retry I/O."""


class CommitUnconfirmed(LedgerError):
    """COMMIT acknowledgement absent. Read same identity on a new connection."""
    def __init__(self, identity):
        super().__init__('COMMIT unconfirmed; reconcile the same identity without resend')
        self.identity = identity


def _uuid(value):
    if type(value) is not str or str(UUID(value)) != value:
        raise LedgerError('canonical UUID required')


def _idle(conn):
    if (not conn.autocommit or conn.info.transaction_status != TransactionStatus.IDLE
            or conn.info.pipeline_status != PipelineStatus.OFF):
        raise LedgerError('dedicated idle autocommit connection outside pipeline required')


@contextmanager
def _write(conn, identity):
    _idle(conn)
    conn.execute('BEGIN ISOLATION LEVEL READ COMMITTED')
    try:
        conn.execute('SET LOCAL synchronous_commit = on')
        conn.execute("SET LOCAL TIME ZONE 'UTC'")
        if conn.execute("SHOW fsync").fetchone()[0] != 'on':
            raise LedgerError('fsync must be enabled')
        yield
    except BaseException:
        # This helper has not sent COMMIT. Preserve original error if disconnected.
        try: conn.execute('ROLLBACK')
        except Exception: pass
        raise
    try:
        conn.execute('COMMIT')
    except Exception as exc:
        # Do not downgrade to a known rollback or issue another claim.
        raise CommitUnconfirmed(identity) from None


def _read(conn, tenant_id, intent_id, attempt_id=None):
    # One statement snapshot, never combine separately fetched head/effect versions.
    row = conn.execute('''SELECT to_jsonb(e),to_jsonb(h),to_jsonb(a),
        COALESCE((SELECT jsonb_agg(jsonb_build_object('link',to_jsonb(l),'receipt',to_jsonb(r))
            ORDER BY l.intent_version)
            FROM bioplatform_integration.attempt_receipts l
            JOIN bioplatform_integration.execution_receipts r ON r.receipt_id=l.receipt_id
            WHERE (l.tenant_id,l.intent_id,l.attempt_id)=(a.tenant_id,a.intent_id,a.attempt_id)), '[]'::jsonb)
        FROM bioplatform_integration.effect_intents e
        LEFT JOIN bioplatform_integration.dispatch_heads h
          ON (h.tenant_id,h.intent_id)=(e.tenant_id,e.intent_id)
        LEFT JOIN bioplatform_integration.dispatch_attempts a
          ON (a.tenant_id,a.intent_id)=(e.tenant_id,e.intent_id)
          AND a.attempt_id=COALESCE(%s::uuid,h.active_attempt_id)
        WHERE e.tenant_id=%s AND e.intent_id=%s::uuid''',
        (attempt_id,tenant_id,intent_id)).fetchone()
    if row is None: return None
    result=dict(effect=row[0],head=row[1],attempt=row[2],receipts=row[3])
    # JSONB timestamp rendering follows session timezone. Export canonical UTC
    # without relying on the caller's connection setting (including after restart).
    for record in (result['effect'], result['head'], result['attempt']):
        if record is not None:
            for key in ('created_at','updated_at','authorization_expires_at','reserved_at'):
                if record.get(key) is not None:
                    record[key]=datetime.fromisoformat(record[key]).astimezone(UTC).isoformat()
    for linked in result['receipts']:
        receipt=linked['receipt']
        # Only typed receipt timestamps are normalized. Opaque payload/refs stay data.
        for key in ('occurred_at','recorded_at'):
            receipt[key]=datetime.fromisoformat(receipt[key]).astimezone(UTC).isoformat()
    return result


def _validate_snapshot(s):
    if s is None: raise FenceRejected('intent missing')
    e=s['effect'];a=s['attempt'];h=s['head']
    fields=('schema','intent_id','tenant_id','operation_type','idempotency_key','payload',
            'payload_sha256','procedure_version','created_at','state','version','authorization_ref')
    # JSONB does not validate canonical payload digest; recompute before every claim/result.
    validate_effect_intent({k:e[k] for k in fields})
    if h is None:
        if a is not None: raise LedgerError('attempt without head')
        return
    if a is None or h['active_attempt_id']!=a['attempt_id']:
        raise LedgerError('head without matching attempt')
    for key in ('tenant_id','intent_id','operation_type','idempotency_key',
                'payload_sha256','procedure_version'):
        if a[key]!=e[key]: raise LedgerError('immutable attempt binding drift')
    if h['effect_version']!=a['current_version']:
        raise LedgerError('head/attempt version drift')
    if e['state'] in ('dispatched','outcome_unknown','confirmed','failed_confirmed','reconciled'):
        if (e['version'],e['state'])!=(a['current_version'],a['state']):
            raise LedgerError('effect/head/attempt drift')
        if e['authorization_ref']!=a['authorization_ref'] or e['authorization_expires_at']!=a['authorization_expires_at']:
            raise LedgerError('authorization drift')


@_safe_driver
def snapshot(conn, *, tenant_id, intent_id):
    """Consistent current effect/head/attempt. Observation only, never resend grant."""
    _idle(conn);_uuid(intent_id)
    s=_read(conn,tenant_id,intent_id)
    if s is not None: _validate_snapshot(s)
    return s


@_safe_driver
def read_attempt(conn, *, tenant_id, intent_id, attempt_id):
    """Read SAME attempt after missing COMMIT ack. Absent/unknown => hold, not retry.

    Historical attempt can differ from current head; this never supplies a current
    reconciliation fence. Use snapshot for current reconciliation decisions.
    """
    _idle(conn);_uuid(intent_id);_uuid(attempt_id)
    s=_read(conn,tenant_id,intent_id,attempt_id)
    if s is None or s['attempt'] is None: return None
    return s


def _lock(conn, tenant_id, intent_id):
    # Separate completed command BEFORE clock_timestamp expiry predicate.
    if conn.execute('''SELECT intent_id FROM bioplatform_integration.effect_intents
        WHERE tenant_id=%s AND intent_id=%s::uuid FOR UPDATE''',
        (tenant_id,intent_id)).fetchone() is None:
        raise FenceRejected('intent missing')
    # Lock the existing sidecars too. Every writer must take effect -> head/attempt
    # in this order; effect locking serializes initial head creation.
    conn.execute('''SELECT h.active_attempt_id FROM bioplatform_integration.dispatch_heads h
        JOIN bioplatform_integration.dispatch_attempts a
          ON (a.tenant_id,a.intent_id,a.attempt_id)=(h.tenant_id,h.intent_id,h.active_attempt_id)
        WHERE h.tenant_id=%s AND h.intent_id=%s::uuid FOR UPDATE OF h,a''',
        (tenant_id,intent_id)).fetchone()


@_safe_driver
def claim(conn, *, binding, expected_version, attempt_id):
    """Reserve one dispatch and active head atomically, return AFTER confirmed COMMIT.

    No authority is established here. Native verification/revocation and freshness
    belong to the trusted future caller, not a client/agent-provided binding.
    """
    _uuid(attempt_id)
    required={'tenant_id','intent_id','operation_type','idempotency_key','payload_sha256',
              'procedure_version','authorization_ref','authorization_expires_at'}
    if type(binding) is not dict or set(binding)!=required:
        raise LedgerError('exact binding required')
    canonical_json({k:v.isoformat() if isinstance(v,datetime) else v for k,v in binding.items()})
    _uuid(binding['intent_id'])
    if type(expected_version) is not int or expected_version<0: raise LedgerError('invalid version')
    tenant=binding['tenant_id'];intent=binding['intent_id']
    with _write(conn,dict(tenant_id=tenant,intent_id=intent,attempt_id=attempt_id)):
        _lock(conn,tenant,intent)
        before=_read(conn,tenant,intent);_validate_snapshot(before)
        previous=before['attempt']
        if previous is not None and (previous['state']!='failed_confirmed'
                or expected_version<=previous['current_version']):
            raise FenceRejected('previous attempt not safely closed and freshly authorized')
        advanced=conn.execute('''UPDATE bioplatform_integration.effect_intents
            SET state='dispatched',version=version+1,updated_at=clock_timestamp()
            WHERE tenant_id=%s AND intent_id=%s::uuid AND state='authorized' AND version=%s
            AND operation_type=%s AND idempotency_key=%s AND payload_sha256=%s
            AND procedure_version=%s AND authorization_ref=%s
            AND authorization_expires_at IS NOT DISTINCT FROM %s::timestamptz
            AND (authorization_expires_at IS NULL OR authorization_expires_at>clock_timestamp())
            RETURNING version''',(tenant,intent,expected_version,binding['operation_type'],
                binding['idempotency_key'],binding['payload_sha256'],binding['procedure_version'],
                binding['authorization_ref'],binding['authorization_expires_at'])).fetchone()
        if advanced is None: raise FenceRejected('claim binding/version/state/expiry rejected')
        version=advanced[0]
        conn.execute('''INSERT INTO bioplatform_integration.dispatch_attempts
            (attempt_id,tenant_id,intent_id,authorized_version,dispatch_version,operation_type,
            idempotency_key,payload_sha256,procedure_version,authorization_ref,
            authorization_expires_at,state,current_version)
            VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,'dispatched',%s)''',
            (attempt_id,tenant,intent,expected_version,version,binding['operation_type'],
            binding['idempotency_key'],binding['payload_sha256'],binding['procedure_version'],
            binding['authorization_ref'],binding['authorization_expires_at'],version))
        conn.execute('''INSERT INTO bioplatform_integration.dispatch_heads
            (tenant_id,intent_id,active_attempt_id,effect_version) VALUES (%s,%s,%s,%s)
            ON CONFLICT (tenant_id,intent_id) DO UPDATE SET
            active_attempt_id=EXCLUDED.active_attempt_id,effect_version=EXCLUDED.effect_version''',
            (tenant,intent,attempt_id,version))
        result=_read(conn,tenant,intent);_validate_snapshot(result)
    return result


def _receipt(receipt, target):
    required={'receipt_id','state','occurred_at','implementation_version','external_refs','evidence_refs','version_refs'}
    if type(receipt) is not dict or set(receipt)!=required or receipt['state']!=target:
        raise LedgerError('exact receipt fields and target required')
    _uuid(receipt['receipt_id'])
    at=receipt['occurred_at']
    if not isinstance(at,datetime) or at.tzinfo is None or at.utcoffset()!=timedelta(0):
        raise LedgerError('UTC receipt time required')
    canonical_json(dict(receipt,occurred_at=at.isoformat()))
    impl=receipt['implementation_version']
    if type(impl) is not str or not impl or impl!=impl.strip(): raise LedgerError('implementation required')
    if type(receipt['external_refs']) is not list or type(receipt['evidence_refs']) is not list or type(receipt['version_refs']) is not dict:
        raise LedgerError('invalid receipt containers')
    for ref in receipt['external_refs']:
        if type(ref) is not dict or set(ref)!={'system','id'} or any(type(v) is not str or not v or v!=v.strip() for v in ref.values()):
            raise LedgerError('invalid external reference')
    if any(type(v) is not str or not v or v!=v.strip() for v in receipt['evidence_refs']):
        raise LedgerError('invalid evidence references')
    if target in ('confirmed','failed_confirmed') and not receipt['evidence_refs']:
        raise LedgerError('trusted positive evidence required; HTTP status is insufficient')


@_safe_driver
def record_result(conn, *, tenant_id, intent_id, attempt_id, expected_version, target, receipt):
    """Atomically fence effect+active attempt and append v1 receipt plus sidecar link.

    INTERNAL trusted evidence input only. Reference presence does not authenticate
    evidence. Future adapters must establish positive confirmed-failure evidence;
    generic HTTP status/timeout is never confirmed failure. No retry/rearm here.
    """
    _uuid(intent_id);_uuid(attempt_id);_receipt(receipt,target)
    if type(expected_version) is not int or expected_version<0: raise LedgerError('invalid version')
    with _write(conn,dict(tenant_id=tenant_id,intent_id=intent_id,attempt_id=attempt_id,receipt_id=receipt['receipt_id'])):
        _lock(conn,tenant_id,intent_id)
        current=_read(conn,tenant_id,intent_id);_validate_snapshot(current)
        e=current['effect'];a=current['attempt'];h=current['head']
        if (a is None or h['active_attempt_id']!=attempt_id or e['version']!=expected_version
                or not is_transition_allowed(e['state'],target)
                or (e['state'],target) not in {('dispatched','outcome_unknown'),('dispatched','confirmed'),
                    ('outcome_unknown','confirmed'),('outcome_unknown','failed_confirmed'),('confirmed','reconciled')}):
            raise FenceRejected('result version/attempt/state rejected')
        version=expected_version+1
        advanced=conn.execute('''UPDATE bioplatform_integration.effect_intents e SET state=%s,version=%s,
            updated_at=clock_timestamp() WHERE tenant_id=%s AND intent_id=%s
            AND version=%s AND state=%s AND EXISTS (
                SELECT FROM bioplatform_integration.dispatch_heads h
                WHERE (h.tenant_id,h.intent_id)=(e.tenant_id,e.intent_id)
                AND h.active_attempt_id=%s AND h.effect_version=%s) RETURNING version''',
            (target,version,tenant_id,intent_id,expected_version,e['state'],attempt_id,expected_version)).fetchone()
        if advanced is None: raise FenceRejected('atomic result CAS rejected')
        updated=conn.execute('''UPDATE bioplatform_integration.dispatch_attempts SET state=%s,current_version=%s
            WHERE tenant_id=%s AND intent_id=%s AND attempt_id=%s AND current_version=%s AND state=%s''',
            (target,version,tenant_id,intent_id,attempt_id,expected_version,e['state']))
        if updated.rowcount!=1: raise FenceRejected('attempt CAS rejected')
        updated=conn.execute('''UPDATE bioplatform_integration.dispatch_heads SET effect_version=%s
            WHERE tenant_id=%s AND intent_id=%s AND active_attempt_id=%s AND effect_version=%s''',
            (version,tenant_id,intent_id,attempt_id,expected_version))
        if updated.rowcount!=1: raise FenceRejected('head CAS rejected')
        conn.execute('''INSERT INTO bioplatform_integration.execution_receipts
            (receipt_id,intent_id,tenant_id,intent_version,state,occurred_at,procedure_version,
            implementation_version,external_refs,evidence_refs,version_refs)
            VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)''',
            (receipt['receipt_id'],intent_id,tenant_id,version,target,receipt['occurred_at'],e['procedure_version'],
            receipt['implementation_version'],Jsonb(receipt['external_refs']),Jsonb(receipt['evidence_refs']),Jsonb(receipt['version_refs'])))
        conn.execute('''INSERT INTO bioplatform_integration.attempt_receipts
            (receipt_id,tenant_id,intent_id,attempt_id,intent_version) VALUES (%s,%s,%s,%s,%s)''',
            (receipt['receipt_id'],tenant_id,intent_id,attempt_id,version))
        result=_read(conn,tenant_id,intent_id);_validate_snapshot(result)
    return result
