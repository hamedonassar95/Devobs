"""Decision-only authorization model for independently supplied synthetic evidence."""

from dataclasses import dataclass
from enum import Enum
import re


REPOSITORY = "hamedonassar95/Devobs"
PROJECT = "DEVOBS"
SYNTHETIC_POLICY_VERSION = 1
_REVISION = re.compile(r"[0-9a-f]{40}")
_REFERENCE = re.compile(r"synthetic:[a-z][a-z0-9-]{0,63}")
_PATH = re.compile(r"synthetic-fixtures/[a-z][a-z0-9_-]{0,63}\.txt")
_PURPOSE = re.compile(r"[a-z][a-z0-9-]{0,63}")


class Operation(Enum):
    READ = "READ"
    CREATE = "CREATE"
    MODIFY = "MODIFY"
    EXECUTE = "EXECUTE"


class Decision(Enum):
    SYNTHETIC_ALLOW = "SYNTHETIC_ALLOW"
    INVALID_REQUEST = "INVALID_REQUEST"
    UNVERIFIED_SUBJECT = "UNVERIFIED_SUBJECT"
    INVALID_TRUST_CONTEXT = "INVALID_TRUST_CONTEXT"
    UNVERIFIED_APPROVAL = "UNVERIFIED_APPROVAL"
    APPROVAL_MISMATCH = "APPROVAL_MISMATCH"
    APPROVAL_OUTSIDE_WINDOW = "APPROVAL_OUTSIDE_WINDOW"


@dataclass(frozen=True)
class RepositoryRevision:
    repository: str
    revision: str


@dataclass(frozen=True)
class AuthorizationRequest:
    """Untrusted request coordinates. Carries no identity or approval evidence."""

    target: RepositoryRevision
    project: str
    path: str
    operation: Operation
    purpose: str


@dataclass(frozen=True)
class SyntheticSubject:
    reference: str
    authenticated: bool


@dataclass(frozen=True)
class SyntheticPolicyIdentity:
    version: int
    revision: str


@dataclass(frozen=True)
class SyntheticOwnerApproval:
    reference: str
    approver: str
    subject: str
    request: AuthorizationRequest
    policy: SyntheticPolicyIdentity
    issued_at: int
    expires_at: int
    approved: bool


@dataclass(frozen=True)
class SyntheticTrustContext:
    """Values injected by the fixture harness, independently of the request."""

    subject: SyntheticSubject | None
    checkout: RepositoryRevision
    policy: SyntheticPolicyIdentity
    owner: str
    verified_approval_reference: str | None
    approval: SyntheticOwnerApproval | None
    now: int


def _matches(pattern: re.Pattern, value: object) -> bool:
    return type(value) is str and pattern.fullmatch(value) is not None


def _valid_revision(value: object) -> bool:
    return _matches(_REVISION, value) and value != "0" * 40


def _valid_repository(target: object) -> bool:
    return (type(target) is RepositoryRevision and type(target.repository) is str
            and target.repository == REPOSITORY and _valid_revision(target.revision))


def _valid_request(request: object) -> bool:
    return (type(request) is AuthorizationRequest and _valid_repository(request.target)
            and type(request.project) is str and request.project == PROJECT
            and _matches(_PATH, request.path) and request.operation is Operation.READ
            and _matches(_PURPOSE, request.purpose))


def _valid_policy(policy: object) -> bool:
    return (type(policy) is SyntheticPolicyIdentity and type(policy.version) is int
            and policy.version == SYNTHETIC_POLICY_VERSION and _valid_revision(policy.revision))


def _valid_time(value: object) -> bool:
    return type(value) is int and value >= 0


def decide(request: AuthorizationRequest, trusted: SyntheticTrustContext | None) -> Decision:
    """Match synthetic evidence. Authentication and approval verification occur outside this model."""
    if not _valid_request(request):
        return Decision.INVALID_REQUEST
    if type(trusted) is not SyntheticTrustContext:
        return Decision.INVALID_TRUST_CONTEXT
    subject = trusted.subject
    if (type(subject) is not SyntheticSubject or subject.authenticated is not True
            or not _matches(_REFERENCE, subject.reference)):
        return Decision.UNVERIFIED_SUBJECT
    if (not _valid_repository(trusted.checkout) or not _valid_policy(trusted.policy)
            or not _matches(_REFERENCE, trusted.owner) or not _valid_time(trusted.now)):
        return Decision.INVALID_TRUST_CONTEXT

    approval = trusted.approval
    if (type(approval) is not SyntheticOwnerApproval or approval.approved is not True
            or not _matches(_REFERENCE, trusted.verified_approval_reference)
            or not _matches(_REFERENCE, approval.reference)
            or approval.reference != trusted.verified_approval_reference
            or not _matches(_REFERENCE, approval.approver) or approval.approver != trusted.owner
            or approval.approver == subject.reference or not _matches(_REFERENCE, approval.subject)):
        return Decision.UNVERIFIED_APPROVAL
    if (not _valid_request(approval.request) or not _valid_policy(approval.policy)
            or trusted.checkout != request.target or approval.subject != subject.reference
            or approval.request != request or approval.policy != trusted.policy):
        return Decision.APPROVAL_MISMATCH
    if (not _valid_time(approval.issued_at) or not _valid_time(approval.expires_at)
            or not approval.issued_at <= trusted.now < approval.expires_at):
        return Decision.APPROVAL_OUTSIDE_WINDOW
    return Decision.SYNTHETIC_ALLOW
