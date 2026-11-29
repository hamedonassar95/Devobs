# Research rights and relevance assessment: LLM/RAG evaluation

**Assessment:** `rag-evaluation`, schema v1
**Status:** `PENDING_HUMAN_REVIEW`
**Evidence checked:** 2026-11-28
**Repository evidence base:** `2bffbadc266e05af48371218621310f784b9d2a0`
**Assessment mode:** bibliographic and rights metadata only

This is a review draft, not a human approval, legal opinion, ingestion request,
or permission grant. The assessment JSON is
[`rag-evaluation.json`](../../knowledge/research/assessments/rag-evaluation.json)
and its closed contract is
[`assessment.schema.json`](../../knowledge/research/assessments/assessment.schema.json).
Run the local checker with `python3 scripts/validate_research_assessment.py`.

## Source selection

The requested phrase “Guide to Evaluating LLM and RAG Systems” is the scope
label for this assessment, not the bibliographic title in the registry. The
registry has one source under “LLM and RAG Evaluation”: `rr-ragas-evaluation-paper`,
*Ragas: Automated Evaluation of Retrieval Augmented Generation*. The checked-in
record assigns it to **DEVOBS** and keeps external ingestion **DENIED**. See the
[registry record](../../knowledge/research/source_manifest.json#L49) and
[registry topic mapping](RESEARCH_REGISTRY.md#L31).

## Verified bibliographic facts

The official arXiv Atom metadata endpoint returned the title, four authors,
first submission timestamp `2023-09-26T19:23:54Z`, and current record ID
`2309.15217v2`, updated `2025-04-28T05:09:12Z`. The reported first-submission
year is therefore 2023. The Atom response did not supply a DOI or journal
reference; both remain `UNKNOWN`.

The official arXiv OAI metadata record returned the license URI
`https://creativecommons.org/licenses/by/4.0/` (CC BY 4.0). This is recorded as
**official license metadata**, not as a human-approved reuse decision. The OAI
query is identifier-level, while arXiv states that different versions can have
different licenses. Confirm the license on the exact versioned abstract record
before any future content use.

Primary evidence:

- [arXiv record](https://arxiv.org/abs/2309.15217)
- [Official arXiv Atom metadata response](https://export.arxiv.org/api/query?id_list=2309.15217)
- [Official arXiv OAI metadata record](https://export.arxiv.org/oai2?verb=GetRecord&metadataPrefix=arXivRaw&identifier=oai:arXiv.org:2309.15217)

These checks recorded bibliographic and license metadata only. No paper PDF,
full text, dataset, extracted passages, or embeddings were added to the
repository or registry.

## Rights and copyright assessment

| Question | Evidence-based status | Decision boundary |
| --- | --- | --- |
| What license does the current arXiv OAI record report? | **VERIFIED:** CC BY 4.0 URI. | Recheck the exact version's abstract-page license before any reuse. |
| What does CC BY 4.0 generally require? | **VERIFIED:** attribution, a link to the license, and an indication of changes; the official deed allows sharing and adaptation subject to its terms. | Read the complete license and determine whether it covers the intended use. The deed says other rights may still limit a use. |
| Who owns the copyright? | **UNKNOWN:** this metadata check did not establish the current rights holder. | Obtain a rights review; do not infer ownership from the authors or arXiv hosting. |
| Are figures, tables, or other third-party elements separately licensed? | **UNKNOWN:** no paper content was audited. | Do not reuse them without checking their individual notices and permissions. |
| Has a human approved use by Devobs or CineForge-AI? | **NO:** review is pending; no decision is granted. | A future approval must name purpose, project, version, data handling, and attribution. |

Official rights references:

- [arXiv license information](https://info.arxiv.org/help/license/index.html) explains that submitters select licenses, original copyright holders generally retain copyright, and different versions may have different licenses. It also says arXiv descriptive metadata is dedicated under CC0; metadata rights and paper-content rights are distinct.
- [arXiv permissions and reuse](https://info.arxiv.org/help/license/reuse.html) explains that arXiv is not the copyright holder and that a permissive license or rights-holder permission is needed for reuse beyond the assigned terms.
- [Creative Commons Attribution 4.0 deed](https://creativecommons.org/licenses/by/4.0/) summarizes attribution, license-link, and change-notice requirements and cautions that other rights may apply.

**Current decision:** the available metadata is useful for a human rights review, but it does not authorize source-content reuse in this project. The research registry remains unchanged with `license_status: UNKNOWN` and `external_ingestion_permission: DENIED`. This assessment likewise sets `content_reuse_decision: NOT_APPROVED` and keeps ingestion denied. Any later ingestion requires a separate reviewed change; this record cannot change KI-0/KI-1 policy or grant runtime authorization.

## Relevance assessment

| Project | Finding | Evidence and limits |
| --- | --- | --- |
| **Devobs** | **VERIFIED relevance as a research pointer.** Devobs has a local BM25 retrieval baseline and synthetic retrieval metrics. | [`RETRIEVAL_ENGINE.md`](../knowledge-intelligence/RETRIEVAL_ENGINE.md#L31) and [`RETRIEVAL_EVALUATION.md`](../knowledge-intelligence/RETRIEVAL_EVALUATION.md#L48) document retrieval and citation-reference evaluation. The current implementation does not generate answers or measure faithfulness or answer relevance. The source could inform a future, separate synthetic answer-evaluation design. |
| **CineForge-AI** | **UNVERIFIED.** | The registry scopes this record only to `DEVOBS`. This task did not inspect CineForge-AI's repository or its evaluation architecture. No transfer or shared use is proposed. A CineForge assessment would need a separate source record and repository review. |

These statements concern repository source evidence at the listed commit, not a hosted service, authenticated tenant isolation, generated-answer quality, or production readiness. The existing retrieval score is a synthetic baseline and is not re-evaluated by this assessment.

## Proposed evaluation metrics — not implemented here

All six are proposals for future evaluation on original, synthetic data. No answer-generation system, judge, evaluator, or new score was run for this assessment.

| Metric | Proposed definition | Proposed method |
| --- | --- | --- |
| Recall@K | Unique relevant retrieved items in the first K divided by all gold relevant items for that query. | Deterministic scoring against human-reviewed synthetic relevance labels; report no-relevance queries separately. |
| Precision@K | Unique relevant retrieved items in the first K divided by K, even if fewer than K items are returned. | Deterministic scoring; proposed K values: 1, 3, 5, and 10. |
| Mean Reciprocal Rank (MRR) | Macro-average of the reciprocal rank of the first relevant result. | Deterministic scoring; report queries with no relevant items separately. |
| Faithfulness | Human-adjudicated factual claims supported by the supplied retrieved context divided by factual claims requiring support. | Blinded human rubric over synthetic answers and context; no model judge. |
| Answer Relevance | Human rating on a pre-registered 1–5 query-alignment rubric, normalized to 0–1. | At least two independent human ratings, with disagreements adjudicated; no model judge. |
| Citation Accuracy | Claims with a citation that resolves to the cited synthetic record and supports the claim divided by claims requiring a citation. | Resolve references deterministically, then have a human assess support against synthetic source spans. |

Metrics measure different things and should be reported separately. In
particular, retrieval recall/precision and citation-reference integrity do not
establish answer truthfulness. Any thresholds, K values, split rules, and
aggregation details must be fixed before scoring; results from the current KI-3
fixture must not be represented as answer-quality results.

## Synthetic evaluation dataset requirements

- Create original synthetic documents, questions, answer candidates, labels, and citations. Do not copy this paper, its abstract, figures, tables, benchmark questions, datasets, customer data, personal data, or production logs.
- Keep development and held-out evaluation splits separate. Record dataset revision and SHA-256 before scoring; do not tune on held-out labels.
- Pre-register relevance grades, answer-quality rubrics, K values, aggregation, duplicate handling, and empty-query handling.
- Use synthetic chunk identifiers and UTF-8 byte spans validated against the exact synthetic bytes. Never cite external copyrighted passages as fixtures.
- Include empty-result cases, ambiguous queries, English and Arabic examples, and inert prompt-injection-shaped strings. Retrieved text must not change policy, permissions, or tool authorization.
- Require independent human review for answer-level labels and record how disagreements are resolved. Do not use an external model judge or paid API under this proposal.

## Human review required

The checked-in record deliberately remains `PENDING_HUMAN_REVIEW`, with
`reviewer_identity: NOT_RECORDED`, `reviewed_at: null`, and
`decision: NOT_GRANTED`. A reviewer should separately:

1. Confirm the license on the exact arXiv version and the intended license scope.
2. Review copyright ownership and exclusions for third-party figures, tables, and quoted material.
3. Decide the permitted purpose and project scope, attribution, privacy, retention, and deletion obligations.
4. Decide whether to retain the registry's ingestion denial. Any future change to that denial needs a separate, explicitly reviewed authorization and implementation task.

A field in JSON, a passing local validator, or a repository PR cannot authenticate a reviewer or grant rights. The validator verifies only local consistency and the exact registry reference; it does not visit URLs, read source content, or enforce tenant isolation.

## Validation and rollback

```sh
python3 scripts/validate_research_assessment.py
python3 -m unittest tests.test_research_assessment -v
```

The validator reuses `scripts/validate_research_registry.py` to validate the
local registry, rejects missing or mismatched source and license evidence,
rejects any attempt to enable ingestion or mark review approved, reads bounded
regular local files, rejects duplicate JSON keys, and prints fixed sanitized
error codes. It makes no network request. `PASS` means structure only; it is not
legal review, authorization, source authenticity, or runtime isolation.

Rollback is a revert of the assessment schema, data, checker, test, documentation,
and README link. It changes no application behavior, KI-0/KI-1 contract,
registry permission, runtime service, dependency, database, or infrastructure.

## Stacked review dependency

PR [#794](https://github.com/hamedonassar95/Devobs/pull/794) is the open Draft
Pull Request that adds the registry this assessment references. This change is
stacked on its verified head `f46ee2889879347b671668e3c4fdf5576b46a785`; keep
this Draft PR based on `feature/research-knowledge-registry` until #794 is
reviewed and merged. PR #794's registry checks passed on that head, but the
open review is still a dependency and is not approval of this assessment.
