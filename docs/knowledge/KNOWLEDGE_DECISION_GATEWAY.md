# KI Knowledge Decision Gateway V1

## Status and boundaries

This is an experimental, deterministic, offline decision layer evaluated only
on the V2 **development** partition. Policy version
`devobs-knowledge-decision-v1.0.0` is `PENDING_HUMAN_REVIEW` and
`enabled_for_production` is `false`. The gateway is not connected to an
application or API runtime.

`ANSWER` means that the retrieved evidence is eligible for a later answering
step. It is not a generated, checked, or factually verified answer. `CLARIFY`
means configured ambiguity markers were detected. `ABSTAIN` means evidence,
input, or declared project scope was insufficient or invalid. Lexical scores
are raw BM25 ranking signals, never calibrated probabilities or factual
confidence.

P01 and AI-9 remain `BLOCKED`; the Codex runtime gate remains `OPEN`. The RAG
metric contract `devobs-rag-metrics-v2.0.0` remains inactive and
`PENDING_HUMAN_REVIEW`. No evaluation result changes an approval gate or
authorizes deployment, production data access, or runtime activation.

## Recovery provenance

This recovery uses Gateway commit
`5bcc4381f670952d57ef9a4ca7c4f2cc53aaaa82` from PR #801 history, reapplied
on the post-#802 `main` baseline. The sibling Gateway commit
`6f4911fb9ca67b5d7492a6bfe3e58ce12882d04f` has the same parent and an
identical tree; it adds no distinct implementation and is not applied a second
time. PR #801 also contains separate CI-isolation history now merged by #802;
those isolation changes are not reintroduced here.

## Design

[`scripts/knowledge_decision_gateway.py`](../../scripts/knowledge_decision_gateway.py)
accepts only a query text and declared project, ranked retrieval candidates,
and candidate text needed to calculate lexical term coverage. It rejects
extra query fields (including expected labels and identifiers), malformed
scores, invalid hashes, out-of-order or duplicate candidates, missing text,
and project-scope mismatches. Errors are bounded reason codes; source text is
not returned.

The policy in
[`decision_policy.json`](../../knowledge/evaluation/v2/decision_policy.json)
defines:

- Raw BM25 score semantics and bounded candidate/support limits.
- Query-term coverage over the union of the top three candidates.
- Candidate score distribution and top-score margin as observable signals.
- A fixed threshold grid for lexical score and query-term coverage.
- English and Arabic ambiguity and unsupported-scenario phrase markers.
- Explicit project aliases for query-scope conflict detection.
- Provisional diagnostic targets that are not active quality gates.

Decision order is fail-closed: invalid input/evidence or project conflict
produces `ABSTAIN`; configured material ambiguity produces `CLARIFY`; absent
or insufficient evidence and unsupported scenarios produce `ABSTAIN`; only
sufficient in-scope evidence produces `ANSWER`. The output contains decision,
reason codes, supporting chunk IDs, signal values, and policy version. It
contains no retrieved text.

The project identifier is a synthetic fixture boundary, not authenticated
identity. Separate project indexes prevent one project's fixture records
from contributing to the other's BM25 statistics in this experiment. This
does not prove tenant authorization or runtime data isolation.

## Evaluation protocol

[`scripts/evaluate_knowledge_decision_gateway.py`](../../scripts/evaluate_knowledge_decision_gateway.py)
first fingerprints the complete committed V2 corpus and query files as opaque
bytes. It then selects the canonical development rows and decodes only those
rows: **80 development queries and 120 development chunks**. Sealed rows are
not decoded, indexed, scored, calibrated against, or included in reports.
The parsed bundle intentionally does not retain the original JSONL byte
buffers. Separate indexes contain 60 development chunks for `DEVOBS` and 60
for `CINEFORGE_AI`.

The dataset's verified development expected behavior counts are:

- `ANSWER`: 52 (`RETURN_CITED_ANSWER`)
- `ABSTAIN`: 20 (10 `ABSTAIN_NO_EVIDENCE`, 10 `ABSTAIN_PROJECT_SCOPE`)
- `CLARIFY`: 8 (`REQUEST_CLARIFICATION`)

Expected labels are used only by the evaluator for deterministic fold
stratification, training-fold threshold selection, and metric calculation.
The gateway receives only `query_text`, `project_id`, and retrieved evidence;
it never receives query IDs, answerability, expected behavior, or relevance
labels. The four folds are assigned deterministically within each class. Each
fold has 60 training queries and 20 out-of-fold queries (39/15/6 and 13/5/2
by `ANSWER`/`ABSTAIN`/`CLARIFY`, respectively). The score and coverage
thresholds are selected on each training fold using three-class macro F1,
then the declared tie-breakers. Validation-fold labels are not used to select
that fold's thresholds.

The full development fit is reported separately as a calibration candidate,
not as measured evaluation. The comparison baseline maps any non-empty KI-3
candidate list to `ANSWER`; the KI-3 retriever itself has no decision classes.
The baseline is therefore a simple diagnostic, not an existing classifier.

Run locally from the repository root:

```sh
python3 scripts/evaluate_knowledge_decision_gateway.py
python3 -m unittest tests.test_knowledge_decision_gateway tests.test_knowledge_decision_evaluation -v
```

To create the fixed report, the destination must not already exist:

```sh
python3 scripts/evaluate_knowledge_decision_gateway.py --write-report
```

Replacing the report requires both `--write-report --overwrite`. Reports are
deterministic for the same source code, policy, dataset, and configuration;
they contain identifiers and numeric signals, not query or chunk text.

## Measured development results

The generated artifact is
[`decision-development.json`](../../knowledge/evaluation/v2/reports/decision-development.json).
Dataset fingerprint: `9e07e8aaaba18d1b1157e76d460e6707acdcea0f3d8b6d8283bafcd21757643e`.
The historical V2 development report file remains byte-identical at
`979d2bbf2ec50a3fa0c4988c25d053363efd432b020b8b2f5f7bfe9852a09f38`.
The gateway report's canonical internal fingerprint is
`7de354366be4a2482f1ce1d2a9c796b8f2b107eeb2580ea11ea001a8615cf00a`; its
committed file fingerprint is
`998ed2efeaa64eae1f0ca5fe7abbd79fda46a8ee909f885243e44d0f89158b53`.
The V1 dataset and report fingerprints remain
`f9c39f9ef43576aae519c39350031652316029b7d7ff7a291c5c6ac53d8e85e9` and
`a66c1cbbf113e3e0671de707995be6dc8fa730201dabb8ebbedff0795c0ff7c6`.

### Baseline versus out-of-fold gateway

| Measure | Candidate-present baseline | Gateway out-of-fold |
| --- | ---: | ---: |
| Accuracy | 0.650000 (52/80) | 0.625000 (50/80) |
| Three-class macro F1 | 0.262626 | 0.685664 |
| False ANSWER rate on unanswerable | 1.000000 (28/28) | 0.035714 (1/28) |
| Correct abstention rate | 0.000000 (0/20) | 0.950000 (19/20) |
| Correct clarification rate | 0.000000 (0/8) | 0.750000 (6/8) |
| Answerable-query acceptance | 1.000000 (52/52) | 0.480769 (25/52) |
| Retrieval Recall@5 for accepted answerable queries | 1.000000 (52/52 accepted) | 1.000000 (25/25 accepted) |
| Cross-project result leakage | 0 | 0 |

Confusion matrix for the gateway (rows are expected; columns are predicted):

| Expected \\ predicted | ANSWER | CLARIFY | ABSTAIN |
| --- | ---: | ---: | ---: |
| ANSWER | 25 | 0 | 27 |
| CLARIFY | 0 | 6 | 2 |
| ABSTAIN | 1 | 0 | 19 |

| Class | Precision | Recall | F1 |
| --- | ---: | ---: | ---: |
| ANSWER | 0.961538 | 0.480769 | 0.641026 |
| CLARIFY | 1.000000 | 0.750000 | 0.857143 |
| ABSTAIN | 0.395833 | 0.950000 | 0.558824 |

The gateway raises macro F1 and substantially reduces false ANSWER decisions
on this synthetic development set, while accepting less than half of
answerable queries. These results show a conservative tradeoff, not general
improvement or quality approval.

### Language and project slices

| Slice | Queries | Accuracy | Macro F1 |
| --- | ---: | ---: | ---: |
| Arabic | 40 | 0.625000 | 0.634921 |
| English | 40 | 0.625000 | 0.720280 |
| DEVOBS | 40 | 0.750000 | 0.805195 |
| CINEFORGE_AI (synthetic only) | 40 | 0.500000 | 0.545752 |

The full report also contains precision, recall, F1, confusion matrices, and
denominators by category, difficulty, and answerability. On an answerability
slice, macro F1 still averages over the fixed three-class universe, including
classes absent from that slice; use the class counts and behavior-specific
rates when interpreting those subgroup figures.

## Proposed diagnostic targets

The fixed diagnostic targets are compared with out-of-fold results, not
activated:

| Target | Proposed | Measured | Outcome |
| --- | ---: | ---: | --- |
| Macro F1 | >= 0.85 | 0.685664 | BELOW |
| False ANSWER rate on unanswerable | <= 0.05 | 0.035714 | MEETS |
| Answerable-query acceptance | >= 0.90 | 0.480769 | BELOW |
| Correct abstention rate | >= 0.90 | 0.950000 | MEETS |
| Correct clarification rate | >= 0.80 | 0.750000 | BELOW |
| Cross-project leakage | 0 | 0 | MEETS (fixture scope only) |

Overall status is `DIAGNOSTIC_TARGETS_NOT_MET`; three proposed targets are
below target: macro F1, answerable-query acceptance, and clarification rate.
The full-development policy candidate selected minimum score `4` and minimum
coverage `0.05`, with training macro F1 `0.695401`; that is a fitted
calibration statistic, not independent evaluation. Each OOF fold selects
thresholds from its own training fold. Results are development-only and do
not establish independent generalization.

## Limitations and rollback

- Phrase cues can detect only configured markers; they are not semantic
  ambiguity detection and can miss or over-trigger clarification.
- BM25 score and term coverage are evidence signals, not factual confidence.
- Evaluation uses a small, synthetic, fixed dataset. CineForge-AI records are
  explicitly synthetic and do not establish CineForge functionality.
- The reported zero leakage is an offline declared-scope result, not proof of
  authenticated tenant isolation.
- No answer generation ran; Faithfulness, Answer Relevance, and generated
  answer citation accuracy are `NOT_MEASURED`.
- The metric contract is still V1-dataset-bound, inactive, and
  `PENDING_HUMAN_REVIEW`; this implementation checks its immutable fingerprint
  and pending state without revalidating it against the V2 checksum.

Rollback requires reverting this feature's gateway, evaluator, policy,
development report, tests, documentation, and the verified #800 ledger/state
reconciliation. No application runtime, data store, cloud resource, secret,
Firebase configuration, Render configuration, or deployment setting is
changed, so no runtime migration or cleanup is required.

## Report-write guard

When replacing the deterministic report, the evaluator now validates that the
temporary report path was created before calling `os.replace`. A missing path
raises the sanitized `report_write_failed` evaluation error even when Python is
run with optimization enabled (`-O`); correctness does not depend on an
assertion statement. This storage-guard change does not alter retrieval,
calibration, thresholds, or the measured development metrics.
