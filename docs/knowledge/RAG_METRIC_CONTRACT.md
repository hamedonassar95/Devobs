# Versioned RAG metric contract and feasibility checks

**Contract:** `devobs-rag-metrics-v2.0.0`
**Schema version:** `1`
**Approval:** `PENDING_HUMAN_REVIEW`; proposed gates are inactive
**Canonical metric definitions SHA-256:** `b91131bfc93b225861ffb591630ac602db8928be83df2c72b8af3363a6e01a4b`
**Canonical schema SHA-256:** `639d638dc6b8cf1c5407f6e7f46ff4bfdc6f1b37e3dddcfcc490c6a45b78c56c`
**Dataset:** `devobs-synthetic-rag-evaluation`, revision `2026-11-28-v1`
**Dataset SHA-256:** `f9c39f9ef43576aae519c39350031652316029b7d7ff7a291c5c6ac53d8e85e9`

## Purpose and boundaries

[`metric_contract.json`](../../knowledge/evaluation/metric_contract.json)
defines metric formulas, populations, aggregation, mathematical bounds,
historical references, and proposed criteria. The companion
[`metric_contract.schema.json`](../../knowledge/evaluation/metric_contract.schema.json)
is the versioned JSON Schema. The local validator uses only Python's standard
library and enforces the exact v2 profile, schema identity, fixed metric set,
dataset digest, historical evidence reference, and pending approval state.
Schema syntax and instance conformance are also checked independently during
verification; no new schema package is a runtime dependency.

`metric_definitions_sha256` hashes the UTF-8 encoding of the metrics array
serialized as JSON with Unicode preserved, keys sorted, compact separators
`,` and `:`, and non-finite numbers forbidden. Formula or aggregation edits
therefore require an explicit contract revision and validator update.
The validator similarly pins the canonical parsed JSON Schema bytes (same
serialization rules), so an unreviewed schema relaxation fails closed.

The evaluator extension in
[`evaluate_synthetic_rag.py`](../../scripts/evaluate_synthetic_rag.py)
recomputes the precision diagnostics from the fixed dataset and the evaluator's
per-query returned chunk IDs. It does not modify BM25, query labels, corpus
records, thresholds in the historical report, or retrieval behavior. The
validator reads the repository's fixed local fixtures and historical report;
it makes no network call, does not persist source content, and does not rewrite
the historical report.

This contract checks declared synthetic project/split scopes. It does not
authenticate a user, prove live tenant isolation, authorize production access,
or grant deployment or release permission.

## Fixed-K Precision and its oracle

For a selected, nonempty query population `Q`, fixed `K`, and query `q`:

```text
Precision@K(q) = |unique retrieved top-K(q) ∩ eligible relevant(q)| / K
OraclePrecision@K(q) = min(|eligible relevant(q)|, K) / K
MacroPrecision@K = mean over q in Q of Precision@K(q)
MacroOraclePrecision@K = mean over q in Q of OraclePrecision@K(q)
```

The query population and all eligibility checks are fixed before scoring:
the evaluator's `evaluation` split and, when a project breakdown is requested,
the same single `project_id`. A relevant label must resolve to an existing
chunk in that same project and split. Returned IDs must also resolve inside
that scope. An invalid or foreign result fails closed. No out-of-scope record
can contribute relevance, a denominator, or the bound.

Precision uses a fixed denominator of `K`, even when fewer than `K` results
are returned. `UNANSWERABLE` queries have no relevant labels, receive zero
precision and oracle precision, and remain in the macro denominator. This is
the same population and convention as the existing KI-3 evaluator. An empty
query population is invalid evidence.

The exact dataset upper bound is:

```text
sum_q(min(number of eligible relevant chunks(q), K)) / (|Q| * K)
```

The implementation retains this as an exact rational fraction before
rounding display values. A target `t` is feasible only if `t <= bound`, using
exact decimal/rational comparison. A larger threshold is reported as
`INVALID_TARGET`; it does not turn an old measurement into a pass.

### Verified held-out bound at K=5

For the existing 92-query held-out population (72 answerable, 20
unanswerable):

- Sum of per-query oracle-relevant slots: `72`.
- Fixed denominator: `92 * 5 = 460`.
- OraclePrecision@5 upper bound: `72/460 = 18/115 = 0.156521739130`.
- Historical target `Precision@5 >= 0.80`: `INVALID_TARGET` under this
  population's mathematical bound.

This is a feasibility diagnosis for future contract design. The original
baseline remains unchanged and retains `acceptance_status: BELOW_TARGET` and
its original failed quality gates.

## Raw, oracle, normalized, and micro precision

- **Raw Precision@K** is the existing fixed-K per-query calculation and
  macro average. It remains the historical metric; it is not renamed.
- **Oracle Precision@K** is the per-query maximum attainable under the same
  fixed K, eligible labels, and query population. Its macro mean is the raw
  precision ceiling for that dataset scope.
- **NormalizedPrecision@K** is
  `MacroPrecision@K / MacroOraclePrecision@K`. This is a ratio of macro
  aggregates, not the mean of per-query ratios. Because both macros have the
  same fixed denominator, it is also `sum(actual relevant top-K hits) /
  sum(oracle-relevant slots)`. If the oracle macro is zero, the normalized
  value is `null`, status is `UNDEFINED_ZERO_ORACLE_DENOMINATOR`, and any
  threshold is `INVALID_TARGET`.
- **Micro Precision@K** is a separate diagnostic:
  `sum(relevant unique returned results) / sum(unique returned results)`.
  The denominator is the number actually returned, so unanswerable-query
  false positives remain in it. If no result is returned, it is `null` with
  `UNDEFINED_ZERO_RETURNED_RESULTS`. It does not replace or normalize the
  historical macro metric.

Normalized precision is not calibrated confidence and does not alone
establish retrieval quality. It can conceal a poor absolute relevance density;
read it alongside raw Precision@K, Recall@K, ranking metrics, answerability
behavior, and isolation evidence.

## Historical evidence and independent calculation

The immutable historical file is
[`ki3-baseline.json`](../../knowledge/evaluation/reports/ki3-baseline.json).
Its SHA-256 is
`a66c1cbbf113e3e0671de707995be6dc8fa730201dabb8ebbedff0795c0ff7c6`. The
contract validator verifies the bytes, checksum, `BELOW_TARGET` outcome,
three failed gates, and 28 retained failed-query records. It also runs the
existing evaluator in memory and independently recomputes Precision@5 from
the actual per-query retrieval IDs before comparing it with the evaluator's
aggregate. Reproduction compares every report field and byte except the
environment-only `runtime.python_version` value: the checked-in report records
Python 3.12.14, while hosted validation also uses other patch/minor versions.
The validator substitutes the historical version only for this comparison;
the historical report file itself remains checksum-pinned and byte-for-byte
unchanged. Any difference in metrics, labels, counts, query evidence, or other
report fields still fails validation.

The current held-out diagnostic is:

| Metric | Exact basis | Display value | Meaning |
| --- | ---: | ---: | --- |
| Raw macro Precision@5 | `67/460` | `0.145652173913` | Existing fixed-K metric |
| Oracle macro Precision@5 | `72/460 = 18/115` | `0.156521739130` | Dataset-specific maximum |
| NormalizedPrecision@5 | `67/72` | `0.930555555556` | Ratio of macro aggregates |
| Micro Precision@5 | `67/417` | `0.160671462830` | Pooled actual returned items; diagnostic only |

Independently calculated project partitions also match the existing evaluator:

| Synthetic project scope | Held-out queries | Oracle Precision@5 | NormalizedPrecision@5 |
| --- | ---: | ---: | ---: |
| Devobs | 70 | `6/35` (`0.171428571429`) | `0.916666666667` |
| CineForge-AI | 22 | `6/55` (`0.109090909091`) | `1.000000000000` |

CineForge-AI figures describe only synthetic fixture scenarios; they do not
verify CineForge-AI runtime behavior. These group diagnostics do not change
the proposed acceptance population or targets.

The old `.80` raw-precision target stays in the historical contract reference;
its feasibility status is now separately reported as `INVALID_TARGET`. The
historical outcome remains `BELOW_TARGET`, including its failed queries.

## Proposed, inactive criteria

The new proposal remains `PENDING_HUMAN_REVIEW` and is not an active acceptance
gate:

- Recall@5 `>= 0.90`
- NormalizedPrecision@5 `>= 0.95`
- MRR `>= 0.95`
- nDCG@5 `>= 0.90`
- Cross-project isolation violations `== 0`
- Cross-split isolation violations `== 0`

The normalized threshold has a mathematical ceiling of `1` when its oracle is
positive, so `.95` is mathematically feasible. Its proposal is not justified
by the current held-out score (which is `0.930555555556`); it requires a fresh,
independently reviewed evaluation set and separate human approval before any
activation. Other measured scores are diagnostic only. A comparison of the
current data against proposed criteria does not activate them or establish
production quality.

## Local validation

```sh
python3 scripts/validate_synthetic_evaluation.py
python3 scripts/validate_rag_metric_contract.py
python3 -m unittest tests.test_rag_metric_contract -v
```

The CLI prints only a sanitized, deterministic review report. It returns
`PENDING_HUMAN_REVIEW` when every proposed target is mathematically feasible,
or a nonzero `INVALID_TARGET` result if a proposed threshold is impossible.
Unfavorable measured comparisons remain visible as `BELOW_TARGET`; failed
evidence, malformed input, checksum mismatches, or scope violations fail
closed. A feasibility status is not an authorization decision.

The JSON Schema can be independently checked with a locally available
Draft 2020-12 validator. The production command itself has no `jsonschema`
dependency and validates this fixed, versioned schema profile with standard
library code.

## AI 2027 reference boundary

The contract records **AI 2027** at <https://ai-2027.com/> as a speculative
forecasting reference. Its publication date, 2025-04-03, is supplied by the
task and not independently verified here. License status is `UNKNOWN` and
content ingestion is `DENIED`. Defensive controls in this contract are
Devobs engineering choices, not claims attributed to speculative forecasts.
No autonomous self-modification, recursive self-improvement, privilege
escalation, or autonomous production deployment is implemented or authorized.

## Rollback

Revert this feature branch or its reviewed pull request as one change. The
rollback removes the v2 contract, its validator and documentation, and the
new feasibility diagnostics. It does not touch the frozen dataset, historical
report, retrieval algorithm, active acceptance gates, P01, AI-9, or production
configuration.
