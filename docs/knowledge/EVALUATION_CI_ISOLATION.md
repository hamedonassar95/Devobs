# KI evaluation CI separation

**Status:** local policy implementation; controlled held-out execution remains blocked pending environment verification
**Base revision:** `b09c83cc2b170f2ccbdf65670d0b41a6f683998d`
**Metric contract:** `devobs-rag-metrics-v2.0.0` (`PENDING_HUMAN_REVIEW`)
**Frozen dataset SHA-256:** `f9c39f9ef43576aae519c39350031652316029b7d7ff7a291c5c6ac53d8e85e9`
**Historical report SHA-256:** `a66c1cbbf113e3e0671de707995be6dc8fa730201dabb8ebbedff0795c0ff7c6`

## Purpose and limits

Routine Python CI now invokes `scripts/run_ki_test_suite.py --suite standard`
through the existing reusable Python job. Test classification is checked
against a pinned inventory of **197 test files and 2,211 unittest cases**:
**2,165 standard** and **46 controlled**. Both the sorted test-file list and
test identifiers are SHA-256 pinned. An added, removed, duplicated, malformed,
or unclassified test causes the runner to fail before executing tests until a
review updates the inventory and classification together.

Routine CI verifies the frozen corpus and query files using their exact bytes
only. It does not decode their JSONL records, run the frozen retrieval
evaluator, or recompute held-out metrics. The byte check also verifies the
historical report's fixed checksum without parsing that report. A test patches
the runner's JSON parser to fail if the byte-only integrity check attempts to
decode a record.

The CI matrix still uses its existing check names, required security job,
disposable PostgreSQL RLS job, site contract, local container/Trivy scan,
Terraform validation, and final validation job. The separate bounded
development-split smoke test uses only temporary synthetic records and the
existing retrieval engine. The older KI-3 evaluator suite remains a separate
synthetic fixture under `tests/fixtures/knowledge/retrieval-*`; it is not the
approved 128-query/192-chunk dataset or its held-out split.

## Test classification

| Test source | Routine CI | Controlled suite | Reason |
| --- | --- | --- | --- |
| `tests/test_rag_evaluation_engine.py::RAGEvaluationMetricsTests` | Yes | No | Hand-calculated in-memory metric cases only |
| `tests/test_rag_evaluation_engine.py::RAGEvaluationEngineTests` | No | Yes (20 tests) | Reads the approved corpus/query data and evaluates retrieval, including isolation and CLI behavior |
| `tests/test_synthetic_evaluation.py::SyntheticEvaluationDatasetTests` | No | Yes (24 tests) | Dataset helper loads the checked-in JSONL bytes; validator parses rows even for mutation cases |
| `tests/test_rag_metric_contract.py::PrecisionFeasibilityTests` | Yes | No | Synthetic in-memory query, corpus, and retrieval rows |
| `tests/test_rag_metric_contract.py::VersionedContractTests.test_review_report_does_not_activate_proposed_criteria` | No | Yes | Parses the frozen query/corpus and recomputes report diagnostics |
| `tests/test_rag_metric_contract.py::VersionedContractTests.test_cli_emits_pending_contract_without_rewriting_history` | No | Yes | Runs the default validator CLI, which reads the frozen dataset and report |
| Remaining `test_rag_metric_contract.py` tests | Yes | No | Contract/schema metadata, synthetic metric cases, historical report integrity, or fixed-error behavior; no query/corpus decoding or held-out retrieval |
| `tests/test_knowledge_retrieval_evaluation.py` and other fixture tests | Yes | No | Use independent synthetic fixtures under `tests/fixtures`, not the approved frozen dataset |
| `tests/test_ki_test_suite_isolation.py` | Yes | No | Classification, approval gates, byte-only hashes, workflow contract, and temporary in-memory development fixture |

The runner constructs only the selected test modules. Standard CI does not
import the controlled-only synthetic-dataset validator test module. If test
source containing frozen-data paths or evaluator references starts reading or
evaluating at module import time, static import-scope validation fails closed.
Compiling tests with `compileall` is syntax validation and does not execute
test code or decode evaluation records.

## Workflow trigger audit

| Workflow | Trigger / effect relevant to this change |
| --- | --- |
| `.github/workflows/ci.yml` | Existing `push`, `pull_request`, `workflow_dispatch`, and `workflow_call` triggers remain. The Python job keeps its existing matrix/check name and now selects the standard suite. Push and PR runs use the branch revision. |
| `.github/workflows/reusable-python-ci.yml` | `workflow_call` only. Existing generic `unittest` and `pytest` modes remain; `ki-unittest` is an additional explicit mode used by the repository CI caller. |
| `.github/workflows/controlled-rag-evaluation.yml` | `workflow_dispatch` only. It requires the main branch and `confirm_heldout: true`, enters a named GitHub environment, verifies a reviewer rule and protected-branch-only policy, and only then runs the controlled suite. It has no schedule, push, pull-request, or workflow-run trigger. This workflow was not dispatched. |
| `.github/workflows/one-click-deploy.yml` | Manual dispatch only; its existing main-only and explicit deploy confirmation remain required before it calls CI and production jobs. This task did not dispatch it. |
| `.github/workflows/incident-response.yml` | `workflow_run` for `CI` and `Deployment Health Check` on `main`, plus manual dispatch. Feature-branch push/PR runs do not match its `main` branch filter. Its main-branch failure response does not execute the RAG evaluator. |
| `.github/workflows/ai-provider-circuit-breaker.yml` | `workflow_run` only for the main-branch incident investigator, not for CI or the controlled RAG workflow. |
| `.github/workflows/ai-code-review.yml`, `.github/workflows/pr-agent.yml` | Pull-request review only. Neither runs the RAG test suite. Existing explicit budget/provenance/credential gates were preserved; no AI call was started by this task. |
| `.github/workflows/shellcheck.yml` | Push is restricted to `main`; PR checks require changes matching shell/workflow paths in that file. These changes do not match its PR path filters. |
| AgentDust workflows | Push triggers are restricted to their named test branches and path filters; this feature branch does not match. |
| Scheduled, repository-dispatch, and manually operated workflows | No trigger is caused by a feature-branch push or PR. No manual workflow was dispatched. |

The current `origin/main` still contains the old unrestricted Python unittest
command until this change is reviewed and merged. This branch does not push to
`main`; therefore its feature-branch push and PR checks use the revised standard
runner. No `skip-ci` directive or required-check bypass is used.

## Controlled evaluation approval boundary

The workflow requires all of the following before execution:

1. A manual `workflow_dispatch` on `main` with the explicit boolean
   `confirm_heldout: true` (default `false`).
2. A preflight job checks the environment metadata before any job references
   that environment. A missing environment or missing policy fails before it
   can be implicitly created by a job declaration.
3. GitHub's `rag-heldout-evaluation` environment gate approves the evaluation
   job before its steps start.
4. A second read-only metadata check after reviewer approval confirms at least
   one `required_reviewers` rule, `prevent_self_review: true`, and a
   `protected_branches: true` deployment policy.
5. Runtime checks require `GITHUB_ACTIONS=true`, the dispatch event,
   `refs/heads/main`, the explicit confirmation, and the verified reviewer-rule
   marker.
6. The run is bounded to 30 minutes with only `contents: read` and
   `deployments: read`; actions are SHA-pinned. No deployment, paid API, artifact
   publication, or automatic threshold activation occurs.

**Current environment status: UNVERIFIED / execution BLOCKED.** A read-only
request to `GET /repos/hamedonassar95/Devobs/environments/rag-heldout-evaluation`
returned HTTP 404. A read-only request to the main branch protection endpoint
returned HTTP 403 (`Resource not accessible by integration`). These results do
not establish whether the settings are absent or merely inaccessible. No
environment, branch protection, or repository setting was changed. The workflow
therefore fails before loading the held-out tests unless GitHub later returns
the required reviewer and branch-policy metadata. The workflow was not run or
dispatched during this task.

Before any later controlled run, a repository owner must independently verify
the environment has required reviewers and restricts deployments to protected
branches, confirm `main` is protected, and then provide the separate explicit
dispatch confirmation. A green controlled evaluation does not change the
metric contract's `PENDING_HUMAN_REVIEW` status or grant production authority.

The workflow contract follows GitHub's documentation for
[manual workflow dispatch](https://docs.github.com/en/actions/writing-workflows/choosing-when-your-workflow-runs/events-that-trigger-workflows#workflow_dispatch),
[deployment environments and protection rules](https://docs.github.com/en/actions/how-tos/deploy/configure-and-manage-deployments/manage-environments),
the [Get an environment REST endpoint](https://docs.github.com/en/rest/deployments/environments#get-an-environment),
and [GITHUB_TOKEN permissions](https://docs.github.com/en/actions/security-for-github-actions/security-guides/automatic-token-authentication#permissions-for-the-github_token).

## Verification evidence

Local verification on 2026-11-29 used the Python 3.12 environment and
checksum-pinned repository tools:

| Check | Result |
| --- | --- |
| `python -m unittest tests.test_ki_test_suite_isolation -v` | PASS: 19 tests |
| `python scripts/run_ki_test_suite.py --suite standard` | PASS: 2,165 tests, 37 existing skips; 46 controlled tests were classified but not executed |
| Frozen dataset and historical report integrity | PASS: exact byte hashes above; no JSON decoding by the integrity function |
| `python -m compileall -q scripts tests` | PASS |
| `python scripts/check_action_pins.py` | PASS: 49 workflow/template files |
| Authored workflow lint | PASS: actionlint 1.7.12 over 39 workflows |
| Bandit | PASS: no issues in the existing CI scan scope |
| `pip-audit` on `requirements-dev.lock` and `requirements-api.lock` | PASS: no known vulnerabilities found |
| YAML parse of the two changed workflows and the new controlled workflow | PASS |
| `git diff --check` | PASS |
| Hosted CI and CodeQL on this branch | NOT RUN: no push or PR was made |

The repository environment endpoint returned HTTP 404 and the branch
protection endpoint returned HTTP 403 to the available read-only GitHub
integration; these responses do not establish the actual protection state. A
read-only check of the existing non-secret `DEVOBS_AI_BUDGET_APPROVED`
repository variable also returned HTTP 403. Because the PR workflows include
an optional, explicitly budget-gated AI reviewer, PR creation is withheld until
the owner or an authorized operator can verify that this task will not trigger
billable inference. No secret values were requested or read. The exact local
branch commit is retained for review; hosted CI and CodeQL remain pending.

## Local verification

```sh
python3 -m unittest tests.test_ki_test_suite_isolation -v
python3 scripts/run_ki_test_suite.py --suite standard
python3 scripts/check_action_pins.py
git diff --check
```

Do not run the controlled suite locally or dispatch its workflow as part of
routine verification. The `--suite heldout` mode requires a GitHub Actions
workflow dispatch on `main` and verified environment metadata. Existing Python
CI dependency installation remains through `requirements-api.lock` with hash
verification; this change introduces no package.

## Rollback

Revert this change in a reviewed PR. Keep the controlled workflow disabled from
dispatch until its environment protection is independently verified. Do not
restore a broad `unittest discover -s tests` routine command: it would execute
the frozen held-out evaluator and dataset parser again. The dataset, metric
contract, historical report, P01 gate, AI-9 gate, and Codex runtime gate remain
unchanged.
