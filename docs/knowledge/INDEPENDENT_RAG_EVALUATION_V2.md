# Independent synthetic RAG evaluation dataset V2

## Purpose and status

V2 is a separate, offline fixture set for future retrieval evaluation. It does
not replace the frozen KI-3 V1 dataset, its labels, or its `BELOW_TARGET`
report. The V2 manifest remains `PENDING_HUMAN_REVIEW`; none of the existing
acceptance thresholds are activated or changed.

All records are independently authored synthetic scenarios. No external
documents, customer data, production logs, copyrighted material, embeddings,
paid APIs, or live project configuration are included. CineForge-AI examples
are explicitly synthetic fixtures and are not evidence of CineForge runtime
capabilities.

## Inventory

The dataset contains 160 queries and 240 chunks. Its partition and language
counts are balanced:

| Dimension | Queries | Chunks |
| --- | ---: | ---: |
| Development | 80 | 120 |
| Sealed evaluation | 80 | 120 |
| English | 80 | 120 |
| Arabic | 80 | 120 |
| Devobs synthetic scope | 80 | 120 |
| CineForge-AI synthetic scope | 80 | 120 |

Each of the eight categories has 20 queries and 30 chunks:

1. DevOps and CI/CD
2. Infrastructure and reliability
3. AI agent orchestration
4. Knowledge retrieval
5. MLOps and LLMOps
6. Synthetic cinematic workflows
7. Unanswerable questions
8. Project isolation and access control

The query set includes 16 ambiguous prompts that require clarification, 20
no-evidence questions, and 20 cross-project scope challenges. The held-out
partition has the same declared counts and categories as development.

“Sealed” means logically separated from development labels and chunks. It is
not encrypted or access-controlled: repository readers and this structural
validator can read its records. This change does not execute retrieval on that
partition, tune against it, or report retrieval metrics. Any future evaluation
requires its own review and controlled evaluation procedure.

## Record and governance contracts

`synthetic_corpus.jsonl` uses one UTF-8 JSON object per line. Each chunk records
its identifier, synthetic project/source, text, category, provenance, access
scope, partition, language, and SHA-256 of its UTF-8 text. CineForge-AI chunk
text includes the literal `SYNTHETIC FIXTURE` marker.

`synthetic_queries.jsonl` records the query ID and text, language, project,
category, difficulty, expected relevant chunk IDs, answerability, expected
behavior, partition, and any explicit out-of-scope challenge. Relevance IDs
must resolve to chunks in the same project and partition. Cross-project
challenge IDs are recorded separately and are required to point to the other
project within the same partition.

`dataset_manifest.json` is schema version 1 and pins per-file hashes, record
counts, exact distributions, policy source records, metric-feasibility
summaries, and dataset fingerprint
`9e07e8aaaba18d1b1157e76d460e6707acdcea0f3d8b6d8283bafcd21757643e`. The
fingerprint is SHA-256 over:

```text
synthetic_corpus.jsonl NUL <exact corpus bytes> NUL
synthetic_queries.jsonl NUL <exact query bytes> NUL
```

The manifest is not included in its own fingerprint. Each source record embeds
a KI-0 synthetic fixture policy. The existing KI-0 validator is reused; its
`APPROVED` and `ingestion_authorized` fields are declarations in synthetic test
data, not proof of owner consent or an authorization decision. External
ingestion remains `DENIED`.

Each embedded policy's `content_sha256` is a local synthetic group digest over
the UTF-8 chunk texts in ascending `chunk_id` order, each followed by LF. It is
an integrity check for this fixture bundle, not proof of source authenticity,
ownership, or license.

Both V2 JSONL files are pinned to LF in `.gitattributes`, following the
repository's existing frozen-fixture convention, so a checkout does not alter
the fingerprint through platform line-ending conversion.

The dataset contract is implemented by the standard-library validator rather
than introducing a second schema subsystem or a new dependency. It rejects
unknown fields, duplicate JSON keys and identifiers, malformed hashes,
incorrect scope links, invalid answerability/behavior combinations, duplicate
or near-duplicate text, unbalanced partitions, altered file fingerprints, and
infeasible thresholds. Near-duplicate detection applies NFKC, case folding,
punctuation-to-space normalization, then a bounded `SequenceMatcher` check at
ratio `>= 0.985`. This is a duplicate heuristic: it does not detect all
paraphrases or establish semantic equivalence.

## Metric feasibility, not retrieval results

The validator reuses the existing `devobs-rag-metrics-v2.0.0` metric contract
and its existing proposed criteria without changing them. The proposed
contract stays inactive and `PENDING_HUMAN_REVIEW`.

For each partition and each project/partition scope, feasibility is calculated
from labels only:

- Oracle Precision@5 upper bound is
  `sum_q(min(relevant_count(q), 5)) / (query_count * 5)`. All queries remain in
  the denominator; unanswerable queries contribute zero.
- Recall@5 upper bound is the mean of
  `min(relevant_count(q), 5) / relevant_count(q)` over answerable queries with
  nonempty labels. Unanswerable prompts are excluded from this recall
  denominator, matching the existing metric contract.
- Normalized Precision@5 has theoretical upper bound 1 when its oracle
  denominator is positive. The validator rejects a zero-oracle population.
- MRR and nDCG@5 have theoretical upper bound 1 for a nonempty eligible
  answerable population.
- Minimum cross-project and cross-split violation counts are zero; this is a
  theoretical floor, not an observed isolation result.

V2 label-only feasibility is structurally valid for every partition and
project/partition scope. For each 80-query partition, the oracle Precision@5
upper bound is `13/100`, Recall@5 upper bound is `1/1`, and MRR/nDCG@5 upper
bounds are `1.0`. The 40-query project scopes have oracle Precision@5 upper
bounds `27/200` or `1/8`, depending on the number of answerable labels. These
are mathematical ceilings derived from labels, not measured retrieval scores
or claims that the proposed targets will be met.

## Validation

Run from the repository root:

```bash
python3 scripts/validate_independent_rag_dataset.py
python3 -m unittest tests.test_independent_rag_dataset -v
```

The validator is deterministic, local-only, read-only, and bounded. It
validates the V2 records and checks the V1 corpus and historical report by
bytes against the already-pinned historical fingerprints; it does not decode
those V1 artifacts for this check. It does not run the KI-3 retriever, generate
answers, load a model, or write document content.

## Limits and rollback

A passing validation establishes synthetic structure, local source-policy
consistency, labels, fingerprints, and label-only metric feasibility. It does
not establish source authenticity, authorization, runtime tenant isolation,
retrieval quality, citation quality, production readiness, or acceptance of
the proposed thresholds. The dataset should be removed by reverting the V2
files and documentation from the feature branch; existing V1 files, metric
contract, result report, P01, AI-9, and Codex runtime gates remain unchanged.
