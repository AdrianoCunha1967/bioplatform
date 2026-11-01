"""Synthetic discriminants. Each denial starts from an eligible positive control."""
import copy
from dataclasses import FrozenInstanceError, replace
from datetime import UTC, datetime
import unittest

from integrations.common.protocol import ContractError, payload_hash
from integrations.mail_calendar import contracts as c

NOW = datetime(2026, 10, 31, 12, tzinfo=UTC)
EXPIRY = '2026-11-01T12:00:00Z'
INTENT = '12345678-1234-4234-8234-123456789abc'


def policy():
    return c.ConsumerPolicy('tenant-a', 'mailbox-a', 'project-a',
        ('agent@example.invalid',), ('to@example.invalid',),
        ('cc@example.invalid',), ('bcc@example.invalid',),
        ('fixed_internal_report', 'meeting_notification'), 'report/1', 1, 1, 1, 3)


def attachment():
    return c.Attachment('report.txt', 'text/plain', b'original\r\n',
        c.DocumentRef('drive', 'tenant-a', 'project-a', 'doc-a', 'rev-1', 'immutable://doc-a/rev-1'))


def message():
    return c.MailDraft('agent@example.invalid', ('to@example.invalid',),
        ('cc@example.invalid',), ('bcc@example.invalid',), 'Report', 'Body',
        'text/plain', b'Subject: Report\r\n\r\nBody', (attachment(),))


def mail(**kwargs):
    return c.prepare_mail(policy(), kwargs.pop('message', message()),
        intent_id=INTENT, idempotency_key='mail-correlation-a',
        procedure_class='fixed_internal_report', expires_at=EXPIRY, now=NOW, **kwargs)


def approved(intent):
    intent = copy.deepcopy(intent)
    intent.update(state='authorized', authorization_ref='native:decision-a')
    binding = {key: intent[key] for key in ('intent_id', 'tenant_id', 'operation_type',
        'idempotency_key', 'payload_sha256', 'procedure_version')}
    binding.update(approval_ref='native:decision-a', expires_at=EXPIRY)
    return intent, binding


def calendar(**changes):
    value = dict(calendar_id='cal-a', meeting_id='meeting-a', scope='single',
        series_master_id=None, occurrence_original_start=None, operation='update',
        event_version='etag-1', timezone='America/Sao_Paulo',
        local_start='2026-10-31T09:00:00', local_end='2026-10-31T10:00:00',
        all_day=False, start_fold=None, end_fold=None, recurrence=None,
        attendees=(), organizer='agent@example.invalid', destination='outlook',
        subject='Review', body='Agenda', transaction_id='transaction-a',
        linear_deadline=None, previous_attendees=())
    value.update(changes)
    return c.CalendarDraft(**value)


def event(**changes):
    return c.prepare_calendar(policy(), calendar(**changes), intent_id=INTENT,
        idempotency_key='event-correlation-a', expires_at=EXPIRY, now=NOW)


class MailTests(unittest.TestCase):
    def test_policy_is_immutable_and_provider_unqualified(self):
        p = policy()
        with self.assertRaises(FrozenInstanceError):
            p.tenant_id = 'other'
        self.assertEqual(mail()['payload']['actual_provider'], 'unqualified')

    def test_exact_sender_and_each_recipient_class(self):
        self.assertEqual(mail()['state'], 'prepared')
        for field, value in [('sender', 'bad@example.invalid'),
            ('to', ('bad@example.invalid',)), ('cc', ('bad@example.invalid',)),
            ('bcc', ('bad@example.invalid',))]:
            with self.subTest(field=field), self.assertRaises(ContractError):
                mail(message=replace(message(), **{field: value}))

    def test_class_procedure_expiry_and_recipient_limits(self):
        self.assertEqual(mail()['procedure_version'], 'report/1')
        with self.assertRaises(ContractError):
            c.prepare_mail(policy(), message(), intent_id=INTENT, idempotency_key='k',
                procedure_class='arbitrary', expires_at=EXPIRY, now=NOW)
        with self.assertRaises(ContractError):
            c.prepare_mail(policy(), message(), intent_id=INTENT, idempotency_key='k',
                procedure_class='fixed_internal_report', expires_at='2026-10-30T00:00:00Z', now=NOW)
        for field in ('to', 'cc', 'bcc'):
            addresses = getattr(message(), field) + (field + '2@example.invalid',)
            eligible_policy = replace(policy(), **{'allowed_' + field: addresses, 'max_' + field: 2, 'max_total': 4})
            draft = replace(message(), **{field: addresses})
            args = dict(intent_id=INTENT, idempotency_key='k', procedure_class='fixed_internal_report',
                        expires_at=EXPIRY, now=NOW)
            self.assertEqual(c.prepare_mail(eligible_policy, draft, **args)['state'], 'prepared')
            with self.subTest(field=field), self.assertRaises(ContractError):
                c.prepare_mail(replace(eligible_policy, **{'max_' + field: 1}), draft, **args)
        with self.assertRaises(ContractError):
            c.prepare_mail(replace(policy(), max_total=2), message(), intent_id=INTENT,
                idempotency_key='k', procedure_class='fixed_internal_report', expires_at=EXPIRY, now=NOW)

    def test_policy_forbids_wildcards_and_mutable_configuration(self):
        for values in [('*@example.invalid',), ['to@example.invalid']]:
            with self.subTest(values=values), self.assertRaises(ContractError):
                replace(policy(), allowed_to=values)

    def test_cross_tenant_attachment_rejected(self):
        self.assertEqual(len(mail()['payload']['attachments']), 1)
        ref = replace(attachment().source, tenant_id='tenant-b')
        with self.assertRaises(ContractError):
            mail(message=replace(message(), attachments=(replace(attachment(), source=ref),)))

    def test_mail_binding_detects_every_approved_payload_change_even_rehashed(self):
        intent, binding = approved(mail())
        self.assertTrue(c.check_approved_payload(policy(), intent, binding, now=NOW))
        changes = [lambda p: p['recipients']['to'].append('other@example.invalid'),
            lambda p: p['recipients']['cc'].clear(), lambda p: p['recipients']['bcc'].clear(),
            lambda p: p.update(body='Changed'), lambda p: p.update(mime_sha256='0'*64),
            lambda p: p.update(sender='other@example.invalid'),
            lambda p: p['attachments'][0].update(bytes_sha256='0'*64),
            lambda p: p['attachments'][0]['source'].update(revision='rev-2'),
            lambda p: p.update(mailbox_id='other'), lambda p: p.update(procedure_class='other'),
            lambda p: p.update(destination='other'), lambda p: p.update(expires_at='2026-11-02T12:00:00Z')]
        for mutate in changes:
            mutated = copy.deepcopy(intent)
            mutate(mutated['payload'])
            mutated['payload_sha256'] = payload_hash(mutated['payload'])
            with self.subTest(payload=mutated['payload']):
                self.assertFalse(c.check_approved_payload(policy(), mutated, binding, now=NOW))

    def test_binding_is_not_native_authority_and_scope_is_exact(self):
        intent, binding = approved(mail())
        self.assertTrue(c.check_approved_payload(policy(), intent, binding, now=NOW))
        self.assertFalse(c.check_approved_payload(replace(policy(), tenant_id='tenant-b'), intent, binding, now=NOW))
        self.assertFalse(c.check_approved_payload(replace(policy(), mailbox_id='mailbox-b'), intent, binding, now=NOW))
        intent['authorization_ref'] = None
        self.assertFalse(c.check_approved_payload(policy(), intent, binding, now=NOW))

    def test_stable_payload_and_exact_attachment_hash(self):
        self.assertEqual(mail(), mail())
        self.assertEqual(mail()['payload']['attachments'][0]['bytes_sha256'],
            '1eba4dbd9cfcf594a9a99c3fa2da9b50f05899d721aa7e82795793d78c0e7904')
        self.assertNotEqual(mail()['payload_sha256'],
            mail(message=replace(message(), attachments=(replace(attachment(), content=b'original\n'),)))['payload_sha256'])


class InboundTests(unittest.TestCase):
    def source(self, **changes):
        values = dict(tenant_id='tenant-a', project_id='project-a', source_system='synthetic-mail',
            mailbox_id='mailbox-a', message_id='message-a', event_id='event-a',
            original_ref='immutable://message-a', original_bytes=b'From: untrusted\r\n',
            attachments=(attachment(),), claimed_sender='body-author@example.invalid')
        values.update(changes)
        return c.capture_inbound(policy(), **values)

    def test_identical_attachments_in_two_messages_keep_both_provenances(self):
        first = self.source()
        second = self.source(message_id='message-b', event_id='event-b', original_ref='immutable://message-b')
        records = c.dedupe_inbound((first, second, first))
        self.assertEqual(len(records), 2)
        self.assertEqual(records[0].attachments[0].content, records[1].attachments[0].content)
        self.assertNotEqual(records[0].message_id, records[1].message_id)
        self.assertFalse(first.sender_authenticated)
        self.assertEqual(first.original_bytes, b'From: untrusted\r\n')
        self.assertEqual(first.original_bytes_sha256, '57a53aaecc5928b962a9d92b2d36c7dd13ad55fd4c9f07a84617b1cca952375c')
        with self.assertRaises(FrozenInstanceError):
            first.original_ref = 'changed'

    def test_cross_tenant_mailbox_and_conflicting_event_rejected(self):
        first = self.source()
        self.assertEqual(len(c.dedupe_inbound((first, first))), 1)
        for field in ('tenant_id', 'mailbox_id', 'project_id'):
            with self.subTest(field=field), self.assertRaises(ContractError):
                self.source(**{field: 'other'})
        with self.assertRaises(ContractError):
            c.dedupe_inbound((first, self.source(original_bytes=b'changed')))


class EvidenceTests(unittest.TestCase):
    def query(self, state='dispatched'):
        intent, _ = approved(mail())
        intent['state'] = state
        return intent, c.ReconciliationQuery.from_intent(intent, external_id='external-a')

    def receipt(self, query, **changes):
        data = dict(tenant_id=query.tenant_id, mailbox_id=query.mailbox_id,
            intent_id=query.intent_id, payload_sha256=query.payload_sha256,
            correlation_id=query.correlation_id, external_id='external-a',
            provider='microsoft_graph_v1_conditional', outcome='delivered',
            evidence_ref='synthetic://receipt-a')
        data.update(changes)
        return c.ProviderEvidence(**data)

    def test_graph_202_only_accepted_pending(self):
        self.assertEqual(c.classify_graph_response(202), 'accepted_pending')
        self.assertNotEqual(c.classify_graph_response(202), 'delivered')
        with self.assertRaises(ContractError):
            c.classify_graph_response(200)

    def test_exact_receipt_identity_and_provider(self):
        intent, query = self.query()
        self.assertEqual(c.reconcile_evidence(intent, query, self.receipt(query)), 'confirmed')
        for field in ('tenant_id', 'mailbox_id', 'intent_id', 'payload_sha256',
                      'correlation_id', 'external_id', 'provider'):
            with self.subTest(field=field), self.assertRaises(ContractError):
                c.reconcile_evidence(intent, query, self.receipt(query, **{field: 'other'}))

    def test_unknown_does_not_retry_or_change_channel_and_query_retains_identity(self):
        intent, query = self.query('outcome_unknown')
        self.assertEqual(query.correlation_id, 'mail-correlation-a')
        self.assertFalse(c.submission_permitted(intent, destination='outlook'))
        self.assertFalse(c.submission_permitted(intent, destination='google'))
        self.assertEqual(c.reconcile_evidence(intent, query, self.receipt(query)), 'confirmed')
        intent['state'] = 'authorized'
        self.assertFalse(c.submission_permitted(intent, destination='outlook'))  # offline never dispatches
        with self.assertRaises(ContractError):
            c.reconcile_evidence(intent, query, self.receipt(query))

    def test_accepted_receipt_cannot_confirm_delivery(self):
        intent, query = self.query()
        self.assertEqual(c.reconcile_evidence(intent, query,
            self.receipt(query, outcome='accepted_pending')), 'dispatched')
        intent['state'] = 'outcome_unknown'
        self.assertEqual(c.reconcile_evidence(intent, query,
            self.receipt(query, outcome='accepted_pending')), 'outcome_unknown')
        self.assertEqual(c.reconcile_evidence(intent, query,
            self.receipt(query, outcome='failed_confirmed')), 'failed_confirmed')


class CalendarTests(unittest.TestCase):
    def test_timed_utc_day_crossing_and_leap_day(self):
        payload = event(local_start='2028-02-29T23:30:00', local_end='2028-03-01T00:30:00')['payload']
        self.assertEqual(payload['time']['start_utc'], '2028-03-01T02:30:00Z')
        self.assertEqual(payload['time']['end_utc'], '2028-03-01T03:30:00Z')
        self.assertEqual(payload['time']['local_start'], '2028-02-29T23:30:00')
        with self.assertRaises(ContractError):
            event(local_start='2027-02-29T09:00:00')

    def test_dst_ambiguity_requires_fold_and_nonexistent_time_rejected(self):
        for fold, expected in [(0, '2026-11-01T05:30:00Z'), (1, '2026-11-01T06:30:00Z')]:
            self.assertEqual(event(timezone='America/New_York', local_start='2026-11-01T01:30:00',
                local_end='2026-11-01T03:00:00', start_fold=fold)['payload']['time']['start_utc'], expected)
        with self.assertRaises(ContractError):
            event(timezone='America/New_York', local_start='2026-11-01T01:30:00', local_end='2026-11-01T03:00:00')
        self.assertEqual(event(timezone='America/New_York', local_start='2026-03-08T03:30:00',
            local_end='2026-03-08T04:30:00')['payload']['time']['start_utc'], '2026-03-08T07:30:00Z')
        for fold in (None, 0, 1):
            with self.subTest(fold=fold), self.assertRaises(ContractError):
                event(timezone='America/New_York', local_start='2026-03-08T02:30:00',
                    local_end='2026-03-08T04:00:00', start_fold=fold)

    def test_timezone_aware_wall_time_and_reversed_end_rejected(self):
        self.assertEqual(event()['payload']['time']['timezone'], 'America/Sao_Paulo')
        for changes in [dict(timezone=''), dict(local_start='2026-10-31T09:00:00+00:00'),
            dict(local_end='2026-10-31T08:00:00'), dict(local_start='2026-10-31')]:
            with self.subTest(changes=changes), self.assertRaises(ContractError):
                event(**changes)

    def test_all_day_exclusive_end_without_timed_coercion(self):
        payload = event(all_day=True, local_start='2028-02-29', local_end='2028-03-01')['payload']['time']
        self.assertEqual(payload['end_date_exclusive'], '2028-03-01')
        self.assertNotIn('start_utc', payload)
        for changes in [dict(local_end='2028-02-29'), dict(local_start='2028-02-29T00:00:00')]:
            with self.assertRaises(ContractError):
                event(**(dict(all_day=True, local_start='2028-02-29', local_end='2028-03-01') | changes))

    def test_occurrence_update_cancel_never_silently_targets_series(self):
        for operation in ('update', 'cancel'):
            payload = event(operation=operation, scope='occurrence', series_master_id='series-a',
                occurrence_original_start='2026-10-24T12:00:00Z')['payload']
            self.assertEqual(payload['meeting_id'], 'meeting-a')
            self.assertEqual(payload['series_master_id'], 'series-a')
            for changes in [dict(series_master_id=None), dict(meeting_id='series-a'),
                dict(occurrence_original_start=None), dict(event_version='')]:
                with self.subTest(operation=operation, changes=changes), self.assertRaises(ContractError):
                    event(**(dict(operation=operation, scope='occurrence', series_master_id='series-a',
                        occurrence_original_start='2026-10-24T12:00:00Z') | changes))
        self.assertEqual(event(scope='series_master', meeting_id='series-a',
            series_master_id='series-a')['payload']['scope'], 'series_master')

    def test_recurrence_explicit_no_unqualified_rrule(self):
        self.assertIsNone(event()['payload']['recurrence'])
        recurrence = c.Recurrence('daily', 2, '2026-11-20')
        self.assertEqual(event(scope='series_master', meeting_id='series-a', series_master_id='series-a',
            recurrence=recurrence)['payload']['recurrence']['interval'], 2)
        with self.assertRaises(ContractError):
            event(recurrence='RRULE:FREQ=DAILY')
        with self.assertRaises(ContractError):
            event(recurrence=recurrence)

    def test_attendees_require_exact_notification_policy(self):
        good = (c.Attendee('to@example.invalid', 'required'), c.Attendee('cc@example.invalid', 'optional'))
        self.assertTrue(event(attendees=good)['payload']['notification_effect'])
        for attendees in [(c.Attendee('bad@example.invalid', 'required'),),
            (c.Attendee('to@example.invalid', 'optional'),),
            (c.Attendee('bcc@example.invalid', 'resource'),)]:
            with self.subTest(attendees=attendees), self.assertRaises(ContractError):
                event(attendees=attendees)
        with self.assertRaises(ContractError):
            event(attendees=good, organizer='bad@example.invalid')

    def test_google_projection_no_attendees_and_linear_remains_canonical(self):
        deadline = c.LinearDeadline('tenant-a', 'project-a', 'issue-a', 'version-1', '2026-11-03')
        payload = event(destination='google_projection', linear_deadline=deadline, all_day=True,
            local_start='2026-11-03', local_end='2026-11-04')['payload']
        self.assertEqual(payload['deadline_authority'], 'linear')
        self.assertEqual(payload['projection_direction'], 'linear_to_calendar')
        with self.assertRaises(ContractError):
            event(destination='google_projection', linear_deadline=deadline, all_day=True,
                local_start='2026-11-03', local_end='2026-11-04', attendees=(c.Attendee('to@example.invalid', 'required'),))
        self.assertFalse(c.calendar_may_rewrite_linear(payload))
        with self.assertRaises(ContractError):
            event(destination='google_projection')
        with self.assertRaises(ContractError):
            event(destination='google_projection', linear_deadline=replace(deadline, tenant_id='other'),
                all_day=True, local_start='2026-11-03', local_end='2026-11-04')

    def test_calendar_binding_covers_target_version_time_and_transaction(self):
        intent, binding = approved(event())
        self.assertTrue(c.check_approved_payload(policy(), intent, binding, now=NOW))
        for field, value in [('meeting_id','other'), ('calendar_id','other'), ('event_version','other'),
            ('transaction_id','other'), ('operation','cancel'), ('destination','google_projection')]:
            mutated = copy.deepcopy(intent)
            mutated['payload'][field] = value
            mutated['payload_sha256'] = payload_hash(mutated['payload'])
            with self.subTest(field=field):
                self.assertFalse(c.check_approved_payload(policy(), mutated, binding, now=NOW))

    def test_unknown_creation_preserves_transaction_without_invitation_resend(self):
        intent, _ = approved(event(operation='create', meeting_id=None, event_version=None,
            attendees=(c.Attendee('to@example.invalid', 'required'),)))
        intent['state'] = 'outcome_unknown'
        query = c.ReconciliationQuery.from_intent(intent, external_id=None)
        self.assertEqual(query.transaction_id, 'transaction-a')
        self.assertEqual(query.correlation_id, 'event-correlation-a')
        self.assertFalse(c.submission_permitted(intent, destination='outlook'))

class HardeningTests(unittest.TestCase):
    def test_unknown_recovery_proposal_requires_reconciliation_not_resubmission(self):
        intent, _ = approved(mail())
        self.assertEqual(c.recovery_action(intent, destination='outlook'), 'native_dispatch_gate')
        intent['state'] = 'outcome_unknown'
        self.assertEqual(c.recovery_action(intent, destination='outlook'), 'reconcile_existing_submission')
        with self.assertRaises(ContractError):
            c.recovery_action(intent, destination='google_projection')
        intent['state'] = 'dispatched'
        self.assertEqual(c.recovery_action(intent, destination='outlook'), 'reconcile_existing_submission')

    def test_caller_cannot_override_tenant_or_supply_token_to_builders(self):
        self.assertEqual(mail()['tenant_id'], 'tenant-a')
        for field, value in [('tenant_id', 'tenant-b'), ('token', 'synthetic-not-a-secret'),
                             ('authorization_ref', 'self-approved')]:
            with self.subTest(field=field), self.assertRaises(TypeError):
                mail(**{field: value})

    def test_attachment_and_metadata_must_be_in_the_bound_envelope(self):
        first = mail()
        for changed in [replace(attachment(), name='renamed.txt'),
                        replace(attachment(), content_type='application/octet-stream'),
                        replace(attachment(), source=replace(attachment().source, revision='rev-2'))]:
            self.assertNotEqual(first['payload_sha256'],
                mail(message=replace(message(), attachments=(changed,)))['payload_sha256'])

    def test_tampered_event_notification_bound_to_approval(self):
        draft = event(attendees=(c.Attendee('to@example.invalid', 'required'),))
        intent, binding = approved(draft)
        self.assertTrue(c.check_approved_payload(policy(), intent, binding, now=NOW))
        for changes in [dict(attendees=[]), dict(scope='series_master'), dict(subject='Changed'),
                        dict(organizer='bad@example.invalid')]:
            mutated = copy.deepcopy(intent)
            mutated['payload'].update(changes)
            mutated['payload_sha256'] = payload_hash(mutated['payload'])
            self.assertFalse(c.check_approved_payload(policy(), mutated, binding, now=NOW))

    def test_calendar_projection_must_preserve_linear_deadline_date(self):
        deadline = c.LinearDeadline('tenant-a', 'project-a', 'issue-a', 'rev-1', '2028-02-29')
        good = event(destination='google_projection', linear_deadline=deadline,
            all_day=True, local_start='2028-02-29', local_end='2028-03-01')
        self.assertEqual(good['payload']['time']['start_date'], '2028-02-29')
        with self.assertRaises(ContractError):
            event(destination='google_projection', linear_deadline=deadline,
                all_day=True, local_start='2028-03-01', local_end='2028-03-02')
        with self.assertRaises(ContractError):
            event(destination='google_projection', linear_deadline=deadline)

    def test_receipt_requires_operation_specific_calendar_completion(self):
        intent, _ = approved(event())
        intent['state'] = 'outcome_unknown'
        query = c.ReconciliationQuery.from_intent(intent, external_id='calendar-external-a')
        values = dict(tenant_id=query.tenant_id, mailbox_id=query.mailbox_id,
            intent_id=query.intent_id, payload_sha256=query.payload_sha256,
            correlation_id=query.correlation_id, external_id=query.external_id,
            provider=query.provider, evidence_ref='synthetic://event-receipt', outcome='event_updated')
        self.assertEqual(c.reconcile_evidence(intent, query, c.ProviderEvidence(**values)), 'confirmed')
        for wrong in ('delivered', 'event_created', 'event_cancelled'):
            with self.subTest(outcome=wrong), self.assertRaises(ContractError):
                c.reconcile_evidence(intent, query, c.ProviderEvidence(**(values | {'outcome': wrong})))

    def test_receipt_cannot_reconcile_modified_query(self):
        intent, _ = approved(mail())
        intent['state'] = 'outcome_unknown'
        query = c.ReconciliationQuery.from_intent(intent, external_id='external-a')
        evidence = c.ProviderEvidence(query.tenant_id, query.mailbox_id, query.intent_id,
            query.payload_sha256, query.correlation_id, query.external_id,
            query.provider, 'delivered', 'synthetic://receipt')
        self.assertEqual(c.reconcile_evidence(intent, query, evidence), 'confirmed')
        for field in ('mailbox_id', 'transaction_id', 'correlation_id', 'payload_sha256'):
            with self.subTest(field=field), self.assertRaises(ContractError):
                c.reconcile_evidence(intent, replace(query, **{field: 'other'}), evidence)


class NotificationSnapshotTests(unittest.TestCase):
    def test_removed_attendees_still_have_update_and_cancel_notification_effects(self):
        for operation in ('update', 'cancel'):
            payload = event(operation=operation,
                previous_attendees=(c.Attendee('to@example.invalid', 'required'),))['payload']
            self.assertTrue(payload['notification_effect'])
            self.assertEqual(payload['notification_recipients']['to'], ['to@example.invalid'])
            with self.assertRaises(ContractError):
                event(operation=operation, previous_attendees=(c.Attendee('bad@example.invalid', 'required'),))

    def test_existing_event_requires_explicit_previous_attendee_snapshot(self):
        self.assertEqual(event(previous_attendees=())['payload']['previous_attendees'], [])
        with self.assertRaises(ContractError):
            event(previous_attendees=None)
        self.assertEqual(event(operation='create', meeting_id=None, event_version=None,
            previous_attendees=())['payload']['previous_attendees'], [])
        with self.assertRaises(ContractError):
            event(operation='create', meeting_id=None, event_version=None,
                previous_attendees=(c.Attendee('to@example.invalid', 'required'),))

    def test_google_projection_cannot_clear_attendees_to_hide_notification_effects(self):
        deadline = c.LinearDeadline('tenant-a', 'project-a', 'issue-a', 'rev-1', '2028-02-29')
        kwargs = dict(destination='google_projection', linear_deadline=deadline, all_day=True,
            local_start='2028-02-29', local_end='2028-03-01')
        self.assertFalse(event(**kwargs)['payload']['notification_effect'])
        with self.assertRaises(ContractError):
            event(**kwargs, previous_attendees=(c.Attendee('to@example.invalid', 'required'),))


class ProviderDestinationTests(unittest.TestCase):
    def intent(self, destination):
        deadline = c.LinearDeadline('tenant-a', 'project-a', 'issue-a', 'rev-1', '2026-11-03')
        intent, _ = approved(event(destination=destination, linear_deadline=deadline,
            all_day=True, local_start='2026-11-03', local_end='2026-11-04'))
        intent['state'] = 'outcome_unknown'
        return intent

    def evidence(self, query):
        return c.ProviderEvidence(query.tenant_id, query.mailbox_id, query.intent_id,
            query.payload_sha256, query.correlation_id, query.external_id,
            query.provider, 'event_updated', 'synthetic://destination-receipt')

    def test_conditional_graph_query_supports_outlook_and_rejects_google_projection(self):
        outlook = self.intent('outlook')
        query = c.ReconciliationQuery.from_intent(outlook, external_id='event-external-a')
        self.assertEqual(c.reconcile_evidence(outlook, query, self.evidence(query)), 'confirmed')
        google = self.intent('google_projection')
        with self.assertRaises(ContractError):
            c.ReconciliationQuery.from_intent(google, external_id='event-external-a')
        self.assertEqual(google['state'], 'outcome_unknown')
        self.assertEqual(c.recovery_action(google, destination='google_projection'), 'reconcile_existing_submission')
        self.assertFalse(c.submission_permitted(google, destination='google_projection'))

    def test_manually_built_graph_query_cannot_confirm_google_projection(self):
        outlook = self.intent('outlook')
        query = c.ReconciliationQuery.from_intent(outlook, external_id='event-external-a')
        self.assertEqual(c.reconcile_evidence(outlook, query, self.evidence(query)), 'confirmed')
        google = self.intent('google_projection')
        # Exact valid Google effect identity: deny destination/provider incompatibility,
        # not a bad digest, external ID, tenant, receipt operation or effect state.
        forged_query = c.ReconciliationQuery(google['tenant_id'], google['payload']['mailbox_id'],
            google['intent_id'], google['payload_sha256'], google['idempotency_key'],
            'event-external-a', google['payload']['transaction_id'])
        with self.assertRaises(ContractError):
            c.reconcile_evidence(google, forged_query, self.evidence(forged_query))
        self.assertEqual(google['state'], 'outcome_unknown')
        self.assertFalse(c.submission_permitted(google, destination='google_projection'))
        with self.assertRaises(ContractError):
            c.recovery_action(google, destination='outlook')


if __name__ == '__main__':
    unittest.main()
