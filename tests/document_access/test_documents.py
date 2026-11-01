"""Discriminants: scope escape, stale evidence, changed payload and HTTP leakage.

The fake models only the Google Drive HTTP boundary; policy, traversal,
revalidation, records and effects execute production code. No live provider I/O.
"""
import copy
from dataclasses import FrozenInstanceError, replace
from datetime import UTC, datetime
import hashlib
import importlib
import io
import json
import unittest
from urllib.error import HTTPError
from urllib.parse import urlsplit

NOW = datetime(2026, 10, 31, 12, tzinfo=UTC)
DOC = 'application/vnd.google-apps.document'
FOLDER = 'application/vnd.google-apps.folder'
SHORTCUT = 'application/vnd.google-apps.shortcut'


def metadata(identity, parents=(), mime='application/pdf', **extra):
    result = {'id': identity, 'name': 'synthetic ' + identity, 'version': '1',
              'mimeType': mime, 'parents': list(parents), 'trashed': False,
              'capabilities': {'canDownload': True},
              'permissions': [{'id': 'synthetic-reader', 'type': 'user', 'role': 'reader'}]}
    result.update(extra)
    return result


class FakeDrive:
    def __init__(self):
        self.files = {'root': metadata('root', mime=FOLDER),
                      'folder': metadata('folder', ['root'], FOLDER),
                      'doc': metadata('doc', ['folder']),
                      'outside': metadata('outside', mime=FOLDER)}
        self.body = b'synthetic content'
        self.after_read = None
        self.on_metadata = None
        self.requests = []
        self.pages = {'': {'files': [{'id': 'doc'}]}}
        self.acl_pages = {'': {'permissions': [{'id': 'shared-reader', 'type': 'user', 'role': 'reader'}]}}

    def get(self, path, *, params, max_bytes):
        self.requests.append((path, dict(params), max_bytes))
        if path == 'files':
            self._assert_list_contract(params)
            return json.dumps(self.pages[params.get('pageToken', '')]).encode()
        if not path.startswith('files/'):
            raise AssertionError('unexpected endpoint')
        identity = path.split('/')[1]
        if path.endswith('/permissions'):
            if params['supportsAllDrives'] != 'true' or params['pageSize'] != '100' or 'permissions(' not in params['fields']:
                raise AssertionError('ACL pagination/projection missing')
            return json.dumps(self.acl_pages[params.get('pageToken', '')]).encode()
        if params.get('alt') == 'media' or path.endswith('/export'):
            if path.endswith('/export'):
                if params.keys() != {'mimeType'}:
                    raise AssertionError('export parameters violate Drive contract')
            elif params != {'alt': 'media', 'supportsAllDrives': 'true'}:
                raise AssertionError('media parameters violate Drive contract')
            if self.after_read:
                self.after_read(self)
            if len(self.body) > max_bytes:
                raise self.error('response exceeds byte limit')
            return self.body
        if params.keys() != {'fields', 'supportsAllDrives'} or params['supportsAllDrives'] != 'true':
            raise AssertionError('metadata contract is not explicit')
        for field in ('id', 'mimeType', 'parents', 'version', 'trashed', 'driveId', 'capabilities', 'shortcutDetails'):
            if field not in params['fields']:
                raise AssertionError('metadata projection incomplete')
        if self.on_metadata:
            self.on_metadata(self, identity)
        if identity not in self.files:
            raise self.error('metadata unavailable')
        return json.dumps(self.files[identity]).encode()

    @staticmethod
    def _assert_list_contract(params):
        if params['q'] != 'trashed = false' or params['fields'] != 'nextPageToken,files(id)':
            raise AssertionError('search must fetch only bounded identifiers')
        if params['includeItemsFromAllDrives'] != 'true' or params['supportsAllDrives'] != 'true':
            raise AssertionError('shared-drive list contract incomplete')
        if not 1 <= int(params['pageSize']) <= 100:
            raise AssertionError('unbounded page')


class DocumentTests(unittest.TestCase):
    def setUp(self):
        try:
            self.api = importlib.import_module('integrations.drive')
        except ImportError as exc:
            self.fail('M06 document API is absent: ' + str(exc))
        self.fake = FakeDrive()
        self.fake.error = self.api.DocumentAccessError
        self.policy = self.api.DocumentPolicy(tenant_id='tenant-a', company_id='company-a',
            project_id='project-a', access_policy_id='policy-a', root_ids=frozenset({'root'}),
            shared_drive_ids=frozenset({'shared-a'}),
            output_policy=self.api.OutputPolicy(frozenset({'outputs'})))
        self.client = self.api.DriveDocuments(self.policy, self.fake, clock=lambda: NOW)

    def read(self):
        return self.client.get_document('doc')

    def span(self, ref, **overrides):
        values = dict(document=ref, method='text', extractor_version='synthetic-1',
                      page=1, excerpt='synthetic', coordinates=None, time_start=None, time_end=None)
        values.update(overrides)
        return self.api.EvidenceSpan(**values)

    def proposal(self, ref, **overrides):
        values = dict(destination_id='outputs', content=b'proposed result', content_mime='text/plain',
                      intent_id='00000000-0000-4000-8000-000000000001',
                      idempotency_key='synthetic-output-1', procedure_version='m06-test', now=NOW)
        values.update(overrides)
        return self.client.submit_output(ref, **values)

    def test_read_binds_exact_bytes_version_policy_and_export_mime(self):
        read = self.read()
        self.assertEqual(read.content, b'synthetic content')
        self.assertEqual(read.reference.sha256, hashlib.sha256(b'synthetic content').hexdigest())
        self.assertEqual((read.reference.source_id, read.reference.revision, read.reference.mime),
                         ('doc', '1', 'application/pdf'))
        self.assertEqual((read.reference.company_id, read.reference.project_id,
                          read.reference.access_policy_id), ('company-a', 'project-a', 'policy-a'))
        self.assertEqual({d.source_id for d in read.dependencies}, {'doc', 'folder', 'root'})

    def test_immutable_policy_defensively_freezes_input_sets(self):
        roots = {'root'}
        policy = replace(self.policy, root_ids=roots)
        roots.add('outside')
        with self.assertRaises(self.api.DocumentAccessError):
            self.api.DriveDocuments(policy, self.fake).get_document('outside')
        with self.assertRaises(FrozenInstanceError):
            policy.project_id = 'other'

    def test_cross_tenant_policy_reference_is_rejected(self):
        ref = replace(self.read().reference, access_policy_id='tenant-b-policy')
        with self.assertRaises(self.api.DocumentAccessError):
            self.client.get_evidence(ref)

    def test_cross_company_and_project_references_are_rejected(self):
        for field in ('company_id', 'project_id'):
            with self.subTest(field=field):
                ref = replace(self.read().reference, **{field: 'other'})
                with self.assertRaises(self.api.DocumentAccessError):
                    self.proposal(ref)

    def test_outside_root_never_downloads(self):
        self.fake.files['doc']['parents'] = ['outside']
        with self.assertRaises(self.api.DocumentAccessError):
            self.read()
        self.assertFalse(any(p.get('alt') == 'media' for _, p, _ in self.fake.requests))

    def test_shortcut_cannot_grant_target_outside_scope(self):
        self.fake.files['link'] = metadata('link', ['root'], SHORTCUT,
             shortcutDetails={'targetId': 'doc', 'targetMimeType': 'application/pdf'})
        self.fake.files['doc']['parents'] = ['outside']
        with self.assertRaises(self.api.DocumentAccessError):
            self.client.get_document('link')

    def test_target_inside_does_not_grant_shortcut_outside(self):
        self.fake.files['link'] = metadata('link', ['outside'], SHORTCUT,
             shortcutDetails={'targetId': 'doc', 'targetMimeType': 'application/pdf'})
        with self.assertRaises(self.api.DocumentAccessError):
            self.client.get_document('link')

    def test_shortcut_preserves_target_and_provenance_and_ignores_stale_mime(self):
        self.fake.files['link'] = metadata('link', ['root'], SHORTCUT,
             shortcutDetails={'targetId': 'doc', 'targetMimeType': 'application/pdf'})
        self.fake.files['doc']['mimeType'] = DOC
        read = self.client.get_document('link')
        self.assertEqual((read.reference.source_id, read.reference.mime), ('doc', 'text/plain'))
        self.assertEqual(read.requested_source_id, 'link')
        self.assertEqual({d.source_id for d in read.dependencies}, {'link', 'doc', 'folder', 'root'})
        self.assertIn(('files/doc/export', {'mimeType': 'text/plain'}, 10 * 1024 * 1024), self.fake.requests)

    def test_cycle_and_excess_depth_are_denied(self):
        self.fake.files['folder']['parents'] = ['doc']
        with self.assertRaises(self.api.DocumentAccessError):
            self.read()
        self.fake.files['folder']['parents'] = ['root']
        shallow = self.api.DriveDocuments(replace(self.policy, max_ancestry_depth=1), self.fake)
        with self.assertRaises(self.api.DocumentAccessError):
            shallow.get_document('doc')

    def test_unapproved_shared_drive_in_file_or_ancestor_is_denied(self):
        for identity in ('doc', 'folder', 'root'):
            with self.subTest(identity=identity):
                self.fake.files[identity]['driveId'] = 'other-shared-drive'
                with self.assertRaises(self.api.DocumentAccessError):
                    self.read()
                del self.fake.files[identity]['driveId']

    def test_approved_shared_drive_can_read(self):
        for value in self.fake.files.values():
            value['driveId'] = 'shared-a'
        self.assertEqual(self.read().content, b'synthetic content')

    def test_trashed_source_or_ancestor_denied_before_download(self):
        for identity in ('doc', 'folder', 'root'):
            with self.subTest(identity=identity):
                self.fake.files[identity]['trashed'] = True
                with self.assertRaises(self.api.DocumentAccessError):
                    self.read()
                self.fake.files[identity]['trashed'] = False
        self.assertFalse(any(p.get('alt') == 'media' for _, p, _ in self.fake.requests))

    def test_explicit_download_capability_is_required(self):
        for capability in ({}, {'canDownload': False}, {'canDownload': 1}):
            with self.subTest(capability=capability):
                self.fake.files['doc']['capabilities'] = capability
                with self.assertRaises(self.api.DocumentAccessError):
                    self.read()

    def test_revocation_during_download_returns_no_content(self):
        self.fake.after_read = lambda drive: drive.files.pop('doc')
        with self.assertRaises(self.api.DocumentAccessError):
            self.read()

    def test_capability_and_trash_changes_during_download_are_denied(self):
        for mutation in (lambda d: d.files['doc']['capabilities'].update(canDownload=False),
                         lambda d: d.files['folder'].update(trashed=True)):
            with self.subTest(mutation=mutation):
                self.fake.after_read = mutation
                with self.assertRaises(self.api.DocumentAccessError):
                    self.read()
                self.fake.files['doc']['capabilities']['canDownload'] = True
                self.fake.files['folder']['trashed'] = False

    def test_version_parent_and_acl_changes_during_download_are_denied(self):
        for mutation in (lambda d: d.files['doc'].update(version='2'),
                         lambda d: d.files['doc'].update(parents=['root']),
                         lambda d: d.files['doc']['permissions'][0].update(role='writer')):
            with self.subTest(mutation=mutation):
                original = copy.deepcopy(self.fake.files)
                self.fake.after_read = mutation
                with self.assertRaises(self.api.DocumentAccessError):
                    self.read()
                self.fake.files = original

    def test_workspace_export_preserves_sheet_tabs_and_slide_pages(self):
        for source, expected in (
            (DOC, 'text/plain'),
            ('application/vnd.google-apps.spreadsheet', 'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet'),
            ('application/vnd.google-apps.presentation', 'application/pdf')):
            with self.subTest(source=source):
                self.fake.files['doc']['mimeType'] = source
                read = self.read()
                self.assertEqual(read.reference.mime, expected)
                self.assertIn(('files/doc/export', {'mimeType': expected}, 10 * 1024 * 1024), self.fake.requests)

    def test_vids_and_unknown_workspace_types_never_fall_back_to_blob(self):
        for mime in ('application/vnd.google-apps.vid', 'application/vnd.google-apps.form'):
            self.fake.files['doc']['mimeType'] = mime
            with self.assertRaises(self.api.DocumentAccessError):
                self.read()
        self.assertFalse(any(p.get('alt') == 'media' for _, p, _ in self.fake.requests))

    def test_blob_and_export_limits_fail_closed(self):
        tiny = self.api.DriveDocuments(replace(self.policy, blob_limit=3, export_limit=2), self.fake)
        with self.assertRaises(self.api.DocumentAccessError):
            tiny.get_document('doc')
        self.fake.files['doc']['mimeType'] = DOC
        with self.assertRaises(self.api.DocumentAccessError):
            tiny.get_document('doc')

    def test_search_filters_unscoped_shortcut_and_paginates(self):
        self.fake.files['foreign'] = metadata('foreign', ['outside'])
        self.fake.files['link'] = metadata('link', ['outside'], SHORTCUT, shortcutDetails={'targetId': 'doc'})
        self.fake.pages[''] = {'files': [{'id': 'foreign'}, {'id': 'doc'}, {'id': 'link'}], 'nextPageToken': 'second'}
        self.fake.pages['second'] = {'files': [{'id': 'doc'}]}
        page = self.client.search_documents(page_size=3)
        self.assertEqual([hit.source_id for hit in page.documents], ['doc'])
        self.assertEqual(page.next_page_token, 'second')
        self.assertEqual(len(self.client.search_documents(page_token='second').documents), 1)
        self.assertFalse(any(p.get('alt') == 'media' for _, p, _ in self.fake.requests))

    def test_search_has_explicit_page_bounds(self):
        for size in (0, 101, True):
            with self.assertRaises(self.api.DocumentAccessError):
                self.client.search_documents(page_size=size)

    def test_extractor_is_required(self):
        ref = self.read().reference
        with self.assertRaises(self.api.DocumentAccessError):
            self.client.get_evidence(ref)

    def test_extractor_cannot_supply_wrong_revision(self):
        invoked = []

        def extract(read):
            invoked.append(read.reference)
            return (self.span(replace(read.reference, revision='2')),)

        client = self.api.DriveDocuments(self.policy, self.fake, clock=lambda: NOW,
            extractor=extract)
        ref = client.get_document('doc').reference
        with self.assertRaises(self.api.DocumentAccessError):
            client.get_evidence(ref)
        self.assertEqual([reference.revision for reference in invoked], ['1'])

    def test_evidence_uses_revalidated_bytes_and_registers_derivative(self):
        client = self.api.DriveDocuments(self.policy, self.fake, clock=lambda: NOW,
            extractor=lambda read: (self.span(read.reference),))
        result = client.get_evidence(client.get_document('doc').reference)
        self.assertEqual(result.spans[0].excerpt, 'synthetic')
        self.assertTrue(client.is_derivative_current(result.derivative_id))
        self.fake.files.pop('doc')
        self.assertFalse(client.is_derivative_current(result.derivative_id))

    def test_evidence_cannot_return_after_extractor_revokes_access(self):
        def extract(read):
            self.fake.files.pop('doc')
            return (self.span(read.reference),)
        client = self.api.DriveDocuments(self.policy, self.fake, clock=lambda: NOW, extractor=extract)
        ref = client.get_document('doc').reference
        with self.assertRaises(self.api.DocumentAccessError):
            client.get_evidence(ref)

    def test_old_reference_is_denied_after_revocation_or_revision(self):
        ref = self.read().reference
        self.fake.files['doc']['version'] = '2'
        with self.assertRaises(self.api.DocumentAccessError):
            self.proposal(ref)
        self.fake.files.pop('doc')
        with self.assertRaises(self.api.DocumentAccessError):
            self.proposal(ref)

    def test_dependency_revocation_invalidates_every_registered_derivative(self):
        ref = self.read().reference
        one = self.proposal(ref)
        two = self.proposal(ref, intent_id='00000000-0000-4000-8000-000000000002', idempotency_key='second')
        self.fake.files['folder']['parents'] = ['outside']
        with self.assertRaises(self.api.DocumentAccessError):
            self.read()
        self.assertFalse(self.client.is_derivative_current(one['intent_id']))
        self.assertFalse(self.client.is_derivative_current(two['intent_id']))
        self.fake.files['folder']['parents'] = ['root']
        self.assertFalse(self.client.is_derivative_current(one['intent_id']))

    def test_changed_bytes_with_same_revision_rejects_old_hash(self):
        ref = self.read().reference
        self.fake.body = b'different'
        with self.assertRaises(self.api.DocumentAccessError):
            self.proposal(ref)

    def test_span_validation_rejects_ambiguous_or_invalid_locators(self):
        ref = self.read().reference
        invalid = [dict(page=0), dict(page=True), dict(page=None), dict(excerpt=''),
                   dict(coordinates=('0', '0', 'NaN', '1'), excerpt=None, method='coordinates'),
                   dict(time_start='0', time_end='1'),
                   dict(method='transcript', page=None, time_start='2', time_end='1'),
                   dict(method='transcript', page=None, time_start=0.1, time_end='1')]
        for values in invalid:
            with self.subTest(values=values):
                with self.assertRaises(self.api.ContractError):
                    self.span(ref, **values)
        good = self.span(ref, method='transcript', page=None, time_start='0.125', time_end='1.5')
        self.assertEqual(good.time_start, '0.125')

    def test_reference_rejects_invalid_hash_timestamp_and_unknown_source(self):
        ref = self.read().reference
        for values in (dict(sha256='abc'), dict(captured_at='2026-02-30T12:00:00Z'),
                       dict(source_system='arbitrary'), dict(revision=''), dict(mime='')):
            with self.subTest(values=values):
                with self.assertRaises(self.api.ContractError):
                    replace(ref, **values)

    def test_submit_output_prepares_bound_effect_without_writing(self):
        effect = self.proposal(self.read().reference)
        self.assertEqual((effect['state'], effect['authorization_ref'], effect['tenant_id']),
                         ('prepared', None, 'tenant-a'))
        self.assertEqual(effect['payload']['output']['sha256'], hashlib.sha256(b'proposed result').hexdigest())
        self.assertEqual(effect['payload']['destination_id'], 'outputs')
        self.assertEqual(effect['payload']['source']['revision'], '1')
        from integrations.common import validate_effect_intent
        validate_effect_intent(effect)
        effect['payload']['destination_id'] = 'outside'
        with self.assertRaises(self.api.ContractError):
            validate_effect_intent(effect)
        self.assertFalse(any(path.startswith('upload') for path, _, _ in self.fake.requests))

    def test_output_policy_denies_original_or_unknown_destination(self):
        ref = self.read().reference
        for destination in ('doc', 'root', 'foreign-output'):
            with self.assertRaises(self.api.DocumentAccessError):
                self.proposal(ref, destination_id=destination)

    def test_shortcut_provenance_survives_reference_based_evidence_and_output(self):
        self.fake.files['link'] = metadata('link', ['root'], SHORTCUT, shortcutDetails={'targetId': 'doc'})
        read = self.client.get_document('link')
        effect = self.proposal(read.reference)
        self.assertIn('link', {item['source_id'] for item in effect['payload']['source_dependencies']})
        self.fake.files.pop('link')
        self.assertFalse(self.client.is_derivative_current(effect['intent_id']))
        with self.assertRaises(self.api.DocumentAccessError):
            self.proposal(read.reference, intent_id='00000000-0000-4000-8000-000000000002')

    def test_shared_drive_acl_pagination_is_revalidated_without_inline_permissions(self):
        for value in self.fake.files.values():
            value['driveId'] = 'shared-a'
            value.pop('permissions')
        self.fake.acl_pages[''] = {'permissions': [{'id': 'one', 'type': 'user', 'role': 'reader'}], 'nextPageToken': 'next'}
        self.fake.acl_pages['next'] = {'permissions': [{'id': 'two', 'type': 'group', 'role': 'reader'}]}
        self.fake.after_read = lambda d: d.acl_pages['next']['permissions'][0].update(role='writer')
        with self.assertRaises(self.api.DocumentAccessError):
            self.read()

    def test_shared_drive_ancestry_cannot_cross_even_two_allowed_drives(self):
        policy = replace(self.policy, shared_drive_ids={'shared-a', 'shared-b'})
        self.fake.files['doc']['driveId'] = 'shared-a'
        self.fake.files['folder']['driveId'] = 'shared-b'
        self.fake.files['root']['driveId'] = 'shared-b'
        with self.assertRaises(self.api.DocumentAccessError):
            self.api.DriveDocuments(policy, self.fake).get_document('doc')

    def test_duplicate_intent_id_cannot_bind_altered_output(self):
        ref = self.read().reference
        self.proposal(ref)
        with self.assertRaises(self.api.DocumentAccessError):
            self.proposal(ref, content=b'altered output')

    def test_unknown_capture_is_rejected_until_fresh_local_read(self):
        reference = self.read().reference
        other = self.api.DriveDocuments(self.policy, self.fake, clock=lambda: NOW)
        with self.assertRaises(self.api.DocumentAccessError):
            other.submit_output(reference, destination_id='outputs', content=b'x', content_mime='text/plain',
                intent_id='00000000-0000-4000-8000-000000000099', idempotency_key='unknown-capture',
                procedure_version='m06-test', now=NOW)

    def test_unknown_blob_mime_is_explicitly_unsupported(self):
        self.fake.files['doc']['mimeType'] = 'application/x-synthetic-unsupported'
        with self.assertRaises(self.api.DocumentAccessError):
            self.read()
        self.assertFalse(any(p.get('alt') == 'media' for _, p, _ in self.fake.requests))

    def test_invalid_ids_and_malformed_metadata_fail_sanitized(self):
        for identity in ('https://secret.example/token', '../doc', 'doc?key=secret'):
            with self.assertRaises(self.api.DocumentAccessError) as caught:
                self.client.get_document(identity)
            self.assertNotIn(identity, str(caught.exception))
        self.fake.files['doc']['id'] = 'different'
        with self.assertRaises(self.api.DocumentAccessError):
            self.read()


class Response(io.BytesIO):
    status = 200
    def getcode(self):
        return self.status
    def geturl(self):
        return self.url


class HTTPTests(unittest.TestCase):
    def setUp(self):
        try:
            self.api = importlib.import_module('integrations.drive')
        except ImportError as exc:
            self.fail('M06 HTTP transport is absent: ' + str(exc))

    def test_get_uses_fixed_origin_private_token_and_timeout(self):
        seen = []
        class Opener:
            def open(self, request, timeout):
                seen.append((request, timeout))
                response = Response(b'abc')
                response.url = request.full_url
                return response
        client = self.api.DriveHTTPTransport(lambda: 'synthetic-secret', opener=Opener(), timeout=7)
        self.assertEqual(client.get('files/doc', params={'alt': 'media'}, max_bytes=3), b'abc')
        request, timeout = seen[0]
        self.assertEqual((urlsplit(request.full_url).scheme, urlsplit(request.full_url).netloc), ('https', 'www.googleapis.com'))
        self.assertEqual(request.get_method(), 'GET')
        self.assertEqual(request.get_header('Authorization'), 'Bearer synthetic-secret')
        self.assertEqual(timeout, 7)
        self.assertNotIn('synthetic-secret', repr(client))

    def test_missing_credential_never_opens_network(self):
        class Opener:
            def open(self, *args, **kwargs):
                raise AssertionError('network accessed without credential')
        for secret in (None, '', 'value\nheader'):
            client = self.api.DriveHTTPTransport(lambda: secret, opener=Opener())
            with self.assertRaises(self.api.DocumentAccessError):
                client.get('files/doc', params={}, max_bytes=3)

    def test_redirect_is_rejected_without_following_and_without_leak(self):
        class Opener:
            def open(self, request, timeout):
                raise HTTPError('https://secret.example/?key=synthetic-secret', 302,
                                'synthetic-secret content', {'Location': 'https://other'}, None)
        client = self.api.DriveHTTPTransport(lambda: 'synthetic-secret', opener=Opener())
        with self.assertRaises(self.api.DocumentAccessError) as caught:
            client.get('files/doc', params={}, max_bytes=3)
        self.assertNotIn('synthetic-secret', str(caught.exception))
        self.assertNotIn('secret.example', str(caught.exception))
        self.assertIsNone(caught.exception.__cause__)
        handler = self.api.NoRedirect()
        self.assertIsNone(handler.redirect_request(None, None, 302, 'moved', {}, 'https://other'))

    def test_changed_response_origin_and_oversize_stream_are_denied(self):
        for url, body in (('https://other.example/file', b'a'),
                          ('https://www.googleapis.com/drive/v3/files/doc', b'abcd')):
            class Opener:
                def open(self, request, timeout):
                    response = Response(body)
                    response.url = url
                    return response
            client = self.api.DriveHTTPTransport(lambda: 'synthetic-secret', opener=Opener())
            with self.assertRaises(self.api.DocumentAccessError):
                client.get('files/doc', params={}, max_bytes=3)

    def test_transport_rejects_arbitrary_urls_and_methods_by_design(self):
        client = self.api.DriveHTTPTransport(lambda: 'synthetic-secret')
        for path in ('https://other.example', '../files/doc', 'files/doc/permissions/extra', 'files/doc?secret=x'):
            with self.assertRaises(self.api.DocumentAccessError):
                client.get(path, params={}, max_bytes=3)

    def test_supplier_and_network_errors_are_sanitized(self):
        def supplier():
            raise RuntimeError('synthetic-secret')
        client = self.api.DriveHTTPTransport(supplier)
        with self.assertRaises(self.api.DocumentAccessError) as caught:
            client.get('files/doc', params={}, max_bytes=3)
        self.assertNotIn('synthetic-secret', str(caught.exception))
        self.assertIsNone(caught.exception.__cause__)


if __name__ == '__main__':
    unittest.main()
