import copy
import unittest
from tests.common.admission_candidate import Admission, Denied
from integrations.common.protocol import payload_hash
from tests.document_access import test_documents as document_fixtures

class AdmissionTests(unittest.TestCase):
    def setUp(self):
        self.case=document_fixtures.DocumentTests(methodName='test_read_binds_exact_bytes_version_policy_and_export_mime')
        self.case.setUp(); self.intent=self.case.proposal(self.case.read().reference)
        self.intent.update(state='authorized',authorization_ref='synthetic:decision')
        keys=('intent_id','tenant_id','operation_type','idempotency_key','payload_sha256','procedure_version')
        self.binding={k:self.intent[k] for k in keys};self.binding.update(approval_ref='synthetic:decision',expires_at='2099-01-01T00:00:00Z')
        self.decision={'approved':True,'binding':self.binding}
        self.gate=Admission(self.case.client,lambda ref:self.decision)
    def accept(self):return self.gate.check(self.intent,document_fixtures.NOW)
    def test_valid(self):self.assertTrue(self.accept())
    def test_revision(self):
        self.case.fake.files['doc']['version']='2'
        with self.assertRaises(Denied):self.accept()
    def test_scope(self):
        self.case.fake.files['doc']['parents']=['outside']
        with self.assertRaises(Denied):self.accept()
    def test_unapproved(self):
        self.decision['approved']=False
        with self.assertRaises(Denied):self.accept()
    def test_auth_binding(self):
        self.binding['tenant_id']='other'
        with self.assertRaises(Denied):self.accept()
    def test_expired(self):
        self.binding['expires_at']='2020-01-01T00:00:00Z'
        with self.assertRaises(Denied):self.accept()
    def test_authority_outage(self):
        def broken(ref):raise OSError('offline')
        self.gate.authority=broken
        with self.assertRaises(Denied):self.accept()
    def test_modified_payload_without_rehash(self):
        self.intent['payload']['destination_id']='other'
        with self.assertRaises(Denied):self.accept()
    def test_modified_payload_rehashed_even_if_authority_rebound(self):
        self.intent['payload']['destination_id']='other';self.intent['payload_sha256']=payload_hash(self.intent['payload']);self.binding['payload_sha256']=self.intent['payload_sha256']
        with self.assertRaises(Denied):self.accept()
    def test_unregistered_identity(self):
        self.intent['intent_id']='00000000-0000-4000-8000-000000000002';self.binding['intent_id']=self.intent['intent_id']
        with self.assertRaises(Denied):self.accept()
    def test_tenant_changed_even_if_authority_rebound(self):
        self.intent['tenant_id']='other';self.binding['tenant_id']='other'
        with self.assertRaises(Denied):self.accept()
    def test_wrong_state(self):
        self.intent['state']='prepared'
        with self.assertRaises(Denied):self.accept()


class PublicContractTests(unittest.TestCase):
    setUp = AdmissionTests.setUp
    accept = AdmissionTests.accept
    def test_missing_registry_api_fails_closed(self):
        class ConsumerWithoutPublicAPI: pass
        self.gate.documents=ConsumerWithoutPublicAPI()
        with self.assertRaises(Denied): self.accept()

    def test_nonboolean_positive_response_fails_closed(self):
        class ConsumerWithWrongType:
            def registered_output_is_current(self, **kwargs): return 1
        self.gate.documents=ConsumerWithWrongType()
        with self.assertRaises(Denied): self.accept()

    def test_public_lookup_does_not_disclose_unknown_record(self):
        result=self.case.client.registered_output_is_current(
            intent_id='no-such-record', tenant_id=self.intent['tenant_id'],
            binding_sha256=self.intent['payload_sha256'],company_id='company',
            project_id='project',access_policy_id='policy')
        self.assertIs(result,False)

    def test_registration_binding_is_not_mutable_from_input(self):
        query={'intent_id':self.intent['intent_id'],'tenant_id':self.intent['tenant_id'],
            'binding_sha256':self.intent['payload_sha256'],
            'company_id':self.intent['payload']['source']['company_id'],
            'project_id':self.intent['payload']['source']['project_id'],
            'access_policy_id':self.intent['payload']['source']['access_policy_id']}
        self.assertIs(self.case.client.registered_output_is_current(**query),True)
        query['binding_sha256']='0'*64
        self.assertIs(self.case.client.registered_output_is_current(**query),False)
        self.assertTrue(self.accept())

if __name__=='__main__':unittest.main()
