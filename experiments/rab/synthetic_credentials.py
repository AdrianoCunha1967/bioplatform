"""Synthetic-only credential fixture; no external connector."""
import copy
import uuid

SYNTHETIC_INITIAL = str(uuid.uuid5(uuid.NAMESPACE_DNS, "initial.fixture.invalid"))
SYNTHETIC_REFRESHED = str(uuid.uuid5(uuid.NAMESPACE_DNS, "refresh.fixture.invalid"))
_DEFAULT = object()
from google.auth.credentials import Credentials

class SyntheticCredentials(Credentials):
    def __init__(self, token=_DEFAULT):
        super().__init__()
        self.token = SYNTHETIC_INITIAL if token is _DEFAULT else token
        self._test_scopes = ['https://www.googleapis.com/auth/drive']
        self._narrowed = False
        self._test_state = {'refresh_count': 0}

    @property
    def refresh_count(self):
        return self._test_state['refresh_count']

    @refresh_count.setter
    def refresh_count(self, value):
        self._test_state['refresh_count'] = value

    @property
    def scopes(self):
        return list(self._test_scopes)

    def with_scopes(self, scopes):
        if scopes != ['https://www.googleapis.com/auth/drive.readonly']:
            raise ValueError('unexpected synthetic scope')
        clone=copy.copy(self)
        clone._test_scopes=list(scopes)
        clone._narrowed=True
        clone.token=None
        clone.expiry=None
        return clone

    def refresh(self, request):
        # The test is intentionally independent of OAuth and network.
        self.refresh_count += 1
        if self._narrowed:
            self.token = 'first-readonly-token' if self.token is None else 'second-readonly-token'
        else:
            self.token = SYNTHETIC_REFRESHED
