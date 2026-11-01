"""Real PostgreSQL tests; invoked only by the private fresh-cluster harness."""
import threading
import time
import unittest
from datetime import UTC, datetime, timedelta
from uuid import uuid4

CONNECT = None
RESTART = None


class AttemptLedgerTests(unittest.TestCase):
    def setUp(self):
        if CONNECT is None:
            raise RuntimeError("run only through explicit private PostgreSQL harness")
        from integrations.common import attempt_ledger
        self.api = attempt_ledger
        self.conn = CONNECT()
        self.intent = str(uuid4())
        self.binding = dict(tenant_id='synthetic', intent_id=self.intent,
                            operation_type='synthetic.write', idempotency_key=self.intent,
                            payload_sha256='44136fa355b3678a1146ad16f7e8649e94fb4fc21fe77e8310c060f61caaff8a',
                            procedure_version='synthetic-v1', authorization_ref='native-synthetic-ref',
                            authorization_expires_at=None)
        self.conn.execute('''INSERT INTO bioplatform_integration.effect_intents
            (intent_id,tenant_id,operation_type,idempotency_key,payload,payload_sha256,
            procedure_version,created_at,updated_at,state,version,authorization_ref)
            VALUES (%s,'synthetic','synthetic.write',%s,'{}',%s,'synthetic-v1',
            clock_timestamp(),clock_timestamp(),'authorized',3,'native-synthetic-ref')''',
            (self.intent, self.intent, self.binding['payload_sha256']))
        self.addCleanup(self.conn.close)

    def claim(self, conn=None, **changes):
        binding = dict(self.binding)
        binding.update(changes)
        return self.api.claim(conn or self.conn, binding=binding, expected_version=3,
                              attempt_id=str(uuid4()))

    def snap(self):
        return self.api.snapshot(self.conn, tenant_id='synthetic', intent_id=self.intent)

    def receipt(self, state):
        return dict(receipt_id=str(uuid4()), state=state,
                    occurred_at=datetime.now(UTC), implementation_version='synthetic-test-v1',
                    external_refs=[], evidence_refs=['synthetic:trusted-observation'], version_refs={})

    def result(self, attempt, version, state, receipt=None):
        return self.api.record_result(self.conn, tenant_id='synthetic', intent_id=self.intent,
            attempt_id=attempt, expected_version=version, target=state,
            receipt=receipt or self.receipt(state))

    def test_claim_commits_attempt_head_and_cas_one_winner(self):
        # Missing atomic reservation / state CAS would permit two dispatches.
        barrier = threading.Barrier(2)
        results = []
        errors = []
        def worker():
            with CONNECT() as c:
                barrier.wait(3)
                try: results.append(self.claim(c))
                except self.api.FenceRejected: results.append(None)
                except Exception as exc: errors.append(exc)
        threads = [threading.Thread(target=worker) for _ in range(2)]
        for t in threads: t.start()
        for t in threads: t.join(6)
        self.assertTrue(all(not t.is_alive() for t in threads))
        self.assertEqual(errors, [])
        self.assertEqual(sum(r is not None for r in results), 1)
        s = self.snap()
        self.assertEqual((s['effect']['state'], s['effect']['version']), ('dispatched', 4))
        self.assertEqual(s['head']['active_attempt_id'], s['attempt']['attempt_id'])
        self.assertEqual(s['attempt']['authorized_version'], 3)

    def test_binding_and_version_mismatches_leave_no_attempt(self):
        for changes in [dict(tenant_id='other'), dict(payload_sha256='0'*64),
                        dict(procedure_version='other'), dict(authorization_ref='other'),
                        dict(operation_type='synthetic.other'), dict(idempotency_key='other'),
                        dict(authorization_expires_at=datetime.now(UTC))]:
            with self.assertRaises(self.api.FenceRejected): self.claim(**changes)
        with self.assertRaises(self.api.FenceRejected):
            self.api.claim(self.conn,binding=self.binding,expected_version=2,attempt_id=str(uuid4()))
        s = self.snap()
        self.assertEqual(s['effect']['state'], 'authorized')
        self.assertIsNone(s['head'])

    def test_expiry_is_evaluated_after_observed_lock_wait(self):
        expiry = datetime.now(UTC) + timedelta(seconds=1)
        self.binding['authorization_expires_at'] = expiry
        self.conn.execute('UPDATE bioplatform_integration.effect_intents SET authorization_expires_at=%s WHERE intent_id=%s',(expiry,self.intent))
        locker = CONNECT(); worker_conn = CONNECT(); done=threading.Event(); results=[]
        self.addCleanup(locker.close); self.addCleanup(worker_conn.close)
        locker.execute('BEGIN')
        locker.execute('SELECT intent_id FROM bioplatform_integration.effect_intents WHERE intent_id=%s FOR UPDATE',(self.intent,))
        pid = worker_conn.info.backend_pid
        def run():
            try: self.claim(worker_conn); results.append('claimed')
            except self.api.FenceRejected: results.append('rejected')
            finally: done.set()
        t=threading.Thread(target=run);t.start()
        try:
            deadline=time.monotonic()+3
            while time.monotonic()<deadline:
                row=self.conn.execute('SELECT wait_event_type FROM pg_stat_activity WHERE pid=%s',(pid,)).fetchone()
                if row and row[0]=='Lock': break
                self.assertFalse(done.wait(.02))
            else: self.fail('did not observe real row lock wait')
            while datetime.now(UTC)<=expiry: time.sleep(.02)
        finally:
            locker.execute('COMMIT');t.join(5)
        self.assertEqual(results,['rejected'])
        self.assertIsNone(self.snap()['attempt'])

    def test_unknown_blocks_dispatch_and_old_attempt_receipt(self):
        s = self.claim(); aid=s['attempt']['attempt_id']
        self.result(aid,4,'outcome_unknown')
        before=self.snap()
        with self.assertRaises(self.api.FenceRejected): self.claim()
        with self.assertRaises(self.api.FenceRejected): self.result(str(uuid4()),5,'confirmed')
        with self.assertRaises(self.api.FenceRejected): self.result(aid,4,'confirmed')
        self.assertEqual(self.snap(),before)
        s=self.result(aid,5,'failed_confirmed')
        self.assertEqual(s['effect']['state'],'failed_confirmed')

    def test_receipt_insert_failure_rolls_back_effect_attempt_and_head(self):
        aid=self.claim()['attempt']['attempt_id']
        receipt=self.receipt('outcome_unknown')
        self.result(aid,4,'outcome_unknown',receipt)
        before=self.snap()
        receipt=dict(receipt,state='confirmed')
        with self.assertRaises(self.api.StorageError) as caught: self.result(aid,5,'confirmed',receipt)
        self.assertEqual(caught.exception.sqlstate,'23505')
        self.assertNotIn('duplicate',str(caught.exception))
        self.assertEqual(self.snap(),before)
        self.assertEqual(self.conn.execute('SELECT count(*) FROM bioplatform_integration.attempt_receipts WHERE attempt_id=%s',(aid,)).fetchone()[0],1)

    def test_same_attempt_readback_is_observation_not_redispatch_permission(self):
        aid=str(uuid4())
        # Deliberately discard the confirmed return, modeling lost caller knowledge.
        self.api.claim(self.conn,binding=self.binding,expected_version=3,attempt_id=aid)
        observed=self.api.read_attempt(self.conn,tenant_id='synthetic',intent_id=self.intent,attempt_id=aid)
        self.assertEqual(observed['attempt']['attempt_id'],aid)
        with self.assertRaises(self.api.FenceRejected):
            self.api.claim(self.conn,binding=self.binding,expected_version=3,attempt_id=aid)
        self.assertIsNone(self.api.read_attempt(self.conn,tenant_id='other',intent_id=self.intent,attempt_id=aid))

    def test_restart_preserves_committed_attempt_head(self):
        before=self.claim()
        self.conn.close()
        RESTART()
        self.conn=CONNECT();self.addCleanup(self.conn.close)
        self.assertEqual(self.snap(),before)

    def test_nested_transaction_cannot_report_commit(self):
        self.conn.execute('BEGIN')
        try:
            with self.assertRaises(self.api.LedgerError): self.claim()
        finally: self.conn.execute('ROLLBACK')
        self.assertIsNone(self.snap()['attempt'])

    def test_corrupted_payload_digest_cannot_be_claimed(self):
        # SQL JSON object/digest syntax checks do not verify their equality.
        self.conn.execute("UPDATE bioplatform_integration.effect_intents SET payload='{" + '"changed":true' + "}' WHERE intent_id=%s",(self.intent,))
        from integrations.common.protocol import ContractError
        with self.assertRaises(ContractError): self.claim()
        self.assertEqual(self.conn.execute('SELECT state FROM bioplatform_integration.effect_intents WHERE intent_id=%s',(self.intent,)).fetchone()[0],'authorized')
        self.assertEqual(self.conn.execute('SELECT count(*) FROM bioplatform_integration.dispatch_attempts WHERE intent_id=%s',(self.intent,)).fetchone()[0],0)

    def test_commit_acknowledgement_loss_reads_same_id_without_redispatch(self):
        import psycopg
        class LostAck(psycopg.Connection):
            def execute(inner, query, *args, **kwargs):
                value=super(LostAck,inner).execute(query,*args,**kwargs)
                if query=='COMMIT':
                    raise psycopg.OperationalError('synthetic acknowledgement loss after real COMMIT')
                return value
        c=CONNECT(connection_factory=LostAck);self.addCleanup(c.close)
        aid=str(uuid4())
        with self.assertRaises(self.api.CommitUnconfirmed) as caught:
            self.api.claim(c,binding=self.binding,expected_version=3,attempt_id=aid)
        self.assertEqual(caught.exception.identity['attempt_id'],aid)
        observed=self.api.read_attempt(self.conn,tenant_id='synthetic',intent_id=self.intent,attempt_id=aid)
        self.assertEqual(observed['attempt']['attempt_id'],aid)
        self.assertEqual(observed['effect']['state'],'dispatched')
        with self.assertRaises(self.api.FenceRejected):
            self.api.claim(self.conn,binding=self.binding,expected_version=3,attempt_id=aid)

    def test_actual_old_attempt_receipt_cannot_change_new_unknown(self):
        old=self.claim()['attempt']['attempt_id']
        self.result(old,4,'outcome_unknown');self.result(old,5,'failed_confirmed')
        # Test fixture models a separately trusted fresh validation/auth cycle.
        # No production helper offers rearm or authorization.
        self.conn.execute("UPDATE bioplatform_integration.effect_intents SET state='authorized',version=10 WHERE intent_id=%s",(self.intent,))
        new=str(uuid4())
        self.api.claim(self.conn,binding=self.binding,expected_version=10,attempt_id=new)
        self.result(new,11,'outcome_unknown')
        before=self.snap()
        with self.assertRaises(self.api.FenceRejected): self.result(old,12,'confirmed')
        with self.assertRaises(self.api.FenceRejected): self.result(old,12,'failed_confirmed')
        self.assertEqual(self.snap(),before)
        history=self.api.read_attempt(self.conn,tenant_id='synthetic',intent_id=self.intent,attempt_id=old)
        self.assertEqual(history['attempt']['state'],'failed_confirmed')
        self.assertEqual(history['head']['active_attempt_id'],new)

    def test_failure_evidence_and_state_edges_are_required(self):
        aid=self.claim()['attempt']['attempt_id']
        before=self.snap()
        with self.assertRaises(self.api.FenceRejected): self.result(aid,4,'failed_confirmed')
        self.result(aid,4,'outcome_unknown')
        receipt=self.receipt('failed_confirmed');receipt['evidence_refs']=[]
        with self.assertRaises(self.api.LedgerError): self.result(aid,5,'failed_confirmed',receipt)
        self.assertEqual(self.snap()['effect']['state'],'outcome_unknown')

    def test_receipt_timestamps_stay_utc_after_session_timezone_change(self):
        aid=self.claim()['attempt']['attempt_id']
        receipt=self.receipt('outcome_unknown')
        # Timestamp-looking user strings are opaque data and must stay untouched.
        receipt['version_refs']={'opaque':'2026-11-01T03:00:00+03:00'}
        committed=self.result(aid,4,'outcome_unknown',receipt)
        self.conn.execute("SET TIME ZONE INTERVAL '+03:00' HOUR TO MINUTE")
        observed=self.snap()
        self.assertEqual(observed,committed)
        same=self.api.read_attempt(self.conn,tenant_id='synthetic',intent_id=self.intent,attempt_id=aid)
        self.assertEqual(same,committed)
        stored=observed['receipts'][0]['receipt']
        self.assertTrue(stored['occurred_at'].endswith('+00:00'))
        self.assertTrue(stored['recorded_at'].endswith('+00:00'))
        self.assertEqual(stored['version_refs']['opaque'],'2026-11-01T03:00:00+03:00')

    def test_receipt_link_enforces_tenant_intent_and_version_tuple(self):
        import psycopg
        aid=self.claim()['attempt']['attempt_id']
        before=self.snap()
        other_tenant_intent=str(uuid4());other_intent=str(uuid4())
        for tenant,identity in [('other-synthetic',other_tenant_intent),('synthetic',other_intent)]:
            self.conn.execute('''INSERT INTO bioplatform_integration.effect_intents
                (intent_id,tenant_id,operation_type,idempotency_key,payload,payload_sha256,
                 procedure_version,created_at,updated_at,state,version,authorization_ref)
                SELECT %s,%s,operation_type,%s,payload,payload_sha256,procedure_version,
                created_at,updated_at,state,version,authorization_ref
                FROM bioplatform_integration.effect_intents WHERE intent_id=%s''',
                (identity,tenant,identity,self.intent))
        for label,tenant,identity,version in [
                ('wrong_tenant','other-synthetic',other_tenant_intent,4),
                ('wrong_intent','synthetic',other_intent,4),
                ('wrong_version','synthetic',self.intent,999)]:
            with self.subTest(label=label):
                rid=str(uuid4())
                self.conn.execute('''INSERT INTO bioplatform_integration.execution_receipts
                    (receipt_id,tenant_id,intent_id,intent_version,state,occurred_at,
                     procedure_version,implementation_version)
                    VALUES (%s,%s,%s,%s,'outcome_unknown',clock_timestamp(),'synthetic-v1','test')''',
                    (rid,tenant,identity,version))
                with self.conn.transaction(force_rollback=True):
                    with self.assertRaises(psycopg.errors.ForeignKeyViolation):
                        self.conn.execute('''INSERT INTO bioplatform_integration.attempt_receipts
                            (receipt_id,tenant_id,intent_id,attempt_id,intent_version)
                            VALUES (%s,'synthetic',%s,%s,4)''',(rid,self.intent,aid))
                self.assertEqual(self.snap(),before)
        valid=self.result(aid,4,'outcome_unknown')
        self.assertEqual(len(valid['receipts']),1)
        link=valid['receipts'][0]['link'];stored=valid['receipts'][0]['receipt']
        self.assertEqual((link['tenant_id'],link['intent_id'],link['intent_version']),
                         ('synthetic',self.intent,5))
        self.assertEqual((stored['tenant_id'],stored['intent_id'],stored['intent_version']),
                         ('synthetic',self.intent,5))
