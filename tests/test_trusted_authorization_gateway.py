"""Offline regressions using synthetic subjects and independent approval records."""

from dataclasses import replace
import unittest
from unittest.mock import patch

from scripts.trusted_authorization_gateway import (
    AuthorizationRequest,
    Decision,
    Operation,
    RepositoryRevision,
    SyntheticOwnerApproval,
    SyntheticPolicyIdentity,
    SyntheticSubject,
    SyntheticTrustContext,
    decide,
)


class TrustedAuthorizationGatewayTests(unittest.TestCase):
    def setUp(self):
        self.checkout = RepositoryRevision("hamedonassar95/Devobs", "a" * 40)
        self.policy = SyntheticPolicyIdentity(1, "b" * 40)
        self.request = AuthorizationRequest(
            self.checkout, "DEVOBS", "synthetic-fixtures/router.txt", Operation.READ, "source-discovery"
        )
        self.subject = SyntheticSubject("synthetic:reviewer", authenticated=True)
        self.approval = SyntheticOwnerApproval(
            "synthetic:approval-1", "synthetic:owner", self.subject.reference,
            self.request, self.policy, issued_at=100, expires_at=200, approved=True,
        )
        self.trusted = SyntheticTrustContext(
            self.subject, self.checkout, self.policy, "synthetic:owner",
            "synthetic:approval-1", self.approval, now=150,
        )

    def test_exact_match_is_synthetic_and_performs_no_io(self):
        with (patch("builtins.open", side_effect=AssertionError("unexpected file read")),
              patch("pathlib.Path.open", side_effect=AssertionError("unexpected file read")),
              patch("os.system", side_effect=AssertionError("unexpected command")),
              patch("subprocess.Popen", side_effect=AssertionError("unexpected process")),
              patch("socket.socket", side_effect=AssertionError("unexpected network access"))):
            self.assertIs(decide(self.request, self.trusted), Decision.SYNTHETIC_ALLOW)

    def test_requests_cannot_supply_trusted_context(self):
        forged = vars(self.request) | {"authenticated": True, "approval": self.approval}
        self.assertIs(decide(forged, self.trusted), Decision.INVALID_REQUEST)
        self.assertIs(decide(self.request, vars(self.trusted)), Decision.INVALID_TRUST_CONTEXT)
        self.assertIs(decide(self.request, None), Decision.INVALID_TRUST_CONTEXT)

    def test_missing_unverified_or_wrong_subject_is_denied(self):
        for subject in (None, SyntheticSubject("synthetic:reviewer", False),
                        SyntheticSubject("synthetic:reviewer", 1), SyntheticSubject("real-identity", True)):
            with self.subTest(subject=subject):
                self.assertIs(decide(self.request, replace(self.trusted, subject=subject)),
                              Decision.UNVERIFIED_SUBJECT)
        wrong_subject = replace(self.subject, reference="synthetic:other-reviewer")
        self.assertIs(decide(self.request, replace(self.trusted, subject=wrong_subject)),
                      Decision.APPROVAL_MISMATCH)

    def test_grant_requires_independent_owner_and_verified_record(self):
        variants = (
            replace(self.trusted, approval=None),
            replace(self.trusted, verified_approval_reference=None),
            replace(self.trusted, verified_approval_reference="synthetic:other-record"),
            replace(self.trusted, approval=replace(self.approval, approver="synthetic:other-owner")),
            replace(self.trusted, approval=replace(self.approval, approved=False)),
            replace(self.trusted, approval=replace(self.approval, approved=1)),
            replace(self.trusted, owner=self.subject.reference,
                    approval=replace(self.approval, approver=self.subject.reference)),
        )
        for index, context in enumerate(variants):
            with self.subTest(index=index):
                self.assertIs(decide(self.request, context), Decision.UNVERIFIED_APPROVAL)

    def test_exact_checkout_path_purpose_and_policy_binding(self):
        for request in (replace(self.request, path="synthetic-fixtures/other.txt"),
                        replace(self.request, purpose="other-purpose")):
            with self.subTest(request=request):
                self.assertIs(decide(request, self.trusted), Decision.APPROVAL_MISMATCH)
        other_checkout = replace(self.checkout, revision="c" * 40)
        request = replace(self.request, target=other_checkout)
        context = replace(self.trusted, approval=replace(self.approval, request=request))
        self.assertIs(decide(request, context), Decision.APPROVAL_MISMATCH)

        other_policy = replace(self.policy, revision="d" * 40)
        self.assertIs(decide(self.request, replace(self.trusted, policy=other_policy)), Decision.APPROVAL_MISMATCH)
        for policy in (replace(self.policy, version=2), replace(self.policy, version=True)):
            with self.subTest(policy=policy):
                self.assertIs(decide(self.request, replace(self.trusted, policy=policy)),
                              Decision.INVALID_TRUST_CONTEXT)

    def test_only_synthetic_read_paths_are_eligible(self):
        for changes in (
            {"path": "docs/AI_MODEL_STRATEGY.md"}, {"path": "synthetic-fixtures/../router.txt"},
            {"path": "synthetic-fixtures/*.txt"}, {"path": "synthetic-fixtures/Router.txt"},
            {"path": None}, {"path": "/synthetic-fixtures/router.txt"},
            {"operation": Operation.EXECUTE}, {"operation": Operation.MODIFY}, {"operation": Operation.CREATE},
            {"target": replace(self.checkout, repository="other/Devobs")},
            {"target": replace(self.checkout, revision="main")}, {"project": "CINEFORGE_AI"}, {"purpose": ""},
        ):
            with self.subTest(changes=changes):
                request = replace(self.request, **changes)
                context = replace(self.trusted, approval=replace(self.approval, request=request))
                self.assertIs(decide(request, context), Decision.INVALID_REQUEST)

    def test_exact_validity_window_and_invalid_clock(self):
        for now, outcome in ((99, Decision.APPROVAL_OUTSIDE_WINDOW), (100, Decision.SYNTHETIC_ALLOW),
                             (199, Decision.SYNTHETIC_ALLOW), (200, Decision.APPROVAL_OUTSIDE_WINDOW),
                             (True, Decision.INVALID_TRUST_CONTEXT)):
            with self.subTest(now=now):
                self.assertIs(decide(self.request, replace(self.trusted, now=now)), outcome)
        for approval in (replace(self.approval, expires_at=None), replace(self.approval, issued_at=True),
                         replace(self.approval, expires_at=99)):
            with self.subTest(approval=approval):
                self.assertIs(decide(self.request, replace(self.trusted, approval=approval)),
                              Decision.APPROVAL_OUTSIDE_WINDOW)
