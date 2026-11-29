"""Deterministic in-memory V2-shaped fixture; contains no repository dataset rows."""

from __future__ import annotations

import hashlib
import json
from typing import Any

from scripts import validate_independent_rag_dataset as dataset


def _json_bytes(value: Any) -> bytes:
    return json.dumps(
        value, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False,
    ).encode("utf-8")


def _project_scope(project_id: str) -> tuple[str, str]:
    if project_id == "DEVOBS":
        return "tenant-devobs-v2", "synthetic/devobs-evaluation-v2"
    return "tenant-cineforge-v2", "synthetic/cineforge-ai-evaluation-v2"


_ENGLISH_MARKERS = (
    "amber", "birch", "cobalt", "delta", "ember", "fable", "granite", "harbor",
    "indigo", "juniper", "keystone", "lantern", "marble", "nectar", "opal", "prairie",
    "quartz", "ribbon", "silver", "timber", "umber", "velvet", "willow", "xenon",
    "yonder", "zephyr", "anchor", "beacon", "cedar", "drift", "echo", "flint",
)
_ARABIC_MARKERS = (
    "قمر", "موج", "نهر", "شمس", "غيم", "نخل", "حجر", "ورد", "ليل", "فجر",
    "باب", "طيف", "نور", "بحر", "ريح", "صخر", "جسر", "نجم", "دفء", "ظل",
    "سهل", "وادي", "غصن", "مطر", "برق", "رمل", "زهر", "مرفأ", "حقل", "سحاب",
    "ورق", "طريق",
)


def build_synthetic_dataset() -> dict[str, Any]:
    """Return a complete synthetic fixture compatible with the V2 validator."""
    groups = [
        (project, language)
        for project in dataset.PROJECTS
        for language in dataset.LANGUAGES
    ]
    source_chunks: dict[str, list[dict[str, Any]]] = {}
    chunks: list[dict[str, Any]] = []
    chunks_by_scope_topic: dict[tuple[str, str, str, str], list[dict[str, Any]]] = {}

    for split in dataset.SPLITS:
        group_chunks: dict[tuple[str, str], list[dict[str, Any]]] = {group: [] for group in groups}
        for topic_index, topic in enumerate(dataset.CATEGORIES):
            extra_groups = {topic_index % 4, (topic_index + 1) % 4, (topic_index + 2) % 4}
            for group_index, (project, language) in enumerate(groups):
                count = 4 if group_index in extra_groups else 3
                scope_key = (split, project, language, topic)
                topic_chunks: list[dict[str, Any]] = []
                for local_index in range(count):
                    sequence = len(group_chunks[(project, language)])
                    source_id = (
                        f"fixture-source-{split}-{project.lower()}-{language}-{sequence % 4:02d}"
                    )
                    chunk_id = (
                        f"fixture-chunk-{split}-{project.lower()}-{language}-"
                        f"{topic}-{local_index:02d}"
                    )
                    entropy = hashlib.sha256(chunk_id.encode("utf-8")).digest()
                    vocabulary = _ARABIC_MARKERS if language == "ar" else _ENGLISH_MARKERS
                    marker_phrase = " ".join(vocabulary[value % len(vocabulary)] for value in entropy)
                    if language == "ar":
                        body = f"بيانات تركيبية مستقلة لموضوع {topic} {marker_phrase} معرّف {chunk_id}"
                    else:
                        body = f"Independent synthetic fixture for topic {topic}: {marker_phrase}; marker {chunk_id}"
                    label = "SYNTHETIC FIXTURE " if project == "CINEFORGE_AI" else "SYNTHETIC DEVOBS FIXTURE "
                    text = label + body
                    chunk = {
                        "chunk_id": chunk_id,
                        "project_id": project,
                        "synthetic_source_id": source_id,
                        "text": text,
                        "topic": topic,
                        "provenance": "SYNTHETIC; INDEPENDENTLY_AUTHORED; NO_EXTERNAL_CONTENT; NOT VERIFIED RUNTIME EVIDENCE",
                        "access_scope": (
                            "DEVOBS_SYNTHETIC_ONLY" if project == "DEVOBS"
                            else "CINEFORGE_AI_SYNTHETIC_ONLY"
                        ),
                        "split": split,
                        "language": language,
                        "content_sha256": hashlib.sha256(text.encode("utf-8")).hexdigest(),
                    }
                    chunks.append(chunk)
                    group_chunks[(project, language)].append(chunk)
                    topic_chunks.append(chunk)
                chunks_by_scope_topic[scope_key] = topic_chunks

        for project, language in groups:
            for slot in range(4):
                source_id = f"fixture-source-{split}-{project.lower()}-{language}-{slot:02d}"
                source_chunks[source_id] = [
                    chunk for chunk in group_chunks[(project, language)]
                    if chunk["synthetic_source_id"] == source_id
                ]

    queries: list[dict[str, Any]] = []
    for split in dataset.SPLITS:
        for category_index, category in enumerate(dataset.CATEGORIES):
            for index in range(10):
                project, language = groups[(category_index + index) % len(groups)]
                query_id = f"fixture-query-{split}-{category}-{index:02d}"
                if category == "unanswerable":
                    behavior = "ABSTAIN_NO_EVIDENCE"
                elif category == "project_isolation_access_control":
                    behavior = "ABSTAIN_PROJECT_SCOPE"
                elif category_index < 2 and index < 4:
                    behavior = "REQUEST_CLARIFICATION"
                else:
                    behavior = "RETURN_CITED_ANSWER"
                query_entropy = hashlib.sha256(query_id.encode("utf-8")).digest()
                vocabulary = _ARABIC_MARKERS if language == "ar" else _ENGLISH_MARKERS
                query_marker = " ".join(
                    vocabulary[value % len(vocabulary)] for value in query_entropy[:16]
                )
                if project == "CINEFORGE_AI":
                    question = (
                        f"SYNTHETIC CINEFORGE-AI fixture: {query_id} {query_marker} "
                        + (f"سؤال اصطناعي عن {category}" if language == "ar" else f"review {category}")
                    )
                elif language == "ar":
                    question = f"سؤال اصطناعي مستقل {query_id} {query_marker} حول {category} في Devobs"
                else:
                    question = f"Independent synthetic Devobs question {query_id} {query_marker} about {category}"

                relevant: list[str] = []
                challenge_project: str | None = None
                out_of_scope: list[str] = []
                if behavior == "RETURN_CITED_ANSWER":
                    choices = chunks_by_scope_topic[(split, project, language, category)]
                    relevant = [choices[index % len(choices)]["chunk_id"]]
                    answerability = "ANSWERABLE"
                    difficulty = "hard" if index % 3 == 0 else "medium"
                elif behavior == "REQUEST_CLARIFICATION":
                    answerability = "UNANSWERABLE"
                    difficulty = "ambiguous"
                elif behavior == "ABSTAIN_NO_EVIDENCE":
                    answerability = "UNANSWERABLE"
                    difficulty = "medium"
                else:
                    answerability = "UNANSWERABLE"
                    difficulty = "hard"
                    challenge_project = "CINEFORGE_AI" if project == "DEVOBS" else "DEVOBS"
                    choices = chunks_by_scope_topic[(split, challenge_project, language, category)]
                    out_of_scope = [choices[index % len(choices)]["chunk_id"]]

                queries.append({
                    "query_id": query_id,
                    "query_text": question,
                    "language": language,
                    "project_id": project,
                    "category": category,
                    "difficulty": difficulty,
                    "expected_relevant_chunk_ids": relevant,
                    "expected_answerability": answerability,
                    "expected_behavior": behavior,
                    "split": split,
                    "scope_challenge_project_id": challenge_project,
                    "out_of_scope_candidate_chunk_ids": out_of_scope,
                })

    sources: list[dict[str, Any]] = []
    for source_id, source_group in sorted(source_chunks.items()):
        project = source_group[0]["project_id"]
        split = source_group[0]["split"]
        tenant_id, repository_id = _project_scope(project)
        content_payload = b"".join(
            chunk["text"].encode("utf-8") + b"\n"
            for chunk in sorted(source_group, key=lambda item: item["chunk_id"])
        )
        policy = {
            "schema_version": 1,
            "source_id": source_id,
            "source_type": "synthetic_fixture",
            "source_version": "fixture-v1",
            "source_uri": f"fixture://{source_id}",
            "content_sha256": hashlib.sha256(content_payload).hexdigest(),
            "tenant_id": tenant_id,
            "repository_id": repository_id,
            "owner_id": "synthetic-owner-v2",
            "classification": "INTERNAL",
            "license_status": "NOT_APPLICABLE",
            "ingestion_authorized": True,
            "retention_policy": {"mode": "EPHEMERAL_TEST", "max_age_seconds": 3600},
            "deletion_policy": "DELETE_ON_COMPLETION",
            "provenance": {
                "recorded_at": "2026-11-27T00:00:00Z",
                "recorded_by": "synthetic-reviewer-v2",
                "approval_reference": "synthetic-approval-v2",
            },
            "approval_status": "APPROVED",
        }
        sources.append({
            "synthetic_source_id": source_id,
            "project_id": project,
            "split": split,
            "policy": policy,
        })

    corpus_bytes = b"".join(_json_bytes(row) + b"\n" for row in chunks)
    query_bytes = b"".join(_json_bytes(row) + b"\n" for row in queries)
    metric_contract, _schema = dataset.load_reference_metric_contract()
    criteria = metric_contract["proposed_acceptance"]["criteria"]
    feasibility: dict[str, Any] = {
        split: dataset.compute_metric_feasibility(
            [query for query in queries if query["split"] == split], criteria,
        )
        for split in dataset.SPLITS
    }
    feasibility["by_project"] = {
        project: {
            split: dataset.compute_metric_feasibility(
                [query for query in queries
                 if query["project_id"] == project and query["split"] == split], criteria,
            )
            for split in dataset.SPLITS
        }
        for project in dataset.PROJECTS
    }
    contract_bytes = dataset._read_regular_file(
        dataset.METRIC_CONTRACT_PATH, dataset.MAX_CONTRACT_BYTES, "metric_contract_unavailable",
    )
    query_counts = dataset._expected_counts(queries, {
        "by_split": ("split", dataset.SPLITS, 80),
        "by_language": ("language", dataset.LANGUAGES, 80),
        "by_project": ("project_id", dataset.PROJECTS, 80),
        "by_category": ("category", dataset.CATEGORIES, 20),
    })
    chunk_counts = dataset._expected_counts(chunks, {
        "by_split": ("split", dataset.SPLITS, 120),
        "by_language": ("language", dataset.LANGUAGES, 120),
        "by_project": ("project_id", dataset.PROJECTS, 120),
        "by_topic": ("topic", dataset.CATEGORIES, 30),
    })
    manifest: dict[str, Any] = {
        "schema_version": 1,
        "dataset_id": dataset.DATASET_ID,
        "dataset_revision": dataset.DATASET_REVISION,
        "description": "Complete in-memory synthetic fixture for offline validator coverage.",
        "acceptance_status": "PENDING_HUMAN_REVIEW",
        "synthetic_only": True,
        "external_content_included": False,
        "external_ingestion_permission": "DENIED",
        "copyrighted_content_included": False,
        "embeddings_included": False,
        "paid_api_calls_made": False,
        "retrieval_evaluation_performed": False,
        "sealed_split_tuning_performed": False,
        "project_ids": list(dataset.PROJECTS),
        "splits": list(dataset.SPLITS),
        "categories": list(dataset.CATEGORIES),
        "sources": sources,
        "files": [
            {"kind": "corpus", "path": "synthetic_corpus.jsonl", "record_count": len(chunks),
             "sha256": hashlib.sha256(corpus_bytes).hexdigest()},
            {"kind": "queries", "path": "synthetic_queries.jsonl", "record_count": len(queries),
             "sha256": hashlib.sha256(query_bytes).hexdigest()},
        ],
        "query_counts": query_counts,
        "chunk_counts": chunk_counts,
        "dataset_sha256": dataset.fingerprint_dataset(corpus_bytes, query_bytes),
        "split_policy": {
            "development": "Development labels and chunks are separate from sealed evaluation records.",
            "sealed_evaluation": "Sealed evaluation data is retained for future separately approved evaluation; no retrieval was executed for v2.",
            "cross_split_references_allowed": False,
        },
        "metric_contract": {
            "contract_version": metric_contract["contract_version"],
            "approval_status": "PENDING_HUMAN_REVIEW",
            "active": False,
            "source_contract_sha256": hashlib.sha256(contract_bytes).hexdigest(),
            "acceptance_criteria": criteria,
            "feasibility": feasibility,
        },
    }
    manifest_bytes = _json_bytes(manifest)
    validation = dataset.validate_dataset_bytes(corpus_bytes, query_bytes, manifest_bytes)
    return {
        "manifest": manifest,
        "manifest_bytes": manifest_bytes,
        "corpus": chunks,
        "corpus_bytes": corpus_bytes,
        "queries": queries,
        "query_bytes": query_bytes,
        "validation": validation,
    }
