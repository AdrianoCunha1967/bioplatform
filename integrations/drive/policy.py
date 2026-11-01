"""Consumer-owned policy; it is not proof of caller identity or native authority."""
from dataclasses import dataclass
from integrations.common import ContractError
from .models import source_id, text
from .transport import DocumentAccessError


@dataclass(frozen=True)
class OutputPolicy:
    destination_ids: frozenset[str]

    def __post_init__(self):
        try:
            if type(self.destination_ids) not in (set, frozenset):
                raise ContractError('output destinations must be a set')
            values = frozenset(self.destination_ids)
            for value in values:
                source_id(value)
            object.__setattr__(self, 'destination_ids', values)
        except ContractError:
            raise DocumentAccessError('invalid output policy') from None


@dataclass(frozen=True)
class DocumentPolicy:
    tenant_id: str
    company_id: str
    project_id: str
    access_policy_id: str
    root_ids: frozenset[str]
    shared_drive_ids: frozenset[str]
    output_policy: OutputPolicy
    max_ancestry_depth: int = 32
    blob_limit: int = 64 * 1024 * 1024
    export_limit: int = 10 * 1024 * 1024
    # If set, every traversed source path must contain at least one of these
    # folder IDs before reaching an outer root. Empty preserves legacy policy.
    subtree_root_ids: frozenset[str] = frozenset()

    def __post_init__(self):
        try:
            for name in ('tenant_id', 'company_id', 'project_id', 'access_policy_id'):
                text(getattr(self, name), name, 128)
            for name in ('root_ids', 'shared_drive_ids', 'subtree_root_ids'):
                values = getattr(self, name)
                if type(values) not in (set, frozenset):
                    raise ContractError('policy identifiers must be sets')
                values = frozenset(values)
                for value in values:
                    source_id(value)
                object.__setattr__(self, name, values)
            if not self.root_ids or type(self.output_policy) is not OutputPolicy:
                raise ContractError('source roots and explicit output policy required')
            if (self.root_ids | self.subtree_root_ids) & self.output_policy.destination_ids:
                raise ContractError('output roots must be separate from source roots')
            for name, maximum in (('max_ancestry_depth', 128), ('blob_limit', 64 * 1024 * 1024), ('export_limit', 10 * 1024 * 1024)):
                value = getattr(self, name)
                if type(value) is not int or not 1 <= value <= maximum:
                    raise ContractError('invalid policy bound')
        except ContractError:
            raise DocumentAccessError('invalid document policy') from None
