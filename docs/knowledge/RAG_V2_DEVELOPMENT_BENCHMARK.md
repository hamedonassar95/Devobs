# Independent RAG V2 development benchmark

## Status and scope

This report records an offline, deterministic diagnostic of the development
partition in the independent V2 synthetic dataset. The implementation reuses
the existing KI-3 BM25 retriever and the versioned metric contract; it adds no
retrieval algorithm, external dependency, model call, or runtime API. The V2
dataset and metric contract remain `PENDING_HUMAN_REVIEW`; the proposed
thresholds remain inactive. A successful diagnostic does not approve the
dataset, authorize deployment, or establish production readiness.

The source base is `c4644b44abb3ba36af8293536511174470b4ad9a`, the verified
merge commit for PR #799. The source dataset is pinned to SHA-256
`9e07e8aaaba18d1b1157e76d460e6707acdcea0f3d8b6d8283bafcd21757643e`. The
benchmark validates the entire committed bundle and its fingerprint before
measurement, but sends only 80 development queries and 120 development chunks
to retrieval. It constructs separate 60-chunk indexes for `DEVOBS` and
`CINEFORGE_AI`, so the other project's records cannot affect BM25 statistics.
Sealed records are not passed to an index, scored, tuned against, or included in
the report's breakdowns or query records.

V1 integrity was checked as bytes and remains unchanged:

- V1 dataset: `f9c39f9ef43576aae519c39350031652316029b7d7ff7a291c5c6ac53d8e85e9`
- Historical V1 report: `a66c1cbbf113e3e0671de707995be6dc8fa730201dabb8ebbedff0795c0ff7c6`

## Method

Each development project is adapted through KI-3's existing synthetic KI-2
fixture adapter and indexed with the existing `build_index` implementation.
The benchmark uses BM25 `k1=1.2`, `b=0.75`, `top_k=10`, and reports at
`K={1,3,5,10}`. Relevance labels are unchanged. The supplied KI-3 helpers
calculate ranking metrics and contract-defined macro/oracle normalized
Precision@5. Per-query evidence includes IDs and numeric metrics only; source
and query text are omitted.

Metric denominators follow the contract and are repeated in the JSON report:

- Precision@K uses all 80 development queries and a fixed K denominator.
  Unanswerable queries contribute zero relevant hits.
- Recall@K, Hit Rate@K, MRR, and nDCG@5 use only answerable queries with valid
  labels. Unanswerable-only breakdowns are `NOT_APPLICABLE` for these metrics.
- NormalizedPrecision@5 is the contract's macro fixed-K hit total divided by
  the label-derived oracle fixed-K hit total. It is `null` when the oracle
  denominator is zero. NormalizedPrecision at K=1, 3, and 10 is not defined by
  the approved metric contract and is reported as unavailable.
- Retrieval coverage uses all queries; answerable and relevant-retrieval
  coverage are reported separately.

BM25 returns candidates and does not implement an answerability classifier or
an abstention decision. The report therefore separates the 20 queries whose
expected behavior requires abstention from the eight queries that require
clarification. Retrieved candidates for those cases remain visible as IDs and
are not represented as answers.

## Measured development results

| Metric | Overall measured result | Denominator |
| --- | ---: | ---: |
| Precision@1 | 0.650000 | 80 queries × 1 |
| Precision@3 | 0.216667 | 80 queries × 3 |
| Precision@5 | 0.130000 | 80 queries × 5 |
| Precision@10 | 0.065000 | 80 queries × 10 |
| Recall@1, @3, @5, @10 | 1.000000 each | 52 answerable queries |
| Hit Rate@1, @3, @5, @10 | 1.000000 each | 52 answerable queries |
| MRR | 1.000000 | 52 answerable queries |
| nDCG@5 | 1.000000 | 52 answerable queries |
| NormalizedPrecision@5 | 1.000000 | Oracle macro precision 0.130000 |
| Retrieval coverage | 1.000000 (80/80) | 80 queries |
| Answerable retrieval coverage | 1.000000 (52/52) | 52 queries |
| Relevant retrieval coverage | 1.000000 (52/52) | 52 queries |
| Cross-project leakage | 0 | Returned development IDs |
| Cross-split leakage | 0 | Returned development IDs |

Both Arabic and English contain 40 queries (26 answerable each); each has
Precision@5 `0.130000`, Recall@5 `1.000000`, MRR `1.000000`, and nDCG@5
`1.000000`. `DEVOBS` has 40 queries, 27 answerable, Precision@5 `0.135000`;
`CINEFORGE_AI` has 40 queries, 25 answerable, Precision@5 `0.125000`. The
CineForge rows are synthetic fixtures and do not establish that those
capabilities exist in CineForge's application.

The report has per-query values and complete breakdowns by language, project,
category, difficulty, and answerability. Its report-level fingerprint is
`440ef79ab98c82fc275c02ed0d83d75fc7437e5a95ce53df821ea7577ca123c8`, defined
as SHA-256 of canonical JSON excluding the `report_sha256` field. The exact
generated file SHA-256 is
`979d2bbf2ec50a3fa0c4988c25d053363efd432b020b8b2f5f7bfe9852a09f38`.

## Diagnostic thresholds and findings

The metric contract version is `devobs-rag-metrics-v2.0.0`, its status is
`PENDING_HUMAN_REVIEW`, and `active=false`. The report compares Recall@5,
NormalizedPrecision@5, MRR, nDCG@5, and isolation counts with the contract's
provisional values. The diagnostic comparison is
`MEETS_PROVISIONAL_TARGETS_NOT_APPROVED`; this is not a quality approval or
gate transition. Metric feasibility bounds are copied only for development
and its project subsets from the validated dataset manifest.

**Observed limitation:** all 20 development queries marked to abstain returned
lexical candidate chunks (false-positive query rate `1.0` for the
abstention-required group). All eight clarification queries also returned
candidates. This is not hidden by the strong answerable-query ranking metrics:
the KI-3 retriever has no abstention or answerability layer. The metric
contract does not define an abstention threshold, so this is reported as an
explicit finding rather than retrofitted into an acceptance criterion.

Generation-dependent Faithfulness, Answer Relevance, and answer citation
accuracy are `NOT_MEASURED`; no generation pipeline was run. The source
reference accuracy in the report validates KI-3 result citations against its
in-memory index only. It is not generated-answer citation accuracy.

## Reproduction

From the repository root, using the existing Python runtime and no added
packages:

```sh
python3 scripts/validate_independent_rag_dataset.py
python3 scripts/evaluate_independent_rag_v2.py
python3 -m unittest tests.test_independent_rag_v2_benchmark -v
```

To create the fixed report file, the output path must not already exist:

```sh
python3 scripts/evaluate_independent_rag_v2.py --write-report
```

Replacing it requires explicit `--overwrite`. The report has no execution
timestamp or volatile timing values, and serializes with sorted keys, UTF-8,
compact separators, and finite JSON numbers only. Repeated evaluation on the
same data, source revision, Python environment, and configuration produces the
same report bytes.

## Security boundaries and rollback

Only synthetic repository fixtures are used. No secret or environment value
is read, no external model inference or API call occurs, and no database,
Render, cloud, or deployment resource is accessed. The evaluator does not
read or change `DEVOBS_AI_BUDGET_APPROVED`; it makes no inference call. P01 and
AI-9 remain `BLOCKED`, and the Codex runtime gate remains `OPEN`.

The benchmark proves only that this offline code filtered and ranked these
synthetic development fixtures under the declared project labels. It does not
authenticate tenants, prove runtime authorization, validate real project
content, or measure production retrieval quality. To roll back, revert this
feature branch's benchmark script, test, report, and documentation changes;
the frozen V1/V2 datasets, metric contract, and existing KI-3 retrieval code do
not require migration or cleanup.
