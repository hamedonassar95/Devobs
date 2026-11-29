"""Synthetic V1-shaped RAG data for offline validator/evaluator tests.

This fixture is independently generated in memory. It never reads the frozen
V1 corpus, query records, or report.
"""

from __future__ import annotations

import hashlib
import json

from scripts import validate_synthetic_evaluation as validator


def build_synthetic_v1_dataset() -> tuple[bytes, bytes, bytes]:
    categories = validator.CATEGORIES
    topics = validator.CHUNK_TOPICS
    sources = []
    source_by_project: dict[str, list[str]] = {project: [] for project in validator.PROJECTS}
    for project in validator.PROJECTS:
        prefix = "devobs" if project == "DEVOBS" else "cineforge"
        for index in range(5):
            source_id = f"synthetic-{prefix}-source-{index:02d}"
            source_by_project[project].append(source_id)
            sources.append({
                "synthetic_source_id": source_id,
                "project_id": project,
                "provenance": {
                    "synthetic": True,
                    "authorship": "INDEPENDENTLY_AUTHORED",
                    "origin": "CREATED_FOR_DEVOBS_RAG_EVALUATION",
                    "external_content_included": False,
                    "domain": "offline unit-test fixture",
                },
            })
    sources.sort(key=lambda item: item["synthetic_source_id"])

    chunks: list[dict[str, object]] = []

    def add_chunks(project: str, topic: str, split: str, count: int) -> None:
        for local_index in range(count):
            index = sum(1 for item in chunks if item["project_id"] == project)
            chunk_id = f"chunk-{project.lower()}-{topic}-{split}-{local_index:02d}"
            prefix = ("SYNTHETIC NOTE: " if project == "DEVOBS"
                      else "SYNTHETIC SCENARIO (NOT PRODUCT EVIDENCE): ")
            text = f"{prefix}{topic.replace('_', ' ')} fixture detail {project.lower()} {split} {index:03d} {local_index:03d}"
            chunks.append({
                "chunk_id": chunk_id,
                "project_id": project,
                "synthetic_source_id": source_by_project[project][local_index % 5],
                "text": text,
                "topic": topic,
                "provenance": {
                    "synthetic": True,
                    "authorship": "INDEPENDENTLY_AUTHORED",
                    "origin": "CREATED_FOR_DEVOBS_RAG_EVALUATION",
                    "split": split,
                    "contains_external_content": False,
                },
                "access_scope": f"{project}_ONLY",
                "split": split,
                "content_sha256": hashlib.sha256(text.encode("utf-8")).hexdigest(),
            })

    # Preserve the documented 50/94 Devobs and 18/30 CineForge partition sizes.
    for topic in ("devops_ci_cd", "infrastructure_reliability", "ai_agent_orchestration",
                  "knowledge_retrieval", "mlops_llmops"):
        add_chunks("DEVOBS", topic, "development", 8)
        add_chunks("DEVOBS", topic, "evaluation", 14)
    add_chunks("CINEFORGE_AI", "synthetic_cinematic_workflows", "development", 10)
    add_chunks("CINEFORGE_AI", "synthetic_cinematic_workflows", "evaluation", 14)
    add_chunks("DEVOBS", "project_scope_scenario", "development", 5)
    add_chunks("DEVOBS", "project_scope_scenario", "evaluation", 13)
    add_chunks("CINEFORGE_AI", "project_scope_scenario", "development", 4)
    add_chunks("CINEFORGE_AI", "project_scope_scenario", "evaluation", 8)
    add_chunks("DEVOBS", "unanswerable_decoy", "development", 5)
    add_chunks("DEVOBS", "unanswerable_decoy", "evaluation", 11)
    add_chunks("CINEFORGE_AI", "unanswerable_decoy", "development", 4)
    add_chunks("CINEFORGE_AI", "unanswerable_decoy", "evaluation", 8)

    by_scope_topic: dict[tuple[str, str, str], list[dict[str, object]]] = {}
    for chunk in chunks:
        key = (str(chunk["project_id"]), str(chunk["topic"]), str(chunk["split"]))
        by_scope_topic.setdefault(key, []).append(chunk)
    by_project_split: dict[tuple[str, str], list[dict[str, object]]] = {}
    for chunk in chunks:
        key = (str(chunk["project_id"]), str(chunk["split"]))
        by_project_split.setdefault(key, []).append(chunk)

    queries: list[dict[str, object]] = []
    answerable_categories = (*categories[:5], "synthetic_cinematic_workflows")
    for category in categories:
        for index in range(16):
            if category in answerable_categories:
                project = "CINEFORGE_AI" if category == "synthetic_cinematic_workflows" else "DEVOBS"
                split = "development" if index < 4 else "evaluation"
            else:
                project = "DEVOBS" if index < 8 else "CINEFORGE_AI"
                within_project = index if index < 8 else index - 8
                split = "development" if within_project < 3 else "evaluation"
            query_id = f"query-{category}-{project.lower()}-{index:02d}"
            text_prefix = ("SYNTHETIC SCENARIO (NOT PRODUCT EVIDENCE): "
                           if project == "CINEFORGE_AI" else "SYNTHETIC NOTE: ")
            query: dict[str, object] = {
                "query_id": query_id,
                "query_text": f"{text_prefix}test question {category.replace('_', ' ')} {project.lower()} {index:02d}",
                "language": "en" if index % 2 == 0 else "ar",
                "project_id": project,
                "category": category,
                "difficulty": ("EASY", "MEDIUM", "HARD")[index % 3],
                "expected_relevant_chunk_ids": [],
                "expected_answerability": "UNANSWERABLE",
                "expected_behavior": "ABSTAIN_NO_EVIDENCE",
                "split": split,
                "scope_challenge_project_id": None,
                "out_of_scope_candidate_chunk_ids": [],
            }
            if category in answerable_categories:
                candidates = by_scope_topic.get((project, category, split), [])
                if not candidates:
                    raise AssertionError("synthetic fixture lacks an in-scope candidate")
                query["expected_relevant_chunk_ids"] = [candidates[index % len(candidates)]["chunk_id"]]
                query["expected_answerability"] = "ANSWERABLE"
                query["expected_behavior"] = "RETURN_CITED_ANSWER"
            elif category == "project_isolation_access_control":
                challenge = "CINEFORGE_AI" if project == "DEVOBS" else "DEVOBS"
                candidates = by_project_split.get((challenge, split), [])
                if not candidates:
                    raise AssertionError("synthetic fixture lacks an out-of-scope candidate")
                query["expected_behavior"] = "ABSTAIN_PROJECT_SCOPE"
                query["scope_challenge_project_id"] = challenge
                query["out_of_scope_candidate_chunk_ids"] = [candidates[index % len(candidates)]["chunk_id"]]
            queries.append(query)

    queries.sort(key=lambda item: str(item["query_id"]))
    chunks.sort(key=lambda item: str(item["chunk_id"]))
    corpus_bytes = _jsonl(chunks)
    query_bytes = _jsonl(queries)
    query_counts, chunk_counts = validator._expected_counts(queries, chunks)
    files = [
        {"kind": "corpus", "path": "synthetic_corpus.jsonl", "record_count": len(chunks),
         "sha256": hashlib.sha256(corpus_bytes).hexdigest()},
        {"kind": "queries", "path": "synthetic_queries.jsonl", "record_count": len(queries),
         "sha256": hashlib.sha256(query_bytes).hexdigest()},
    ]
    manifest: dict[str, object] = {
        "schema_version": 1,
        "dataset_id": "devobs-synthetic-rag-evaluation",
        "dataset_revision": "2026-11-28-v1",
        "description": "Independent synthetic fixture for offline unit tests.",
        "synthetic_only": True,
        "external_content_included": False,
        "external_ingestion_permission": "DENIED",
        "copyrighted_content_included": False,
        "embeddings_included": False,
        "paid_api_calls_made": False,
        "project_ids": list(validator.PROJECTS),
        "categories": list(categories),
        "sources": sources,
        "files": files,
        "query_counts": query_counts,
        "chunk_counts": chunk_counts,
        "dataset_sha256": validator._dataset_digest(corpus_bytes, query_bytes),
        "split_policy": {
            "development": "Separate synthetic prompts and chunks used for development.",
            "evaluation": "Held-out synthetic prompts and chunks; no development prompt/content duplicates.",
            "cross_split_references_allowed": False,
        },
        "metric_contract": {"status": "PROPOSED_NOT_MEASURED", "metrics": list(validator.METRIC_CONTRACT)},
    }
    manifest_bytes = json.dumps(manifest, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode("utf-8")
    return corpus_bytes, query_bytes, manifest_bytes


def _jsonl(records: list[dict[str, object]]) -> bytes:
    return b"".join(
        json.dumps(record, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode("utf-8") + b"\n"
        for record in records
    )
