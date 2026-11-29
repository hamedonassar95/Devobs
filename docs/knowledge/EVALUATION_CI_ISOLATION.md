# Knowledge evaluation CI isolation

**Status:** Development-split evaluation is available to routine offline tests. Frozen full-dataset evaluation is disabled pending a separately reviewed, independently protected process. The public dataset is procedurally held out, not confidential.

## PR #801 failure and scope evidence

The inspected PR #801 was still open and in Draft at head
`fc696abbbe20d09c154912f2d41aa60053a72a65`, based on
`ad18d847c2d1893dc35e71cf7a9f463c2aafd4bc`. Its history included a merge of
the separate Knowledge Decision Gateway work, including preserved commit
`5bcc4381f670952d57ef9a4ca7c4f2cc53aaaa82`. The replacement branch starts at
the verified main commit and does not change or contain Gateway implementation,
policy, thresholds, reports, or the unrelated performance adapter.

Push CI run `46301781514` reported a Bandit failure. PR CI run `46301787763`
reported Bandit and Python 3.12/3.15 test failures. GitHub job-log retrieval
returned no Python test log content, so the exact historical Python failure
causes remain **UNVERIFIED**; they are not inferred from this local run.

The pinned Bandit 1.9.4 scan was independently rerun against the PR #801 head:
one B101 finding, low severity/high confidence, at
`scripts/evaluate_knowledge_decision_gateway.py:839`. That path is Gateway
code and is excluded from the replacement scope. The same scan against verified
`origin/main` and this repair tree returned zero findings. The B101 failure
therefore disappears with the scope correction; a Gateway-specific code fix
is deferred to its owning change.

## Routine CI behavior

This change leaves `.github/workflows/ci.yml` and
`.github/workflows/reusable-python-ci.yml` unchanged. Push and pull-request CI
continue to run the existing full `unittest discover` suite on the configured
Python 3.12 and 3.15 matrix. No tests are globally excluded, and there is no
custom test runner or held-out workflow in this branch. Existing security,
infrastructure, and governance checks are retained.

The V1 evaluator and metric-contract CLI now fail closed before opening the
frozen V1 query/corpus files or historical report. The V1 dataset validator
requires explicit file paths and rejects the repository's frozen files. V1
unit behavior tests use deterministic, independently generated synthetic
fixtures; they do not parse the checked-in V1 query/corpus or historical
report. Tests may hash the historical bytes to verify that the artifact did
not change.

The V2 benchmark first verifies the complete V2 fingerprint from raw bytes,
checks the manifest's file hashes and record counts, and decodes only canonical
development rows (80 queries and 120 chunks). Non-development JSONL rows are
not sent to a JSON decoder or included in an index, ranking, report, or metric
calculation. A development-only mixed-partition check rejects any non-development
record passed to evaluation. V2 structural-validator behavior tests use
generated synthetic fixtures. Its full-dataset path validator is disabled
before any dataset file is opened.

Raw-byte verification preserves these historical artifacts without parsing
their records:

| Artifact | SHA-256 |
| --- | --- |
| V1 dataset | `f9c39f9ef43576aae519c39350031652316029b7d7ff7a291c5c6ac53d8e85e9` |
| V1 report | `a66c1cbbf113e3e0671de707995be6dc8fa730201dabb8ebbedff0795c0ff7c6` |
| V2 dataset | `9e07e8aaaba18d1b1157e76d460e6707acdcea0f3d8b6d8283bafcd21757643e` |
| V2 development report | `979d2bbf2ec50a3fa0c4988c25d053363efd432b020b8b2f5f7bfe9852a09f38` |

## Held-out boundary and limitations

There is no held-out executor or controlled workflow in this branch. The V1
frozen evaluator, V1 metric-contract review command, and V2 full semantic
validator return a stable denial before reading frozen records. Environment
variables and command-line confirmation flags are not treated as proof of
human approval. A future evaluation requires a separately reviewed change
that establishes approval through a trusted platform boundary and independently
verifies its configuration before any data access.

The source repository is public. A person can inspect or copy the records
outside CI, so this is procedural isolation only. Hash checks preserve
integrity evidence; they cannot make exposed data confidential or reverse any
historical exposure.

This branch contains only CI isolation and regression-test changes. It does
not include the Knowledge Decision Gateway implementation, decision policy,
thresholds, benchmark report, or unrelated performance-test changes. The
Gateway commit remains on its existing branch and is not altered here.

## Local verification and rollback

The standard test command remains:

```sh
python -m unittest discover -s tests -v
```

Before running full discovery, inspect any new test or command path that reads
the frozen artifacts. Routine code may use raw-byte fingerprints and may parse
only V2 development records through the dedicated selector. The opaque-line
regression test ensures a non-development line is never passed to the JSON
decoder.

To roll back, revert the isolation commit on its feature branch or close the
replacement pull request after review. Preserve the frozen datasets, reports,
Gateway branch, and original PR #801 history. No provider resource or
production configuration is changed by this documentation and test boundary.
