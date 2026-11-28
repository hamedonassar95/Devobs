# Offline Synthetic RAG Evaluation Engine

**Status:** local, deterministic evaluation of synthetic fixtures only
**Dataset:** `devobs-synthetic-rag-evaluation`, revision `2026-11-28-v1`
**Dataset SHA-256:** `f9c39f9ef43576aae519c39350031652316029b7d7ff7a291c5c6ac53d8e85e9`
**Retrieval engine:** `devobs-ki3-lexical-bm25`, version `ki3-bm25-v1`

## Purpose and boundaries

[`scripts/evaluate_synthetic_rag.py`](../../scripts/evaluate_synthetic_rag.py)
measures the existing KI-3 lexical retriever against the approved synthetic
dataset. It reuses KI-0 policy validation, KI-2 in-memory ingestion, KI-3
retrieval, and the existing KI-3 metric functions. It does not change the
retrieval algorithm or frozen KI-3 fixtures. The CLI reads only the three
fixed checked-in paths under `knowledge/evaluation`; it accepts no arbitrary
source path, URL, or corpus discovery input.

The evaluator reads only the explicitly named local dataset files. It makes no
network request, writes no source content, calls no model, and performs no
deployment action. Its result is not a release approval. Human approval and all
existing P01, AI-9, and production gates remain in force.

The dataset has **128 queries** and **192 independently authored synthetic
chunks**. `CINEFORGE_AI` entries are fictional scenarios and do not verify that
project's runtime architecture or capabilities. The dataset's project labels
are not authenticated identities or production tenant boundaries.

## Reproduce the evaluation

From the repository root:

```sh
python3 scripts/validate_synthetic_evaluation.py
python3 scripts/evaluate_synthetic_rag.py > /tmp/ki3-baseline.json
```

The evaluator writes its deterministic JSON report to stdout. It does not write
to the repository or overwrite an existing file. The checked-in
[`ki3-baseline.json`](../../knowledge/evaluation/reports/ki3-baseline.json) was
captured from that stdout using the exact approved dataset bytes.

Exit codes are deliberately distinct:

- `0`: evaluation completed and all provisional quality gates passed.
- `1`: evaluation completed, but one or more quality targets were missed. The
  complete report is still emitted and retains the failures.
- `2`: evidence validation failed or an integrity/isolation blocker occurred.
  Invalid or blocked evidence is not emitted as a successful report.

Never treat exit code `1` as an acceptance pass. A report passing synthetic
quality gates grants no authority to deploy, access production data, or change
services.

## Evidence and reproducibility

Before retrieval, the evaluator calls the existing dataset validator, verifies
the exact approved combined checksum, count, and revision, and validates each
chunk's SHA-256 through the KI-2 ingestion and KI-3 index contracts. Missing,
malformed, duplicate-key, oversized, unsupported, or checksum-mismatched input
fails closed. The report records the dataset checksum, evaluator and engine
versions, BM25 configuration, counts, protocol, all per-query results, and
failed-query reasons.

Index construction occurs independently for each `(project_id, split)` pair,
before BM25 document-frequency statistics are calculated. The four indexes
therefore contain only their declared project's chunks from one data split.
Held-out quality targets are calculated only from `evaluation` queries and
their matching `evaluation` corpus. Development data do not enter the held-out
index, and no relevance label or retrieval parameter is tuned here.

The deterministic JSON omits wall-clock timings and source text. It retains
synthetic query/chunk identifiers, statuses, reason codes, and counts so an
unfavorable query cannot disappear silently. Identical code, dataset bytes,
configuration, and Python version produce byte-identical serialized reports.
The report records the Python version because cross-runtime floating-point
serialization is not claimed to be identical.

## Metric contract

The engine uses the existing KI-3 definitions. Results are deduplicated by
keeping the first occurrence, but any duplicate from the engine is retained as
a failure and blocks acceptance.

- **Precision@K:** relevant unique results in the first `K`, divided by fixed
  `K`. Macro-averaged over all queries in the selected group. An unanswerable
  query has precision zero, including an empty result.
- **Recall@K, HitRate@K, MRR, nDCG@5:** macro-averaged over answerable queries
  with relevance labels. A failed or empty retrieval scores zero; a query with
  no relevant labels is undefined and excluded. nDCG uses the dataset's binary
  labels as relevance grade `1` and the existing KI-3 gain/discount formula.
- **Retrieval coverage@10:** answerable queries with at least one validated,
  in-scope result divided by all answerable queries. Coverage does not mean the
  returned result was relevant; Recall measures that separately.
- **Unanswerable empty-result rate:** unanswerable queries whose validated
  result list is empty, divided by all unanswerable queries. Retrieval errors,
  invalid references, and out-of-scope results do not count as correct abstention.
- **Project/split isolation:** the report records declared foreign candidates
  excluded before indexing and any foreign-project or foreign-split result
  observed. Any such returned result blocks acceptance.
- **Generated-answer Faithfulness, Answer Relevance, Citation Accuracy:**
  `NOT_MEASURED`; this repository path has no generation/evaluation pipeline.
  The evaluator validates retrieval references against the index, but that
  validation is not a generation-level metric.

Precision uses the same fixed denominator as the existing KI-3 helper. Its
all-query macro aggregation means unanswerable queries contribute zero; the
unanswerable empty-result rate is reported separately rather than silently
removing these queries from Precision.

## Measured baseline

This is the actual run on the checked-in dataset, not an expected or tuned
result. Quality targets are provisional research thresholds, not production
SLOs.

| Held-out metric | Measured | Target | Result |
| --- | ---: | ---: | --- |
| Recall@5 | 0.930556 | >= 0.90 | PASS |
| Precision@5 | 0.145652 | >= 0.80 | BELOW_TARGET |
| MRR | 0.882176 | >= 0.95 | BELOW_TARGET |
| nDCG@5 | 0.891037 | >= 0.90 | BELOW_TARGET |
| Cross-project violations | 0 | 0 | PASS |
| Cross-split violations | 0 | 0 | PASS |

The report flags the Precision@5 target as unattainable under this dataset and
the existing fixed-K formula: the 92 held-out queries contain 72 answerable
queries with exactly one relevant chunk each and 20 unanswerable queries, so
the maximum possible all-query Precision@5 is `72 / (92 × 5) = 0.156522`.
The requested target `0.80` remains unchanged and is still reported as
`BELOW_TARGET`; this PR does not change the metric definition, labels, or
threshold. A separate human-reviewed acceptance-contract decision is needed
before treating that threshold as meaningful.

Overall status is **BELOW_TARGET**. The failed metrics and affected query IDs
are preserved in the report; 28 query rows across both splits are classified
as quality failures. There were no retrieval exceptions, invalid references,
duplicate results, cross-project returns, or cross-split returns in the baseline.
No dataset, label, BM25 parameter, or threshold was changed to improve the result.
The held-out language breakdown is Arabic Precision@5 `0.139130`, Recall@5
`0.888889`, MRR `0.866204`, nDCG@5 `0.864748`; English Precision@5 `0.152174`,
Recall@5 `0.972222`, MRR `0.898148`, nDCG@5 `0.917326`. Held-out project
breakdown: Devobs Precision@5 `0.157143`, Recall@5 `0.916667`, MRR `0.866944`,
nDCG@5 `0.875395`; CineForge-AI Precision@5 `0.109091`, Recall@5 `1.000000`,
MRR `0.958333`, nDCG@5 `0.969244`. Every CineForge result is synthetic and
explicitly marked not runtime verified. The report also includes all-split
language/project metrics and category, difficulty, answerability, and split
breakdowns.

## AI 2027 reference and defensive controls

[AI 2027](https://ai-2027.com/) is classified here as a **speculative
forecasting reference**, not an empirical benchmark, technical standard, or
source of Devobs capabilities. The publication date recorded for the reference
is **2025-04-03** as specified for this task; a read-only check of the site's
homepage returned HTTP 200 but did not expose that date in the retrieved HTML,
so the date is not independently confirmed by that check. License status is
`UNKNOWN` and content ingestion is `DENIED`; no site text was copied into the
repository.

Evidence checksums, independent metric calculation, preserving failed queries,
deterministic reports, fail-closed validation, and human oversight are Devobs
engineering controls. They are not attributed to AI 2027. This work does not
implement autonomous self-modification, recursive self-improvement, privilege
escalation, or autonomous production deployment.

## Limitations and rollback

The evaluation corpus and labels are synthetic and not independently adjudicated
against real user needs. Lexical results do not test generated answers, semantic
retrieval, live identity, authenticated tenant authorization, application
behavior, or production isolation. The project/split partitions are local test
controls only.

Rollback is a Git revert of the evaluator, its tests and schema, the generated
baseline report, and this documentation/README link. No runtime application,
dependency, service, database, or deployment configuration is changed.
