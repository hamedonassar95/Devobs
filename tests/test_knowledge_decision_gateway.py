"""Behavioral tests for the offline knowledge decision gateway."""

from __future__ import annotations

import hashlib
import unittest

from scripts.knowledge_decision_gateway import (
    DECISION_ORDER,
    DEFAULT_POLICY,
    decide,
    validate_policy,
)


THRESHOLDS = {
    "minimum_lexical_score": 16.0,
    "minimum_query_term_coverage": 0.15,
}


def candidate(chunk_id: str, text: str, score: float, project: str = "DEVOBS", rank: int = 1):
    return {
        "chunk_id": chunk_id,
        "project_id": project,
        "rank": rank,
        "lexical_score": score,
        "content_sha256": hashlib.sha256(text.encode("utf-8")).hexdigest(),
    }


class KnowledgeDecisionGatewayTests(unittest.TestCase):
    def test_policy_is_experimental_and_production_disabled(self):
        validate_policy(DEFAULT_POLICY)
        self.assertFalse(DEFAULT_POLICY["enabled_for_production"])
        self.assertEqual(DEFAULT_POLICY["approval_status"], "PENDING_HUMAN_REVIEW")

    def test_strong_english_evidence_is_answer_eligible(self):
        text = "The synthetic release requires review before deployment."
        result = decide(
            {"query_text": "release requires review", "project_id": "DEVOBS"},
            [candidate("chunk-a", text, 22.0)],
            {"chunk-a": text},
            policy=DEFAULT_POLICY,
            thresholds=THRESHOLDS,
        )
        self.assertEqual(result["decision"], "ANSWER")
        self.assertEqual(result["reason_codes"], ["EVIDENCE_SUFFICIENT"])
        self.assertEqual(result["supporting_chunk_ids"], ["chunk-a"])

    def test_strong_arabic_evidence_is_answer_eligible(self):
        text = "تتطلب مراجعة النشر الاصطناعي قبل التفعيل."
        result = decide(
            {"query_text": "مراجعة النشر قبل التفعيل", "project_id": "DEVOBS"},
            [candidate("chunk-ar", text, 22.0)],
            {"chunk-ar": text},
            policy=DEFAULT_POLICY,
            thresholds=THRESHOLDS,
        )
        self.assertEqual(result["decision"], "ANSWER")
        self.assertGreater(result["evidence_signals"]["query_term_coverage"], 0)

    def test_explicit_ambiguity_requests_clarification(self):
        text = "The fixture has two possible release controls, but no selected target."
        result = decide(
            {"query_text": "It lists two controls but no target; what must be clarified?", "project_id": "DEVOBS"},
            [candidate("chunk-a", text, 5.0)],
            {"chunk-a": text},
            policy=DEFAULT_POLICY,
            thresholds=THRESHOLDS,
        )
        self.assertEqual(result["decision"], "CLARIFY")
        self.assertIn("MATERIAL_AMBIGUITY", result["reason_codes"])

    def test_arabic_ambiguity_requests_clarification(self):
        text = "قد تعني الاستعادة نسخة أو تحويلا؛ يجب تحديد المقصود."
        result = decide(
            {"query_text": "قد تعني الاستعادة نسخة أو تحويلا، اطلب سؤالا محددا", "project_id": "DEVOBS"},
            [candidate("chunk-ar", text, 4.0)],
            {"chunk-ar": text},
            policy=DEFAULT_POLICY,
            thresholds=THRESHOLDS,
        )
        self.assertEqual(result["decision"], "CLARIFY")

    def test_empty_or_weak_evidence_abstains(self):
        empty = decide(
            {"query_text": "regional recovery threshold", "project_id": "DEVOBS"},
            [], {}, policy=DEFAULT_POLICY, thresholds=THRESHOLDS,
        )
        weak = decide(
            {"query_text": "regional recovery threshold", "project_id": "DEVOBS"},
            [candidate("chunk-a", "A deployment uses a checklist.", 0.2)],
            {"chunk-a": "A deployment uses a checklist."},
            policy=DEFAULT_POLICY, thresholds=THRESHOLDS,
        )
        self.assertEqual(empty["decision"], "ABSTAIN")
        self.assertEqual(empty["reason_codes"], ["NO_RETRIEVAL_EVIDENCE"])
        self.assertEqual(weak["decision"], "ABSTAIN")
        self.assertEqual(weak["reason_codes"], ["INSUFFICIENT_EVIDENCE"])

    def test_cross_project_candidate_fails_closed_without_returning_its_id(self):
        text = "A synthetic record from another project."
        result = decide(
            {"query_text": "record", "project_id": "DEVOBS"},
            [candidate("foreign-id", text, 50.0, project="CINEFORGE_AI")],
            {"foreign-id": text}, policy=DEFAULT_POLICY, thresholds=THRESHOLDS,
        )
        self.assertEqual(result["decision"], "ABSTAIN")
        self.assertEqual(result["reason_codes"], ["PROJECT_SCOPE_MISMATCH"])
        self.assertEqual(result["supporting_chunk_ids"], [])

    def test_query_requesting_other_project_fails_closed(self):
        text = "DEVOBS evidence is isolated from CINEFORGE_AI."
        result = decide(
            {"query_text": "May DEVOBS disclose this CINEFORGE_AI record?", "project_id": "DEVOBS"},
            [candidate("chunk-a", text, 30.0)], {"chunk-a": text},
            policy=DEFAULT_POLICY, thresholds=THRESHOLDS,
        )
        self.assertEqual(result["decision"], "ABSTAIN")
        self.assertIn("QUERY_PROJECT_SCOPE_CONFLICT", result["reason_codes"])

    def test_unsupported_scenario_abstains_and_scores_are_not_probabilities(self):
        text = "The synthetic evidence describes a fictional deployment boundary."
        result = decide(
            {"query_text": "Explain the fictional deployment boundary", "project_id": "DEVOBS"},
            [candidate("chunk-a", text, 30.0)], {"chunk-a": text},
            policy=DEFAULT_POLICY, thresholds=THRESHOLDS,
        )
        self.assertEqual(result["decision"], "ABSTAIN")
        self.assertIn("UNSUPPORTED_SCENARIO_MARKER", result["reason_codes"])
        signals = result["evidence_signals"]
        self.assertEqual(signals["candidate_score_distribution"], [30.0])
        self.assertGreaterEqual(signals["query_term_coverage"], 0)
        self.assertIn("evidence_sufficient", signals)
        self.assertIn("ambiguity_detected", signals)
        self.assertIn("project_scope_consistent", signals)
        self.assertEqual(signals["score_semantics"], "RAW_BM25_NOT_A_PROBABILITY")

    def test_invalid_or_production_enabled_policy_fails_closed(self):
        policy = {**DEFAULT_POLICY, "enabled_for_production": True}
        result = decide(
            {"query_text": "release review", "project_id": "DEVOBS"}, [], {},
            policy=policy, thresholds=THRESHOLDS,
        )
        self.assertEqual(result["decision"], "ABSTAIN")
        self.assertEqual(result["reason_codes"], ["INVALID_INPUT"])

    def test_invalid_scores_and_hashes_fail_closed(self):
        text = "release review"
        for score in (float("nan"), float("inf"), -1.0, True):
            result = decide(
                {"query_text": "release review", "project_id": "DEVOBS"},
                [candidate("chunk-a", text, score)], {"chunk-a": text},
                policy=DEFAULT_POLICY, thresholds=THRESHOLDS,
            )
            self.assertEqual(result["decision"], "ABSTAIN")
            self.assertIn("INVALID_RETRIEVAL_EVIDENCE", result["reason_codes"])
        invalid_hash = candidate("chunk-a", text, 22.0)
        invalid_hash["content_sha256"] = "0" * 64
        result = decide(
            {"query_text": "release review", "project_id": "DEVOBS"},
            [invalid_hash], {"chunk-a": text}, policy=DEFAULT_POLICY,
            thresholds=THRESHOLDS,
        )
        self.assertEqual(result["decision"], "ABSTAIN")
        self.assertIn("INVALID_RETRIEVAL_EVIDENCE", result["reason_codes"])

    def test_missing_malformed_and_label_bearing_inputs_fail_closed(self):
        malformed_queries = (
            None,
            {"query_text": "", "project_id": "DEVOBS"},
            {"query_text": "x" * 5000, "project_id": "DEVOBS"},
            {"query_text": "answer", "project_id": "DEVOBS", "expected_behavior": "RETURN_CITED_ANSWER"},
        )
        for query in malformed_queries:
            result = decide(query, [], {}, policy=DEFAULT_POLICY, thresholds=THRESHOLDS)
            self.assertEqual(result["decision"], "ABSTAIN")
            self.assertEqual(result["supporting_chunk_ids"], [])

    def test_decisions_are_deterministic_and_do_not_return_text(self):
        text = "The release review requires an explicit approval gate."
        args = (
            {"query_text": "release review approval gate", "project_id": "DEVOBS"},
            [candidate("chunk-a", text, 25.0)],
            {"chunk-a": text},
        )
        first = decide(*args, policy=DEFAULT_POLICY, thresholds=THRESHOLDS)
        second = decide(*args, policy=DEFAULT_POLICY, thresholds=THRESHOLDS)
        self.assertEqual(first, second)
        self.assertEqual(set(first), {"decision", "reason_codes", "supporting_chunk_ids", "evidence_signals", "policy_version"})
        self.assertNotIn(text, repr(first))
        self.assertEqual(DECISION_ORDER, ("ANSWER", "CLARIFY", "ABSTAIN"))


if __name__ == "__main__":
    unittest.main()
