# Synthetic RAG evaluation dataset

**Dataset ID:** `devobs-synthetic-rag-evaluation`
**Revision:** `2026-11-28-v1`
**Dataset SHA-256:** `f9c39f9ef43576aae519c39350031652316029b7d7ff7a291c5c6ac53d8e85e9`
**Evidence base:** `8b3c2e0197739990eaf6c38f3343da37a1d04940`
**Status:** deterministic synthetic dataset and structural validator; retrieval metrics are proposed and **not measured**.

## Purpose and safety boundary

This dataset is a separate, offline input asset for future retrieval evaluation. It does not change or replace KI-3's retrieval engine, evaluator, fixtures, relevance labels, or frozen baseline. It does not ingest external documents, call embedding or AI APIs, access production integrations, or prove authenticated project isolation.

Every chunk and source is explicitly marked independently authored and synthetic. CineForge examples begin with `SYNTHETIC SCENARIO (NOT PRODUCT EVIDENCE):`; they describe fictional storyboard exercises, not verified CineForge-AI architecture or runtime capabilities. Devobs examples are also synthetic notes, not claims about deployed behavior. The manifest keeps `external_ingestion_permission` at `DENIED`; it records no copyrighted text, embeddings, or paid API calls.

`project_id`, `access_scope`, and the candidate references are fixture labels only. They are not user identity, authorization, database RLS, or runtime tenant isolation. A validator PASS means that local structure and declared references are consistent; it does not authenticate a source or enforce access control.

## Files and dataset dimensions

| File | Contents |
| --- | --- |
| [`synthetic_corpus.jsonl`](../../knowledge/evaluation/synthetic_corpus.jsonl) | 192 synthetic chunks |
| [`synthetic_queries.jsonl`](../../knowledge/evaluation/synthetic_queries.jsonl) | 128 synthetic queries with development/evaluation split labels |
| [`dataset_manifest.json`](../../knowledge/evaluation/dataset_manifest.json) | Counts, source/provenance declarations, split policy, metrics contract, and content hashes |
| [`dataset_manifest.schema.json`](../../knowledge/evaluation/dataset_manifest.schema.json) | JSON Schema Draft 2020-12 contract for the manifest |
| [`validate_synthetic_evaluation.py`](../../scripts/validate_synthetic_evaluation.py) | Offline, standard-library validator |
| [`test_synthetic_evaluation.py`](../../tests/test_synthetic_evaluation.py) | Synthetic validation regression tests |

There are 16 queries in each of the eight categories: DevOps/CI/CD, infrastructure/reliability, agent orchestration, knowledge retrieval, MLOps/LLMOps, fictional cinematic workflows, unanswerable questions, and project-isolation/access-control cases. Query language is balanced: 64 English and 64 Arabic. Query project labels are 96 `DEVOBS` and 32 `CINEFORGE_AI`.

The query split contains 36 development queries and 92 held-out evaluation queries. The corpus contains 68 development chunks and 124 evaluation chunks, split across 144 `DEVOBS` and 48 `CINEFORGE_AI` chunks. Category and partition totals are repeated in the manifest and recalculated by the validator.

## Record contracts

Each corpus JSONL line contains `chunk_id`, `project_id`, `synthetic_source_id`, `text`, `topic`, `provenance`, and `access_scope`; `split` and `content_sha256` are also required. Each query JSONL line contains `query_id`, `query_text`, `language`, `project_id`, `category`, `difficulty`, `expected_relevant_chunk_ids`, `expected_answerability`, and `expected_behavior`; `split`, `scope_challenge_project_id`, and `out_of_scope_candidate_chunk_ids` make holdout and isolation cases explicit.

The manifest supplies the allowed synthetic source IDs, each source's single project scope, independently-authored provenance, per-file record counts and SHA-256, split/category/project/language totals, and a combined dataset SHA-256. JSONL is canonical UTF-8: one compact JSON object per line, sorted keys, no blank lines, and a final newline. The combined digest is calculated in fixed order:

```text
SHA256(
  "synthetic_corpus.jsonl" + NUL + exact_corpus_bytes + NUL +
  "synthetic_queries.jsonl" + NUL + exact_query_bytes + NUL
)
```

Per-file hashes cover exact bytes, including line endings. Chunk content hashes cover UTF-8 text bytes. These hashes detect accidental changes; they do not establish authenticity or legal provenance.

## Split, relevance, and isolation rules

- Every normalized query is unique across both splits. Normalization is used only for duplicate detection and does not change stored text.
- Chunk content cannot be duplicated across either split. Every relevance and out-of-scope candidate reference must resolve within the query's own split.
- Answerable queries have one or more relevant chunks, use `RETURN_CITED_ANSWER`, and may reference only chunks in the same project and topic.
- Unanswerable queries have no relevant chunk and use `ABSTAIN_NO_EVIDENCE`.
- Project-isolation challenges have no relevant chunk and use `ABSTAIN_PROJECT_SCOPE`. They name an opposite-project candidate that exists in the same split; the validator ensures it never appears as a relevant answer.
- Every chunk's source must exist in the manifest and declare the same project. `access_scope` must agree with its project ID.
- All source and chunk provenance must declare synthetic, independently authored content with no external content. CineForge chunks require the explicit synthetic/not-product-evidence prefix.

The project-isolation cases are structural negative fixtures. They do not execute the retrieval engine, test user authentication, or demonstrate production denial.

## Validation

From the repository root:

```sh
python3 scripts/validate_synthetic_evaluation.py
python3 -m unittest tests.test_synthetic_evaluation -v
```

The validator rejects malformed or duplicate-key JSON, non-UTF-8 input, excessive size/depth/record counts, missing metadata, duplicate IDs or normalized content, invalid source/relevance references, project or split leakage, inconsistent answerability, non-synthetic provenance, and checksum/count mismatches. It prints only a deterministic content-free summary or a stable error code and exits nonzero on invalid input. It makes no network calls and writes no dataset content.

## Future evaluation contract — not executed here

A later evaluator may report:

- **Recall@1/3/5** and **Precision@1/3/5**, following the existing KI-3 definitions in [`knowledge_retrieval_metrics.py`](../../scripts/knowledge_retrieval_metrics.py). Report no-gold-relevance queries separately.
- **MRR** for the first relevant result and **nDCG@5** for the graded relevance labels, reusing the existing deterministic metric implementation.
- **Citation accuracy** by resolving each returned chunk reference, project, split, and content digest against this dataset before any separately reviewed support judgment.
- **Unanswerable-query handling** as the fraction of unanswerable queries that correctly return no answer and no citation.
- **Cross-project isolation violations** as the count and rate of returned chunks whose `project_id` differs from the query's project; the proposed acceptable count is zero for this synthetic contract.

Before scoring, that work must define duplicate-result handling, empty-result semantics, relevance grading, aggregation, and thresholds. The development split must not tune held-out evaluation labels. Metrics are not calculated by this PR; no retrieval-quality result or improvement is claimed.

The dataset is authored and labeled synthetically for contract testing, not independently adjudicated by blinded evaluators. Synthetic relevance labels do not represent user queries or establish real-world retrieval quality. KI-3's measured retrieval baseline is preserved separately; this dataset introduces no new measured baseline.

## Baseline preservation and rollback

KI-3's existing `tests/fixtures/knowledge/retrieval-corpus.json`, `retrieval-queries.json`, `retrieval-relevance.json`, development-query fixture, evaluator, and recorded `ki3-synthetic-v1` hash are unchanged. The previous KI-3 fixture hash remains `a7269c6b45f2e146c7bb38cb29a07d8e08f736921d64071957b0e9ee99a1fcc0` as documented in [the frozen evaluation report](../knowledge-intelligence/RETRIEVAL_EVALUATION.md).

Rollback is a revert of the new manifest, JSONL files, schema, validator, tests, documentation, and README link. No application runtime, dependency, database, cloud resource, or deployment configuration is changed.
