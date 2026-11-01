"""Synthetic tests for nested project scopes within a canonical Drive root."""
from dataclasses import replace
from datetime import datetime, timedelta, timezone
import unittest

from integrations.drive import DocumentAccessError, DocumentPolicy, DriveDocuments, EvidenceSpan, OutputPolicy
from tests.document_access.test_documents import FakeDrive, FOLDER, SHORTCUT, metadata


class NestedScopeCandidateTests(unittest.TestCase):
    def setUp(self):
        self.provider = FakeDrive()
        self.provider.error = DocumentAccessError
        self.provider.files['above'] = metadata('above', ['root'], FOLDER)
        self.provider.files['project-a'] = metadata('project-a', ['above'], FOLDER)
        self.provider.files['project-b'] = metadata('project-b', ['above'], FOLDER)
        self.provider.files['doc'] = metadata('doc', ['project-a'])
        self.policy = DocumentPolicy(tenant_id='tenant-a', company_id='company-a',
            project_id='project-a', access_policy_id='policy-a-v1',
            root_ids=frozenset({'root'}), shared_drive_ids=frozenset(),
            output_policy=OutputPolicy(frozenset()),
            subtree_root_ids=frozenset({'project-a', 'project-b'}))
        self.client = DriveDocuments(self.policy, self.provider)

    def media_count(self):
        return sum(params.get('alt') == 'media' or path.endswith('/export')
                   for path, params, _ in self.provider.requests)

    def test_capture_has_project_and_canonical_ancestry_with_one_media_read(self):
        read = self.client.get_document('doc')
        self.assertEqual(read.reference.access_policy_id, 'policy-a-v1')
        self.assertEqual(read.content, b'synthetic content')
        self.assertEqual({x.source_id for x in read.dependencies}, {'doc', 'project-a', 'above', 'root'})
        self.assertEqual(self.media_count(), 1)
        self.assertFalse(any(path == 'files/project-b' for path, _, _ in self.provider.requests))

    def test_document_outside_project_inside_canonical_denied_before_media(self):
        self.provider.files['doc']['parents'] = ['above']
        with self.assertRaises(DocumentAccessError): self.client.get_document('doc')
        self.assertEqual(self.media_count(), 0)

    def test_project_root_moved_outside_canonical_before_capture_denied_before_media(self):
        self.provider.files['project-a']['parents'] = ['outside']
        with self.assertRaises(DocumentAccessError): self.client.get_document('doc')
        self.assertEqual(self.media_count(), 0)

    def test_intermediate_ancestor_moved_outside_canonical_before_capture_denied_before_media(self):
        self.provider.files['above']['parents'] = ['outside']
        with self.assertRaises(DocumentAccessError): self.client.get_document('doc')
        self.assertEqual(self.media_count(), 0)

    def test_nonfolder_source_cannot_be_used_as_subtree_root(self):
        policy = replace(self.policy, subtree_root_ids=frozenset({'doc'}))
        with self.assertRaises(DocumentAccessError): DriveDocuments(policy, self.provider).get_document('doc')
        self.assertEqual(self.media_count(), 0)

    def test_unrelated_project_root_outside_canonical_does_not_authorize_it_or_block_a(self):
        self.provider.files['project-b']['parents'] = ['outside']
        self.provider.files['doc-b'] = metadata('doc-b', ['project-b'])
        read = self.client.get_document('doc')
        self.assertEqual(read.reference.source_id, 'doc')
        with self.assertRaises(DocumentAccessError): self.client.get_document('doc-b')
        self.assertEqual(self.media_count(), 1)

    def test_relevant_source_moved_during_media_is_denied_after_internal_read(self):
        def mutate(fake):
            fake.files['doc']['parents'] = ['above']
            fake.files['doc']['version'] = '2'
        self.provider.after_read = mutate
        with self.assertRaises(DocumentAccessError): self.client.get_document('doc')
        self.assertEqual(self.media_count(), 1)

    def test_root_moved_after_its_metadata_before_media_is_denied_after_internal_read(self):
        # A sequential traversal cannot freeze Drive state between metadata and media.
        changed = False
        def mutate(fake, identity):
            nonlocal changed
            if identity == 'root' and not changed:
                changed = True
                fake.files['project-a']['parents'] = ['outside']
                fake.files['project-a']['version'] = '2'
        self.provider.on_metadata = mutate
        with self.assertRaises(DocumentAccessError): self.client.get_document('doc')
        self.assertTrue(changed)
        self.assertEqual(self.media_count(), 1)

    def test_acl_above_project_changes_during_media_are_denied(self):
        def mutate(fake):
            fake.files['above']['permissions'][0]['role'] = 'writer'
            fake.files['above']['version'] = '2'
        self.provider.after_read = mutate
        with self.assertRaises(DocumentAccessError): self.client.get_document('doc')
        self.assertEqual(self.media_count(), 1)

    def test_unavailable_ancestor_above_project_denies_before_media(self):
        self.provider.files['above']['trashed'] = True
        with self.assertRaises(DocumentAccessError): self.client.get_document('doc')
        self.assertEqual(self.media_count(), 0)

    def test_evidence_stays_revoked_after_canonical_ancestor_recovers(self):
        def extract(read):
            return [EvidenceSpan(document=read.reference, method='text',
                                 extractor_version='synthetic-1', page=1, excerpt='synthetic')]
        client = DriveDocuments(self.policy, self.provider, extractor=extract)
        ref = client.get_document('doc').reference
        evidence = client.get_evidence(ref)
        self.provider.files['above']['permissions'][0]['role'] = 'writer'
        self.provider.files['above']['version'] = '2'
        self.assertFalse(client.is_derivative_current(evidence.derivative_id))
        self.provider.files['above']['permissions'][0]['role'] = 'reader'
        self.provider.files['above']['version'] = '1'
        self.assertFalse(client.is_derivative_current(evidence.derivative_id))

    def test_reference_stays_invalid_after_failed_ancestor_revalidation(self):
        now = [datetime(2026, 11, 1, tzinfo=timezone.utc)]
        def extract(read):
            return [EvidenceSpan(document=read.reference, method='text',
                                 extractor_version='synthetic-1', page=1, excerpt='synthetic')]
        client = DriveDocuments(self.policy, self.provider, clock=lambda:now[0], extractor=extract)
        old_ref = client.get_document('doc').reference
        self.provider.files['above']['permissions'][0]['role'] = 'writer'
        self.provider.requests.clear()
        for _ in range(2):
            with self.assertRaises(DocumentAccessError): client.get_evidence(old_ref)
        self.assertEqual(self.media_count(),0)
        self.provider.files['above']['permissions'][0]['role'] = 'reader'
        with self.assertRaises(DocumentAccessError): client.get_evidence(old_ref)
        self.assertEqual(self.media_count(),0)
        # A capture with the same timestamp and bytes would have the same ref;
        # it cannot resurrect a ref that was already invalidated.
        with self.assertRaises(DocumentAccessError): client.get_document('doc')
        now[0] += timedelta(seconds=1)
        fresh = client.get_document('doc').reference
        self.assertTrue(client.get_evidence(fresh).spans)

    def test_observed_ancestor_change_invalidates_all_related_captures(self):
        now = [datetime(2026, 11, 1, tzinfo=timezone.utc)]
        def extract(read):
            return [EvidenceSpan(document=read.reference, method='text',
                                 extractor_version='synthetic-1', page=1, excerpt='synthetic')]
        client = DriveDocuments(self.policy,self.provider,clock=lambda:now[0],extractor=extract)
        first = client.get_document('doc').reference
        now[0] += timedelta(seconds=1)
        second = client.get_document('doc').reference
        self.provider.files['above']['permissions'][0]['role'] = 'writer'
        with self.assertRaises(DocumentAccessError):client.get_evidence(first)
        self.provider.files['above']['permissions'][0]['role'] = 'reader'
        self.provider.requests.clear()
        with self.assertRaises(DocumentAccessError):client.get_evidence(second)
        self.assertEqual(self.media_count(),0)
        with self.assertRaises(DocumentAccessError):client.get_document('doc')

    def test_change_during_extraction_invalidates_reference_before_later_use(self):
        def extract(read):
            self.provider.files['above']['permissions'][0]['role'] = 'writer'
            return [EvidenceSpan(document=read.reference, method='text',
                                 extractor_version='synthetic-1', page=1, excerpt='synthetic')]
        client = DriveDocuments(self.policy,self.provider,extractor=extract)
        ref = client.get_document('doc').reference
        with self.assertRaises(DocumentAccessError):client.get_evidence(ref)
        self.provider.files['above']['permissions'][0]['role'] = 'reader'
        self.provider.requests.clear()
        with self.assertRaises(DocumentAccessError):client.get_evidence(ref)
        self.assertEqual(self.media_count(),0)

    def test_extractor_failure_without_source_change_does_not_invalidate_capture(self):
        fail = [True]
        def extract(read):
            if fail[0]: raise RuntimeError('synthetic extractor failure')
            return [EvidenceSpan(document=read.reference, method='text',
                                 extractor_version='synthetic-1', page=1, excerpt='synthetic')]
        client = DriveDocuments(self.policy,self.provider,extractor=extract)
        ref = client.get_document('doc').reference
        with self.assertRaises(DocumentAccessError):client.get_evidence(ref)
        fail[0]=False
        self.assertTrue(client.get_evidence(ref).spans)

    def test_reordered_inline_acl_does_not_invalidate_unchanged_permissions(self):
        self.provider.files['above']['permissions'] = [
            {'id':'reader-a','type':'user','role':'reader'},
            {'id':'reader-b','type':'user','role':'reader'}]
        def extract(read):
            return [EvidenceSpan(document=read.reference, method='text',
                                 extractor_version='synthetic-1', page=1, excerpt='synthetic')]
        client=DriveDocuments(self.policy,self.provider,extractor=extract)
        ref=client.get_document('doc').reference
        self.provider.files['above']['permissions'].reverse()
        try:
            evidence=client.get_evidence(ref)
        except DocumentAccessError:
            self.fail('reordering unchanged inline ACL should not invalidate capture')
        self.assertTrue(evidence.spans)
        self.provider.files['above']['permissions'][0]['role']='writer'
        with self.assertRaises(DocumentAccessError):client.get_evidence(ref)

    def test_acl_normalization_preserves_duplicate_entries(self):
        item={'id':'reader-a','type':'user','role':'reader'}
        self.provider.files['above']['permissions'] = [dict(item),dict(item)]
        def extract(read):
            return [EvidenceSpan(document=read.reference, method='text',
                                 extractor_version='synthetic-1', page=1, excerpt='synthetic')]
        client=DriveDocuments(self.policy,self.provider,extractor=extract)
        ref=client.get_document('doc').reference
        self.assertTrue(client.get_evidence(ref).spans)
        self.provider.files['above']['permissions'].pop()
        with self.assertRaises(DocumentAccessError):client.get_evidence(ref)

    def test_change_during_final_output_check_invalidates_reference(self):
        policy = replace(self.policy,output_policy=OutputPolicy(frozenset({'output'})))
        client = DriveDocuments(policy,self.provider)
        ref = client.get_document('doc').reference
        count = 0
        def mutate(fake,identity):
            nonlocal count
            if identity=='doc':
                count += 1
                if count==5: fake.files['above']['permissions'][0]['role'] = 'writer'
        self.provider.on_metadata=mutate
        def proposal():
            return client.submit_output(ref,destination_id='output',content=b'synthetic',
                content_mime='text/plain',intent_id='00000000-0000-4000-8000-000000000001',
                idempotency_key='synthetic-output',procedure_version='v1',
                now=datetime(2026,11,1,tzinfo=timezone.utc))
        with self.assertRaises(DocumentAccessError):proposal()
        self.assertGreaterEqual(count,5)
        self.provider.on_metadata=None
        self.provider.files['above']['permissions'][0]['role'] = 'reader'
        self.provider.requests.clear()
        with self.assertRaises(DocumentAccessError):proposal()
        self.assertEqual(self.media_count(),0)

    def test_search_only_returns_documents_in_allowed_subtree(self):
        self.provider.files['other'] = metadata('other', ['above'])
        self.provider.pages[''] = {'files':[{'id':'doc'}, {'id':'other'}]}
        result = self.client.search_documents()
        self.assertEqual([item.source_id for item in result.documents], ['doc'])
        self.assertEqual(self.media_count(), 0)

    def test_denied_ancestor_metadata_does_not_invalidate_valid_captures_or_evidence(self):
        def extract(read):
            return [EvidenceSpan(document=read.reference, method='text',
                                 extractor_version='synthetic-1', page=1, excerpt='synthetic')]
        client = DriveDocuments(self.policy,self.provider,extractor=extract)
        ref = client.get_document('doc').reference
        evidence = client.get_evidence(ref)
        self.provider.pages[''] = {'files':[{'id':'root'}, {'id':'doc'}]}
        self.assertEqual([hit.source_id for hit in client.search_documents().documents],['doc'])
        self.assertTrue(client.is_derivative_current(evidence.derivative_id))
        self.assertTrue(client.get_evidence(ref).spans)
        with self.assertRaises(DocumentAccessError):client.get_document('root')
        self.assertTrue(client.is_derivative_current(evidence.derivative_id))
        self.assertTrue(client.get_evidence(ref).spans)

    def test_denied_ancestor_inspection_does_not_invalidate_valid_capture(self):
        def extract(read):
            return [EvidenceSpan(document=read.reference, method='text',
                                 extractor_version='synthetic-1', page=1, excerpt='synthetic')]
        client = DriveDocuments(self.policy,self.provider,extractor=extract)
        ref = client.get_document('doc').reference
        evidence = client.get_evidence(ref)
        with self.assertRaises(DocumentAccessError):client.inspect_document('root')
        self.assertTrue(client.is_derivative_current(evidence.derivative_id))
        self.assertTrue(client.get_evidence(ref).spans)

    def test_inspection_observes_acl_change_and_invalidates_prior_capture(self):
        def extract(read):
            return [EvidenceSpan(document=read.reference, method='text',
                                 extractor_version='synthetic-1', page=1, excerpt='synthetic')]
        client = DriveDocuments(self.policy,self.provider,extractor=extract)
        ref = client.get_document('doc').reference
        evidence = client.get_evidence(ref)
        self.provider.files['above']['permissions'][0]['role']='writer'
        self.provider.requests.clear()
        inspection=client.inspect_document('doc')
        self.assertIn('above',{item.source_id for item in inspection.dependencies})
        self.assertEqual(self.media_count(),0)
        self.provider.files['above']['permissions'][0]['role']='reader'
        self.assertFalse(client.is_derivative_current(evidence.derivative_id))
        with self.assertRaises(DocumentAccessError):client.get_evidence(ref)
        self.assertEqual(self.media_count(),0)

    def test_inspection_of_unrelated_denied_document_keeps_capture_valid(self):
        def extract(read):
            return [EvidenceSpan(document=read.reference, method='text',
                                 extractor_version='synthetic-1', page=1, excerpt='synthetic')]
        client = DriveDocuments(self.policy,self.provider,extractor=extract)
        ref = client.get_document('doc').reference
        evidence = client.get_evidence(ref)
        self.provider.files['other'] = metadata('other',['project-a'])
        self.provider.files['other']['capabilities']['canDownload'] = False
        with self.assertRaises(DocumentAccessError):client.inspect_document('other')
        self.assertTrue(client.is_derivative_current(evidence.derivative_id))
        self.assertTrue(client.get_evidence(ref).spans)

    def test_inspection_of_revoked_source_invalidates_capture_after_restore(self):
        def extract(read):
            return [EvidenceSpan(document=read.reference, method='text',
                                 extractor_version='synthetic-1', page=1, excerpt='synthetic')]
        client = DriveDocuments(self.policy,self.provider,extractor=extract)
        ref = client.get_document('doc').reference
        self.provider.files['doc']['capabilities']['canDownload'] = False
        with self.assertRaises(DocumentAccessError):client.inspect_document('doc')
        self.provider.files['doc']['capabilities']['canDownload'] = True
        self.provider.requests.clear()
        with self.assertRaises(DocumentAccessError):client.get_evidence(ref)
        self.assertEqual(self.media_count(),0)

    def test_capability_revoked_during_inspection_invalidates_capture(self):
        def extract(read):
            return [EvidenceSpan(document=read.reference, method='text',
                                 extractor_version='synthetic-1', page=1, excerpt='synthetic')]
        client = DriveDocuments(self.policy,self.provider,extractor=extract)
        ref = client.get_document('doc').reference
        evidence = client.get_evidence(ref)
        count = 0
        def mutate(fake,identity):
            nonlocal count
            if identity=='doc':
                count += 1
                if count==2:fake.files['doc']['capabilities']['canDownload']=False
        self.provider.on_metadata=mutate
        self.provider.requests.clear()
        with self.assertRaises(DocumentAccessError):client.inspect_document('doc')
        self.assertGreaterEqual(count,2)
        self.assertEqual(self.media_count(),0)
        self.provider.on_metadata=None
        self.provider.files['doc']['capabilities']['canDownload']=True
        self.assertFalse(client.is_derivative_current(evidence.derivative_id))
        with self.assertRaises(DocumentAccessError):client.get_evidence(ref)
        self.assertEqual(self.media_count(),0)

    def test_shortcut_and_target_must_each_pass_subtree_scope(self):
        self.provider.files['link'] = metadata('link', ['project-a'], SHORTCUT,
                                               shortcutDetails={'targetId':'doc'})
        self.assertEqual(self.client.get_document('link').reference.source_id, 'doc')
        self.provider.requests.clear()
        self.provider.files['doc']['parents'] = ['above']
        with self.assertRaises(DocumentAccessError): self.client.get_document('link')
        self.assertEqual(self.media_count(), 0)

    def test_shortcut_between_two_allowed_subtrees_is_allowed_by_m06(self):
        self.provider.files['doc-b'] = metadata('doc-b', ['project-b'])
        self.provider.files['link'] = metadata('link', ['project-a'], SHORTCUT,
                                               shortcutDetails={'targetId':'doc-b'})
        read = self.client.get_document('link')
        self.assertEqual((read.reference.source_id, read.reference.project_id), ('doc-b', 'project-a'))
        self.assertEqual(self.media_count(), 1)

    def test_allowing_ancestor_subtree_also_allows_nested_subtree(self):
        # There is no per-descendant deny rule in this policy proposal.
        self.provider.files['project-b']['parents'] = ['project-a']
        self.provider.files['doc-b'] = metadata('doc-b', ['project-b'])
        policy = replace(self.policy, subtree_root_ids=frozenset({'project-a'}))
        self.assertEqual(DriveDocuments(policy, self.provider).get_document('doc-b').reference.source_id, 'doc-b')

    def test_shortcut_moved_before_evidence_denied_before_target_media(self):
        self.provider.files['link'] = metadata('link', ['project-a'], SHORTCUT,
                                               shortcutDetails={'targetId':'doc'})
        def extract(read):
            return [EvidenceSpan(document=read.reference, method='text',
                                 extractor_version='synthetic-1', page=1, excerpt='synthetic')]
        client = DriveDocuments(self.policy, self.provider, extractor=extract)
        ref = client.get_document('link').reference
        self.provider.requests.clear()
        self.provider.files['link']['parents'] = ['above']
        self.provider.files['link']['version'] = '2'
        with self.assertRaises(DocumentAccessError): client.get_evidence(ref)
        self.assertEqual(self.media_count(), 0)

    def test_shortcut_moved_within_allowed_scope_denied_before_target_media(self):
        self.provider.files['link'] = metadata('link', ['project-a'], SHORTCUT,
                                               shortcutDetails={'targetId':'doc'})
        def extract(read):
            return [EvidenceSpan(document=read.reference, method='text',
                                 extractor_version='synthetic-1', page=1, excerpt='synthetic')]
        client = DriveDocuments(self.policy, self.provider, extractor=extract)
        ref = client.get_document('link').reference
        self.provider.requests.clear()
        self.provider.files['link']['parents'] = ['project-b']
        self.provider.files['link']['version'] = '2'
        with self.assertRaises(DocumentAccessError): client.get_evidence(ref)
        self.assertEqual(self.media_count(), 0)

    def test_colliding_reference_with_changed_shortcut_is_permanently_invalidated(self):
        self.provider.files['link'] = metadata('link', ['project-a'], SHORTCUT,
                                               shortcutDetails={'targetId':'doc'})
        now = [datetime(2026, 11, 1, tzinfo=timezone.utc)]
        def extract(read):
            return [EvidenceSpan(document=read.reference, method='text',
                                 extractor_version='synthetic-1', page=1, excerpt='synthetic')]
        client = DriveDocuments(self.policy, self.provider, clock=lambda: now[0], extractor=extract)
        old_ref = client.get_document('link').reference
        self.provider.files['link']['parents'] = ['project-b']
        self.provider.files['link']['version'] = '2'
        with self.assertRaises(DocumentAccessError): client.get_document('link')
        self.provider.files['link']['parents'] = ['project-a']
        self.provider.files['link']['version'] = '1'
        self.provider.requests.clear()
        with self.assertRaises(DocumentAccessError): client.get_evidence(old_ref)
        self.assertEqual(self.media_count(), 0)
        now[0] += timedelta(seconds=1)
        self.assertNotEqual(client.get_document('link').reference, old_ref)

    def test_direct_and_shortcut_capture_with_identical_ref_is_ambiguous(self):
        self.provider.files['link'] = metadata('link', ['project-a'], SHORTCUT,
                                               shortcutDetails={'targetId':'doc'})
        now = datetime(2026, 11, 1, tzinfo=timezone.utc)
        for first, second in (('doc','link'),('link','doc')):
            with self.subTest(first=first):
                client = DriveDocuments(self.policy, self.provider, clock=lambda: now)
                ref = client.get_document(first).reference
                with self.assertRaises(DocumentAccessError): client.get_document(second)
                self.provider.requests.clear()
                with self.assertRaises(DocumentAccessError): client.get_evidence(ref)
                self.assertEqual(self.media_count(), 0)

    def test_shortcut_outside_subtree_is_denied_before_target_lookup(self):
        self.provider.files['link'] = metadata('link', ['above'], SHORTCUT,
                                               shortcutDetails={'targetId':'doc'})
        with self.assertRaises(DocumentAccessError): self.client.get_document('link')
        self.assertFalse(any(path == 'files/doc' for path, _, _ in self.provider.requests))
        self.assertEqual(self.media_count(), 0)

    def test_empty_subtree_keeps_existing_canonical_policy_behavior(self):
        policy = replace(self.policy, subtree_root_ids=frozenset())
        self.provider.files['doc']['parents'] = ['above']
        self.assertEqual(DriveDocuments(policy, self.provider).get_document('doc').reference.source_id, 'doc')

    def test_scope_set_is_defensively_frozen_and_validated(self):
        roots = {'project-a'}
        policy = replace(self.policy, subtree_root_ids=roots)
        roots.clear()
        self.assertEqual(policy.subtree_root_ids, frozenset({'project-a'}))
        for value in (['project-a'], {'bad id'}):
            with self.subTest(value=value), self.assertRaises(DocumentAccessError):
                replace(self.policy, subtree_root_ids=value)

    def test_output_cannot_overlap_project_scope_root(self):
        with self.assertRaises(DocumentAccessError):
            replace(self.policy, output_policy=OutputPolicy(frozenset({'project-a'})))

    def test_nested_outer_roots_allow_a_later_root_after_the_permitted_subtree(self):
        self.provider.files['inner'] = metadata('inner', ['project-a'], FOLDER)
        self.provider.files['doc']['parents'] = ['inner']
        policy = replace(self.policy, root_ids=frozenset({'inner', 'root'}),
                         subtree_root_ids=frozenset({'project-a'}))
        read = DriveDocuments(policy, self.provider).get_document('doc')
        self.assertEqual(read.reference.source_id, 'doc')
        self.assertIn('root', {item.source_id for item in read.dependencies})

    def test_single_outer_root_below_permitted_subtree_denies_without_walking_above(self):
        self.provider.files['inner'] = metadata('inner', ['project-a'], FOLDER)
        self.provider.files['doc']['parents'] = ['inner']
        policy = replace(self.policy, root_ids=frozenset({'inner'}),
                         subtree_root_ids=frozenset({'project-a'}))
        with self.assertRaises(DocumentAccessError):
            DriveDocuments(policy, self.provider).get_document('doc')
        self.assertFalse(any(path == 'files/project-a' for path, _, _ in self.provider.requests))
        self.assertEqual(self.media_count(), 0)

    def test_multiple_outer_roots_may_query_above_first_before_denial(self):
        # Characterizes metadata-only traversal; no media or result is released.
        self.provider.files['inner'] = metadata('inner', ['ancestor-outside'], FOLDER)
        self.provider.files['ancestor-outside'] = metadata('ancestor-outside', ['outside'], FOLDER)
        self.provider.files['doc']['parents'] = ['inner']
        policy = replace(self.policy, root_ids=frozenset({'inner','other-root'}),
                         subtree_root_ids=frozenset({'project-a'}))
        with self.assertRaises(DocumentAccessError):
            DriveDocuments(policy,self.provider).get_document('doc')
        self.assertTrue(any(path=='files/ancestor-outside' for path,_,_ in self.provider.requests))
        self.assertEqual(self.media_count(),0)


if __name__ == '__main__':
    unittest.main(verbosity=2)
