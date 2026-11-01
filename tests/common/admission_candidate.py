"""Synthetic gate candidate. Returns a decision, never performs external effects.

The injected document consumer and authority resolver are trusted runtime objects,
not supplied by request payloads. The public document binding API is exploratory and process-local. Synchronous and not safe against TOCTOU.
"""
from copy import deepcopy
from integrations.common.protocol import validate_effect_intent, approval_binding_matches

class Denied(Exception): pass

class Admission:
    def __init__(self, documents, authority):
        if not callable(authority): raise ValueError('trusted authority required')
        self.documents, self.authority = documents, authority

    def check(self, supplied, now):
        try:
            intent=deepcopy(supplied)
            validate_effect_intent(intent)
            if intent['operation_type'] != 'drive.submit_output' or intent['state'] != 'authorized':
                raise Denied('wrong operation or state')
            source = intent['payload'].get('source', {})
            if type(source) is not dict:
                raise Denied('source missing')
            if self.documents.registered_output_is_current(
                intent_id=intent['intent_id'], tenant_id=intent['tenant_id'],
                binding_sha256=intent['payload_sha256'], company_id=source.get('company_id'),
                project_id=source.get('project_id'), access_policy_id=source.get('access_policy_id')
            ) is not True:
                raise Denied('document binding or freshness invalid')
            decision=self.authority(intent['authorization_ref'])
            if type(decision) is not dict or decision.get('approved') is not True:
                raise Denied('native authorization denied')
            if not approval_binding_matches(intent, decision.get('binding'), now=now):
                raise Denied('authorization binding invalid')
            return True
        except Exception as exc:
            if isinstance(exc, Denied): raise
            raise Denied('admission could not be verified') from None
