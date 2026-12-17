# PR Recovery Audit: 17 open PRs (#828-#846)

- Date: 2026-12-16
- Branch: `feature/pr-recovery-audit`
- Base snapshot: `main` @ `a9e4129bbcc17559beeb1e3683d27ad070ebe752`
- Repository: `hamedonassar95/Devobs`
- Audit mode: read-only against existing PRs; no PR was merged, closed, edited, or rebased; no workflow, dataset, evaluator, threshold, secret, cloud, or deployment setting was changed.

## 1. Summary

VERIFIED from the GitHub API and failed-job logs:

- Exactly 17 PRs are open: `#828, #829, #830, #833, #834, #835, #836, #837, #838, #839, #840, #841, #842, #843, #844, #845, #846`.
- All 17 are non-draft, target `main`, report `mergeable=MERGEABLE`, `mergeStateStatus=BLOCKED`, and have no `PENDING` checks.
- No PR is ready for review: 12 are `CI_FAILURE` and 5 are `CODE_DEFECT` (incomplete lock/pin updates inside the PR itself).
- No `MERGE_CONFLICT` was reported by the API for any of the 17 PRs.
- No PR is classified `READY_FOR_REVIEW`, `SECURITY_RISK`, or `DEPENDENCY_BLOCKED` as its primary state.
- Four shared CI root causes affect every PR: pip-audit findings, Trivy container findings, npm-audit findings in the AI Intelligence Console, and the downstream `validate` aggregate. These are not introduced by the individual PR diffs; a docs-only PR (`#840`) fails identically.
- Five PRs have additional PR-specific defects: `#829`, `#830`, `#844`, `#845`, `#846`.
- `#838` partially remediates one shared npm finding (`websocket-driver`) but still fails on `ws`.

Live-state correction to the prior checkpoint: PR `#793` (`fix(knowledge): enforce LF for frozen KI-3 fixtures`) is **MERGED**, not an open Draft PR. VERIFIED: `state=MERGED`, `isDraft=false`, `mergedAt=2026-11-29T09:27:12Z`, merge commit `8eacf9cda8ef91b37f6ede008838acb8e31e7e84`, head `a613c276cd0b335b38e258f68fc2bb200ae0479c`. That merge is an ancestor of the audited base `a9e4129`. This audit does not modify it.

Gates remain unchanged: `P01 BLOCKED/NO-GO`, `AI-9 BLOCKED`, `Codex runtime OPEN`; KI-4 remains NO-GO because Recall@10 is `0.8908` against the `>=0.90` target in `STATE.md`. No threshold, evaluator, hash, label, or dataset was changed here.

Evidence labels used below:

- **VERIFIED** - directly observed in command output, GitHub API metadata, or failed-job logs quoted here.
- **UNVERIFIED** - observed but cause not independently reproduced; stated explicitly where applicable.
- **ASSUMED** - sequencing recommendation requiring owner decision; never presented as a runtime fact.

## 2. Method and tool documentation

Commands used (all read-only against existing PRs):

```text
gh pr list --repo hamedonassar95/Devobs --state open --limit 100 --json number,title,isDraft,headRefName,headRefOid,url,mergeable,mergeStateStatus,statusCheckRollup
gh pr view <number> --repo hamedonassar95/Devobs --json number,title,isDraft,state,headRefOid,url,mergeable,mergeStateStatus,statusCheckRollup,files,commits,author,createdAt,updatedAt
gh run view <run-id> --repo hamedonassar95/Devobs --log-failed
gh run view <run-id> --repo hamedonassar95/Devobs --json databaseId,displayTitle,headSha,status,conclusion,createdAt,event,workflowName,jobs
python scripts/milestone_ledger.py --summary
git status --short; git branch --show-current; git rev-parse HEAD; git rev-parse origin/main
```

Official documentation for the CLI/API behavior relied on:

- `gh pr list`: <https://cli.github.com/manual/gh_pr_list>
- `gh pr view`: <https://cli.github.com/manual/gh_pr_view>
- `gh run view` (including `--log-failed`): <https://cli.github.com/manual/gh_run_view>
- GitHub REST `GET /pulls/{pull_number}` fields `mergeable` and `merge_state_status`: <https://docs.github.com/en/rest/pulls/pulls#get-a-pull-request>
- GitHub REST check runs: <https://docs.github.com/en/rest/checks/runs#list-check-runs-for-a-git-reference>
- Required status checks: <https://docs.github.com/en/repositories/configuring-branches-and-merges-in-your-repository/managing-protected-branches/about-protected-branches#require-status-checks-before-merging>
- `npm audit --audit-level`: <https://docs.npmjs.com/cli/v11/commands/npm-audit>
- Trivy image CLI: <https://trivy.dev/latest/docs/references/configuration/cli/trivy_image/>

Notes:

- `gh api repos/.../actions/jobs/{id}/logs` failed with `the response contains terminal escape sequences; pass --allow-escape-sequences to output it anyway`. The equivalent `gh run view <run-id> --log-failed` was used instead; no log data was altered.
- `python3` is not available as a command in this shell (`Python was not found ... App execution aliases`); `python scripts/milestone_ledger.py --summary` was used and is the exact command reported.

## 3. Shared root causes

### RC-1 - `security`: pip-audit advisory drift

VERIFIED in run `47771888114` (`security` job):

```text
Found 30 known vulnerabilities in 1 package
Name     Version ID              Fix Versions
-------- ------- --------------- ------------
filelock 4.2.4   CVE-2026-144352 4.3.0
...
filelock 4.2.4   CVE-2026-144381 4.3.0
filelock 4.2.4   CVE-2026-144388 4.3.0
##[error]Process completed with exit code 1.
```

Source: `.github/workflows/ci.yml:415-416` runs `pip-audit --requirement requirements-dev.lock` and `pip-audit --requirement requirements-api.lock`. This job fails on all 17 PRs, including docs-only `#840`, so it is a shared baseline/advisory issue, not a diff-introduced defect.

### RC-2 - container build/scan: Trivy high findings

VERIFIED in runs `47771879787` and `49235204993` (`Build, smoke-test and scan one container image`):

```text
FAIL: CRITICAL=0 HIGH=7 MEDIUM=11 LOW=10 UNKNOWN=0 revision=ed5ded1734e3
##[error]Process completed with exit code 1.
```

```text
FAIL: CRITICAL=0 HIGH=7 MEDIUM=11 LOW=10 UNKNOWN=0 revision=65d6943a1ac6
##[error]Process completed with exit code 1.
```

The `revision=` value is the CI checkout revision (`github.sha` for the event, i.e. the PR merge commit on PR runs), not necessarily the PR head SHA listed in the table. Source: `.github/workflows/ci.yml:655-672`. This job fails on all 17 PRs.

### RC-3 - `node-tests`: npm-audit findings in the console

VERIFIED in run `47771879787` (`node-tests` job):

```text
# npm audit report
websocket-driver  <=0.8.2
Severity: critical
...
ws  8.0.0 - 8.22.2
Severity: high
...
2 vulnerabilities (1 high, 1 critical)
To address all issues, run:
  npm audit fix
##[error]Process completed with exit code 1.
```

VERIFIED in run `48322024102` (`#838`, `node-tests` job):

```text
# npm audit report
ws  8.0.0 - 8.22.2
Severity: high
...
1 high severity vulnerability
To address all issues, run:
  npm audit fix
##[error]Process completed with exit code 1.
```

`#838` bumps `websocket-driver` to `0.8.3`, which removes the critical finding, but `ws` still fails. Source: `.github/workflows/ci.yml:263-266`. The job is selected by change analysis; in paired runs it is sometimes `SKIPPED` or `SUCCESS`, but every PR has at least one failing `node-tests` check instance in the rollup.

### RC-4 - `validate`: downstream aggregate failure

VERIFIED in run `47771888114` and peer runs:

```text
##[error]The selected Node guard tests did not succeed: failure
```

```text
##[error]A required validation job did not succeed: python=success node=failure security=failure site=success container_build_scan=failure terraform=success
```

Source: `.github/workflows/ci.yml:776-799`. `validate` re-checks the results of `python-tests`, `node-tests`, `security`, `postgres-rls`, `container_build_scan`, and `terraform-validate`; it is a cascade, not an independent defect.

### RC-5 - baseline drift since 2026-12-01

VERIFIED: main-branch CI run `46561969132` on the same base SHA `a9e4129...` completed `success` on `2026-12-01T02:33:27Z` with `security`, `Build, smoke-test and scan one container image`, `validate`, both Python jobs, `terraform-validate`, and `postgres-rls` all `SUCCESS`. Later PR runs on the same base (2026-12-07 through 2026-12-14) fail with RC-1 through RC-4.

UNVERIFIED: the exact trigger of the change (advisory-feed publication, base-image package drift, or tool-version behavior) was not reproduced locally because dependency installs, workflow triggers, and hosted runtime reproduction are outside this audit's authorization. The docs-only `#840` failure is strong evidence that the shared findings are not caused by the individual dependency diffs.

## 4. All 17 PRs: classification and exact failing jobs

PRs accounted for exactly once: `#828, #829, #830, #833, #834, #835, #836, #837, #838, #839, #840, #841, #842, #843, #844, #845, #846`.

Link labels: `sec` = `security`, `cont` = `Build, smoke-test and scan one container image`, `node` = `node-tests`, `py312`/`py315` = `Python 3.12/3.15 tests / Python validation`, `val` = `validate`. The numeric suffix is the GitHub Actions run ID. Where two runs are listed, both failing instances present in the check rollup are included; the paired run may show that job as `SUCCESS` or `SKIPPED`.

| PR / title | Head | Primary | Secondary | Failing required jobs | PR-specific defect | Overlap group | Repair step |
|---|---|---|---|---|---|---|---|
| [#828](https://github.com/hamedonassar95/Devobs/pull/828) bump aws-actions/configure-aws-credentials from 6.3.1 to | `ed5ded1734e3` | CI_FAILURE | MANUAL_REVIEW | [sec@79787](https://github.com/hamedonassar95/Devobs/actions/runs/47771879787/job/146470007902), [cont@79787](https://github.com/hamedonassar95/Devobs/actions/runs/47771879787/job/146470008016), [node@79787](https://github.com/hamedonassar95/Devobs/actions/runs/47771879787/job/146470283287), [val@79787](https://github.com/hamedonassar95/Devobs/actions/runs/47771879787/job/146472087096) | Shared CI blockers only | W1: #841 | 4a |
| [#829](https://github.com/hamedonassar95/Devobs/pull/829) bump actions/setup-node from 7.1.0 to 7.2.0 | `3768e9474f5e` | CODE_DEFECT | CI_FAILURE, MANUAL_REVIEW | [sec@96288](https://github.com/hamedonassar95/Devobs/actions/runs/47771896288/job/146470060432), [sec@90181](https://github.com/hamedonassar95/Devobs/actions/runs/47771890181/job/146470042004), [cont@96288](https://github.com/hamedonassar95/Devobs/actions/runs/47771896288/job/146470060460), [cont@90181](https://github.com/hamedonassar95/Devobs/actions/runs/47771890181/job/146470042078), [py312@96288](https://github.com/hamedonassar95/Devobs/actions/runs/47771896288/job/146470338576), [py312@90181](https://github.com/hamedonassar95/Devobs/actions/runs/47771890181/job/146470570062), [py315@96288](https://github.com/hamedonassar95/Devobs/actions/runs/47771896288/job/146470338608), [py315@90181](https://github.com/hamedonassar95/Devobs/actions/runs/47771890181/job/146470570024), [node@90181](https://github.com/hamedonassar95/Devobs/actions/runs/47771890181/job/146470569673), [val@96288](https://github.com/hamedonassar95/Devobs/actions/runs/47771896288/job/146472118723), [val@90181](https://github.com/hamedonassar95/Devobs/actions/runs/47771890181/job/146473083538) | Pin mismatch: workflow uses `actions/setup-node@8fccf151e3ba8038c300f83b40c8fd1e94f9c5ce`; test expects `949feb2413d6458794dcd2491c4babbbce0c15c1`. | W2: #843 | 4b |
| [#830](https://github.com/hamedonassar95/Devobs/pull/830) bump cryptography from 50.0.2 to 51.0.1 | `73e15da4896e` | CODE_DEFECT | CI_FAILURE | [sec@63845](https://github.com/hamedonassar95/Devobs/actions/runs/47771963845/job/146470275611), [sec@48044](https://github.com/hamedonassar95/Devobs/actions/runs/47771948044/job/146470226778), [cont@63845](https://github.com/hamedonassar95/Devobs/actions/runs/47771963845/job/146470275568), [cont@48044](https://github.com/hamedonassar95/Devobs/actions/runs/47771948044/job/146470226641), [py312@63845](https://github.com/hamedonassar95/Devobs/actions/runs/47771963845/job/146471827281), [py312@48044](https://github.com/hamedonassar95/Devobs/actions/runs/47771948044/job/146470319098), [py315@63845](https://github.com/hamedonassar95/Devobs/actions/runs/47771963845/job/146471827309), [py315@48044](https://github.com/hamedonassar95/Devobs/actions/runs/47771948044/job/146470319132), [node@48044](https://github.com/hamedonassar95/Devobs/actions/runs/47771948044/job/146470318590), [val@63845](https://github.com/hamedonassar95/Devobs/actions/runs/47771963845/job/146473740056), [val@48044](https://github.com/hamedonassar95/Devobs/actions/runs/47771948044/job/146472698503) | `cryptography==51.0.1` in `requirements-api.txt` absent from `requirements-api.lock` (still `50.0.2`). | P1: #845,#846 | 4c |
| [#833](https://github.com/hamedonassar95/Devobs/pull/833) bump lucide-react from 1.82.0 to 1.87.0 in /apps/ai-intell | `d0e998693282` | CI_FAILURE | none | [sec@59370](https://github.com/hamedonassar95/Devobs/actions/runs/47772459370/job/146471837331), [cont@59370](https://github.com/hamedonassar95/Devobs/actions/runs/47772459370/job/146471837413), [node@59370](https://github.com/hamedonassar95/Devobs/actions/runs/47772459370/job/146473125595), [val@59370](https://github.com/hamedonassar95/Devobs/actions/runs/47772459370/job/146475308457) | Shared CI blockers only | N1: #833-#838 | 4d |
| [#834](https://github.com/hamedonassar95/Devobs/pull/834) bump vite from 8.4.0 to 8.4.1 in /apps/ai-intelligence-con | `99c3aebff2e5` | CI_FAILURE | none | [sec@94884](https://github.com/hamedonassar95/Devobs/actions/runs/47772494884/job/146471950456), [cont@94884](https://github.com/hamedonassar95/Devobs/actions/runs/47772494884/job/146471950917), [node@94884](https://github.com/hamedonassar95/Devobs/actions/runs/47772494884/job/146473074808), [val@94884](https://github.com/hamedonassar95/Devobs/actions/runs/47772494884/job/146474939027) | Shared CI blockers only | N1: #833-#838 | 4d |
| [#835](https://github.com/hamedonassar95/Devobs/pull/835) bump autoprefixer from 10.7.0 to 10.7.1 in /apps/ai-intell | `a1fafe0fc661` | CI_FAILURE | none | [sec@17435](https://github.com/hamedonassar95/Devobs/actions/runs/47772517435/job/146472027242), [cont@17435](https://github.com/hamedonassar95/Devobs/actions/runs/47772517435/job/146472027225), [node@17435](https://github.com/hamedonassar95/Devobs/actions/runs/47772517435/job/146473960914), [val@17435](https://github.com/hamedonassar95/Devobs/actions/runs/47772517435/job/146476213111) | Shared CI blockers only | N1: #833-#838 | 4d |
| [#836](https://github.com/hamedonassar95/Devobs/pull/836) bump @google/genai from 3.6.1 to 3.7.0 in /apps/ai-intelli | `83c8bc058435` | CI_FAILURE | none | [sec@31681](https://github.com/hamedonassar95/Devobs/actions/runs/47772531681/job/146472073368), [cont@31681](https://github.com/hamedonassar95/Devobs/actions/runs/47772531681/job/146472073192), [node@31681](https://github.com/hamedonassar95/Devobs/actions/runs/47772531681/job/146474012412), [val@31681](https://github.com/hamedonassar95/Devobs/actions/runs/47772531681/job/146476311930) | Shared CI blockers only | N1: #833-#838 | 4d |
| [#837](https://github.com/hamedonassar95/Devobs/pull/837) bump @vitejs/plugin-react from 6.3.0 to 6.3.1 in /apps/ai- | `68cc3c0c49d6` | CI_FAILURE | none | [sec@46852](https://github.com/hamedonassar95/Devobs/actions/runs/47772546852/job/146472122946), [cont@46852](https://github.com/hamedonassar95/Devobs/actions/runs/47772546852/job/146472123454), [node@46852](https://github.com/hamedonassar95/Devobs/actions/runs/47772546852/job/146472387188), [val@46852](https://github.com/hamedonassar95/Devobs/actions/runs/47772546852/job/146475413903) | Shared CI blockers only | N1: #833-#838 | 4d |
| [#838](https://github.com/hamedonassar95/Devobs/pull/838) bump websocket-driver from 0.7.5 to 0.8.3 in /apps/ai-inte | `1251e89f28ad` | CI_FAILURE | PARTIAL_FIX | [sec@24102](https://github.com/hamedonassar95/Devobs/actions/runs/48322024102/job/148366843371), [cont@24102](https://github.com/hamedonassar95/Devobs/actions/runs/48322024102/job/148366843456), [node@24102](https://github.com/hamedonassar95/Devobs/actions/runs/48322024102/job/148366999219), [val@24102](https://github.com/hamedonassar95/Devobs/actions/runs/48322024102/job/148369596513) | Shared CI blockers only; partial websocket-driver fix, `ws` still fails | N1: #833-#838 | 4d |
| [#839](https://github.com/hamedonassar95/Devobs/pull/839) bump cross-spawn from 7.0.6 to 7.1.2 in /tests/firebase-em | `ea5e07a6099a` | CI_FAILURE | none | [sec@51341](https://github.com/hamedonassar95/Devobs/actions/runs/48738451341/job/151206433318), [sec@43635](https://github.com/hamedonassar95/Devobs/actions/runs/48738443635/job/150676129708), [cont@51341](https://github.com/hamedonassar95/Devobs/actions/runs/48738451341/job/151206471505), [cont@43635](https://github.com/hamedonassar95/Devobs/actions/runs/48738443635/job/150676177492), [node@43635](https://github.com/hamedonassar95/Devobs/actions/runs/48738443635/job/150676132192), [val@51341](https://github.com/hamedonassar95/Devobs/actions/runs/48738451341/job/151206596774), [val@43635](https://github.com/hamedonassar95/Devobs/actions/runs/48738443635/job/150676229215) | Shared CI blockers only | none | 4e |
| [#840](https://github.com/hamedonassar95/Devobs/pull/840) docs: project portfolio baseline | `bbf5712b863f` | CI_FAILURE | MANUAL_REVIEW | [sec@17487](https://github.com/hamedonassar95/Devobs/actions/runs/49154517487/job/151230947512), [sec@83531](https://github.com/hamedonassar95/Devobs/actions/runs/49154483531/job/151225248643), [cont@17487](https://github.com/hamedonassar95/Devobs/actions/runs/49154517487/job/151230949143), [cont@83531](https://github.com/hamedonassar95/Devobs/actions/runs/49154483531/job/151225251365), [node@83531](https://github.com/hamedonassar95/Devobs/actions/runs/49154483531/job/151225286050), [val@17487](https://github.com/hamedonassar95/Devobs/actions/runs/49154517487/job/151231130567), [val@83531](https://github.com/hamedonassar95/Devobs/actions/runs/49154483531/job/151225388455) | Shared CI blockers only; docs content still needs human review | none | 4f |
| [#841](https://github.com/hamedonassar95/Devobs/pull/841) bump aws-actions/amazon-ecr-login from 2.2.0 to 2.2.1 | `b3c201f20818` | CI_FAILURE | MANUAL_REVIEW | [sec@62714](https://github.com/hamedonassar95/Devobs/actions/runs/49235062714/job/151467839011), [sec@52571](https://github.com/hamedonassar95/Devobs/actions/runs/49235052571/job/151467805606), [cont@62714](https://github.com/hamedonassar95/Devobs/actions/runs/49235062714/job/151467838835), [cont@52571](https://github.com/hamedonassar95/Devobs/actions/runs/49235052571/job/151467805776), [node@52571](https://github.com/hamedonassar95/Devobs/actions/runs/49235052571/job/151467854682), [val@62714](https://github.com/hamedonassar95/Devobs/actions/runs/49235062714/job/151469592529), [val@52571](https://github.com/hamedonassar95/Devobs/actions/runs/49235052571/job/151469312403) | Shared CI blockers only | W1: #828 | 4a |
| [#842](https://github.com/hamedonassar95/Devobs/pull/842) bump anthropics/claude-code-action from 1.0.290 to 1.0.296 | `5a5d854322e9` | CI_FAILURE | MANUAL_REVIEW | [sec@89455](https://github.com/hamedonassar95/Devobs/actions/runs/49235089455/job/151467924172), [sec@76277](https://github.com/hamedonassar95/Devobs/actions/runs/49235076277/job/151467881498), [cont@89455](https://github.com/hamedonassar95/Devobs/actions/runs/49235089455/job/151467923906), [cont@76277](https://github.com/hamedonassar95/Devobs/actions/runs/49235076277/job/151467881444), [node@76277](https://github.com/hamedonassar95/Devobs/actions/runs/49235076277/job/151467931780), [val@89455](https://github.com/hamedonassar95/Devobs/actions/runs/49235089455/job/151470077621), [val@76277](https://github.com/hamedonassar95/Devobs/actions/runs/49235076277/job/151469697669) | Shared CI blockers only | none | 4g |
| [#843](https://github.com/hamedonassar95/Devobs/pull/843) bump github/gh-aw-actions/setup from 1.4.0 to 1.4.8 | `95b83021437c` | CI_FAILURE | MANUAL_REVIEW | [sec@97372](https://github.com/hamedonassar95/Devobs/actions/runs/49235097372/job/151467949118), [sec@89222](https://github.com/hamedonassar95/Devobs/actions/runs/49235089222/job/151467923472), [cont@97372](https://github.com/hamedonassar95/Devobs/actions/runs/49235097372/job/151467949096), [cont@89222](https://github.com/hamedonassar95/Devobs/actions/runs/49235089222/job/151467923199), [node@89222](https://github.com/hamedonassar95/Devobs/actions/runs/49235089222/job/151468048902), [val@97372](https://github.com/hamedonassar95/Devobs/actions/runs/49235097372/job/151470374135), [val@89222](https://github.com/hamedonassar95/Devobs/actions/runs/49235089222/job/151469721118) | Shared CI blockers only | W2: #829 | 4b |
| [#844](https://github.com/hamedonassar95/Devobs/pull/844) bump pip from 26.3 to 26.3.1 | `b54e0c9ed3a0` | CODE_DEFECT | CI_FAILURE | [sec@79322](https://github.com/hamedonassar95/Devobs/actions/runs/49235179322/job/151468220205), [sec@68674](https://github.com/hamedonassar95/Devobs/actions/runs/49235168674/job/151468185645), [cont@79322](https://github.com/hamedonassar95/Devobs/actions/runs/49235179322/job/151468220153), [cont@68674](https://github.com/hamedonassar95/Devobs/actions/runs/49235168674/job/151468185483), [py312@79322](https://github.com/hamedonassar95/Devobs/actions/runs/49235179322/job/151468367640), [py312@68674](https://github.com/hamedonassar95/Devobs/actions/runs/49235168674/job/151468585719), [py315@79322](https://github.com/hamedonassar95/Devobs/actions/runs/49235179322/job/151468367663), [py315@68674](https://github.com/hamedonassar95/Devobs/actions/runs/49235168674/job/151468585784), [node@68674](https://github.com/hamedonassar95/Devobs/actions/runs/49235168674/job/151468585227), [val@79322](https://github.com/hamedonassar95/Devobs/actions/runs/49235179322/job/151470947088), [val@68674](https://github.com/hamedonassar95/Devobs/actions/runs/49235168674/job/151471428332) | `pip==26.3.1` in `requirements-dev.txt` absent from `requirements-dev.lock` (still `26.3`). | P1: lock family | 4c |
| [#845](https://github.com/hamedonassar95/Devobs/pull/845) bump opentelemetry-sdk from 1.45.2 to 1.46.1 | `1c4420200efb` | CODE_DEFECT | CI_FAILURE | [sec@88997](https://github.com/hamedonassar95/Devobs/actions/runs/49235188997/job/151468252070), [sec@81934](https://github.com/hamedonassar95/Devobs/actions/runs/49235181934/job/151468228325), [cont@88997](https://github.com/hamedonassar95/Devobs/actions/runs/49235188997/job/151468252007), [cont@81934](https://github.com/hamedonassar95/Devobs/actions/runs/49235181934/job/151468228345), [py312@88997](https://github.com/hamedonassar95/Devobs/actions/runs/49235188997/job/151469488517), [py312@81934](https://github.com/hamedonassar95/Devobs/actions/runs/49235181934/job/151468666769), [py315@88997](https://github.com/hamedonassar95/Devobs/actions/runs/49235188997/job/151469488577), [py315@81934](https://github.com/hamedonassar95/Devobs/actions/runs/49235181934/job/151468666786), [node@81934](https://github.com/hamedonassar95/Devobs/actions/runs/49235181934/job/151468666522), [val@88997](https://github.com/hamedonassar95/Devobs/actions/runs/49235188997/job/151471442645), [val@81934](https://github.com/hamedonassar95/Devobs/actions/runs/49235181934/job/151471463098) | `opentelemetry-sdk==1.46.1` in `requirements-api.txt` absent from `requirements-api.lock` (still `1.45.2`). | P1: #830,#846 | 4c |
| [#846](https://github.com/hamedonassar95/Devobs/pull/846) bump opentelemetry-exporter-otlp-proto-http from 1.45.2 to | `6e9edfe3df0c` | CODE_DEFECT | CI_FAILURE | [sec@04993](https://github.com/hamedonassar95/Devobs/actions/runs/49235204993/job/151468304808), [sec@98052](https://github.com/hamedonassar95/Devobs/actions/runs/49235198052/job/151468282054), [cont@04993](https://github.com/hamedonassar95/Devobs/actions/runs/49235204993/job/151468304874), [cont@98052](https://github.com/hamedonassar95/Devobs/actions/runs/49235198052/job/151468282087), [py312@04993](https://github.com/hamedonassar95/Devobs/actions/runs/49235204993/job/151468782749), [py312@98052](https://github.com/hamedonassar95/Devobs/actions/runs/49235198052/job/151468436550), [py315@04993](https://github.com/hamedonassar95/Devobs/actions/runs/49235204993/job/151468782808), [py315@98052](https://github.com/hamedonassar95/Devobs/actions/runs/49235198052/job/151468436474), [node@98052](https://github.com/hamedonassar95/Devobs/actions/runs/49235198052/job/151468436176), [val@04993](https://github.com/hamedonassar95/Devobs/actions/runs/49235204993/job/151470664666), [val@98052](https://github.com/hamedonassar95/Devobs/actions/runs/49235198052/job/151470844656) | `opentelemetry-exporter-otlp-proto-http==1.46.1` in `requirements-api.txt` absent from `requirements-api.lock` (still `1.45.2`). | P1: #830,#845 | 4c |

Note on the PR-specific Python failures (VERIFIED): all five show `Ran 2325 tests` and `FAILED (failures=1, skipped=38)`.

- `#829`: `FAIL: test_actions_are_pinned_and_checkout_cannot_persist_credentials (test_portfolio_ai7_manual_workflow...)` at `tests/test_portfolio_ai7_manual_workflow.py:69`; expected pin `949feb...`, actual `8fccf...`.
- `#830`, `#844`, `#845`, `#846`: `FAIL: test_api_and_security_locks_cover_direct_dependencies_with_hashes (test_python_dependency_automation...)` at `tests/test_python_dependency_automation.py:46`; the changed direct version is missing from the corresponding hash lock.

Classification counts: `CI_FAILURE = 12` (`#828, #833-#840, #841-#843`), `CODE_DEFECT = 5` (`#829, #830, #844, #845, #846`); all other primary classes `= 0`. `MANUAL_REVIEW` is secondary for `#828, #829, #840, #841, #842, #843`.

## 5. Overlap and dependency graph

VERIFIED file overlaps from the PR `files` lists:

- **W1**: `#828` and `#841` both change `.github/workflows/aws.yml`.
- **W2**: `#829` and `#843` share five `.github/workflows/*.lock.yml` files; `#829` additionally changes `.github/workflows/ci.yml` and `.github/workflows/copilot-inference-smoke.yml`.
- **P1**: `#830`, `#845`, `#846` all change `requirements-api.txt`; `#844` changes `requirements-dev.txt`. All four need corresponding `*.lock` regeneration, which also addresses RC-1 (`filelock 4.2.4 -> 4.3.0`).
- **N1**: `#833-#837` change `apps/ai-intelligence-console/package.json` and `package-lock.json`; `#838` changes the same `package-lock.json`. This group directly intersects RC-3.
- **F1**: `#839` changes only `tests/firebase-emulator/package-lock.json`; no file overlap with the other 16, but its `node-tests` failure still comes from RC-3.
- **Docs**: `#840` changes `README.md` and `docs/portfolio/PROJECT_PORTFOLIO_BASELINE.md`; no file overlap.

No API-reported merge conflicts exist, so these are sequencing overlaps, not blocking conflicts. ASSUMED: consolidating each overlap group is lower-risk than merging six near-identical lock refreshes independently; owner decision required.

## 6. Dependency-aware repair sequence (acyclic)

Roots first, then dependents. No root depends on any of the 17 open PRs, and no cycle is introduced.

0. **Freeze merges.** Keep all 17 blocked until shared CI is green on a reviewed base. No auto-merge, no force-push, no workflow weakening.
1. **Root R1 - Python locks (unblocks RC-1 and the five CODE_DEFECT PRs).** In a new owner-authorized PR based on reviewed `a9e4129`, regenerate `requirements-api.lock` and `requirements-dev.lock` with hashes for `filelock 4.3.0`, `cryptography 51.0.1`, `pip 26.3.1`, `opentelemetry-sdk 1.46.1`, and `opentelemetry-exporter-otlp-proto-http 1.46.1`. This is a repo-level fix, so it does not depend on `#830/#844/#845/#846`.
2. **Root R2 - console npm audit (unblocks RC-3).** Refresh `apps/ai-intelligence-console/package-lock.json` so `npm audit --audit-level=high` passes without lowering the audit level; preserve `#838`'s `websocket-driver 0.8.3` and add the `ws` fix. Independent of R1.
3. **Root R3 - container image/scan (unblocks RC-2).** In a separate reviewed change, update the scanned base image packages or the SBOM evidence path so `HIGH=7` is cleared without `--ignore-unfixed` or a policy weakening. Independent of R1 and R2.
4. **Rebase dependent PRs in this order:**
   - **4a (W1):** keep `#828`, then rebase `#841` (or merge one consolidated AWS-actions PR).
   - **4b (W2):** keep `#843`, then rebase `#829` after updating `tests/test_portfolio_ai7_manual_workflow.py` to the intended immutable `actions/setup-node` pin. Do not weaken the pin test.
   - **4c (P1):** after R1, consolidate `#830/#845/#846` into one `requirements-api.txt` PR and `#844` into the dev-lock PR; close or retitle duplicates only with owner approval.
   - **4d (N1):** after R2, consolidate `#833-#838` into one console dependency PR, retaining `#838`'s security fix.
   - **4e (F1):** rebase `#839` after R2; its own file is independent but its required `node-tests` check is not.
   - **4f (docs):** rebase `#840` after shared CI is green; complete human content review.
   - **4g (workflow action):** re-review `#842` after shared CI is green; its action bump is unrelated to the other overlaps.
5. **Re-run full CI** for every rebased PR; only PRs with all required checks green may be relabeled `READY_FOR_REVIEW`.
6. **Owner gate:** any merge requires explicit approval of the reviewed SHA and scope. No merge, deploy, cloud change, or release-gate promotion is authorized by this audit.

## 7. Checks that could not run / limits

- Hosted CI was not reproduced locally: dependency installs, workflow triggers, and runtime writes are outside the authorization for this audit and the KI-3 constraints.
- `python3` alias is unavailable in this shell; `python scripts/milestone_ledger.py --summary` was used instead.
- `gh api .../actions/jobs/{id}/logs` could not be consumed due to terminal escape sequences; `gh run view --log-failed` was used. No log content was modified.
- The exact trigger of RC-1 through RC-3 drift is UNVERIFIED; only the failing outputs and the earlier green main baseline are verified.
- The full repository test suite was not run; only the milestone-ledger summary and Git hygiene checks were executed locally.
- Hosted CI/CodeQL results for the already-merged KI-3 PR `#793` were not re-collected here; its merge state was re-verified via the GitHub API.

## 8. Verification recorded

At audit time:

```text
$ git branch --show-current
feature/pr-recovery-audit
$ git rev-parse HEAD
a9e4129bbcc17559beeb1e3683d27ad070ebe752
$ git rev-parse origin/main
a9e4129bbcc17559beeb1e3683d27ad070ebe752
$ git status --short
(empty before this report was created)
$ python scripts/milestone_ledger.py --summary
{"gate_statuses": {"ai9-detection-quality": "BLOCKED", "codex-agent-runtime-acceptance": "OPEN", "p01-managed-saas": "BLOCKED"}, "latest_pr": 823, "merged_milestones": 351, "open_gates": 3, "repository": "hamedonassar95/Devobs"}
```

The staged change for this audit contains only `docs/audits/PR_RECOVERY_AUDIT.md`. No existing PR was modified; no `.github/`, `docs/knowledge/`, `scripts/evaluate_knowledge_retrieval.py`, threshold, hash, label, secret, cloud, or deployment file is part of this change.


---

## 9. Live reconciliation addendum — 2026-12-17

This addendum supersedes the earlier open-PR count and status snapshot above. The original audit remains historical evidence for its 2026-12-16 base; do not interpret its 17-PR inventory as current.

### Current repository baseline

- **VERIFIED:** `main` is at `ccd856ef0fec8b6039eabc07daece77684d9d198`, following the merge of PR #850.
- **VERIFIED:** PR #848 was merged at `6ddd59cf40675fc748bcb92d145a9eb4f3a1a9d0` from reviewed head `c03c8b85694072e4e4c8f46e60581e44ee7118d2`. Its exact-head CI passed; Python lock audits and container build/smoke/SBOM/Trivy were successful with one MEDIUM finding retained. No image publication or production release occurred.
- **VERIFIED:** PR #850 was merged at `ccd856ef0fec8b6039eabc07daece77684d9d198`. Main push CI run [49926373019](https://github.com/hamedonassar95/Devobs/actions/runs/49926373019) completed successfully.
- **VERIFIED:** the current ledger contains 352 milestones and its latest recorded PR is #848. The tests still had hard-coded 351 / #823 expectations; these were stale assertions, not a reason to change the ledger.

### Current open PR inventory

The live GitHub search returned 15 open PRs: #828, #829, #833, #834, #835, #836, #837, #838, #839, #840, #841, #842, #843, #847, and #851. The prior audit's #830–#832 and #844–#846 are no longer in the open set; their current terminal states must be read from GitHub before recording them as merged or closed.

### Remediation work and fresh evidence

- **#828 — VERIFIED patch applied:** `tests/test_milestone_ledger.py` now derives the expected milestone count and latest PR from the fixture instead of fixed historical numbers. New CI run [49930089227](https://github.com/hamedonassar95/Devobs/actions/runs/49930089227) was in progress at this snapshot on head `0f97ae47a7070cc06f81838680bb4e39e0cd223b`.
- **#829 — VERIFIED patch applied:** `tests/test_portfolio_ai7_manual_workflow.py` now expects the immutable `actions/setup-node` v7.2.0 SHA `8fccf151e3ba8038c300f83b40c8fd1e94f9c5ce`, matching the workflow update. The same milestone-summary assertion was made fixture-relative. CI run [49930113995](https://github.com/hamedonassar95/Devobs/actions/runs/49930113995) was in progress on head `c5da105213633f28264919c3f6258435268e8267`. The branch is one base commit behind current main; no merge decision is recorded.
- **#851 — VERIFIED patch applied:** `tests/test_milestone_ledger.py` now derives expectations from the ledger fixture, addressing the 54 repeated stale-count failures seen in the prior run. New CI run [49930077817](https://github.com/hamedonassar95/Devobs/actions/runs/49930077817) was in progress on head `3c5303bfdc09eb48e17a5be07964b6f0334f5007`. Security, container, PostgreSQL, Terraform, site-contract and change-impact jobs had completed successfully; Node and Python jobs were still running. The AI review workflow explicitly reported that paid AI review was skipped because budget approval was absent; no AI review is claimed.
- **#839, #841, #842, #843 — rebase requested:** an `@dependabot rebase` comment was posted to each PR. No new head SHA or rebase completion was yet observed. #841–#843 had prior successful CI on their earlier heads; those results do not replace a fresh run after a rebase.
- **#833–#838 — BLOCKED pending console security remediation:** these PRs overlap on the console package manifests/lockfile. #838 only upgrades `websocket-driver`; its old CI still reported the vulnerable `ws` dependency. PR #851 combines the driver/extension update with `ws@8.23.0`. Do not merge the overlapping PRs independently or merge #838 as a substitute for #851.
- **#840 — MANUAL REVIEW REQUIRED:** its portfolio baseline is dated 2026-12-13 and includes ledger/open-PR metadata that is now stale. It needs a refreshed evidence snapshot and content review before merge.
- **#847 — this audit PR:** remains Draft and unmerged. Its previous CI success applies to its previous head only; this addendum requires a fresh CI run.
- **#828/#829/#851:** keep all three unmerged until their latest exact-head CI runs complete and logs are reviewed.

### Current gate and approval boundaries

- P01 remains **BLOCKED / NO-GO**; AI-9 remains **BLOCKED**; Codex runtime remains **OPEN**.
- No PR merge, deployment, paid AI inference, cloud action, secret/IAM change, release-gate promotion, or production action is authorized by this addendum.
- CI results marked in progress are not passes. A skipped AI review is not a successful AI review. A prior head's green CI is not evidence for a newer head.
- The next review action is to inspect exact-head results for #828, #829 and #851, then rebase and re-run only the remaining stale Dependabot PRs whose dependencies are not superseded by #851.


---

## 10. Follow-up reconciliation — latest observed GitHub state

This section supersedes any earlier head-SHA or run-status snapshot in sections 1 and 9 where they conflict. It does not claim that queued or running checks have passed.

### PRs with fresh CI evidence

| PR | Current head | Latest CI run | Observed result | Disposition |
|---|---|---:|---|---|
| #851 | `3c5303bfdc09eb48e17a5be07964b6f0334f5007` | [49930077817](https://github.com/hamedonassar95/Devobs/actions/runs/49930077817) | SUCCESS | Security fix validated; awaiting owner merge approval |
| #828 | `243993e0f6ce1b3361281aeb99178b4eb7844907` | [49931485701](https://github.com/hamedonassar95/Devobs/actions/runs/49931485701) | QUEUED | Branch was refreshed; title corrected to match configure-aws-credentials v6.3.3 |
| #829 | `1faedd4517369b3fdebce9cc9d181c5be135c3af` | [49930913149](https://github.com/hamedonassar95/Devobs/actions/runs/49930913149) | IN PROGRESS | setup-node v7.2.0 SHA contract and fixture-relative ledger assertion updated |
| #839 | `f3555e3f3714dc70730ea977b563d2177f53894b` | [49930665088](https://github.com/hamedonassar95/Devobs/actions/runs/49930665088) | QUEUED | Cross-spawn update; Node and core checks observed passing before queue state |
| #840 | `75df15149941bc025059db62e77b669513ee5259` | [49931013125](https://github.com/hamedonassar95/Devobs/actions/runs/49931013125) | IN PROGRESS | Exact branch delta against current main is README.md plus docs/portfolio/PROJECT_PORTFOLIO_BASELINE.md; historical file-list output included changes already present on main |
| #841 | `e9f3d6afbf6104f008ea6b6765c29beab162fe2b` | [49930622606](https://github.com/hamedonassar95/Devobs/actions/runs/49930622606) | QUEUED | amazon-ecr-login v2.2.1 full-SHA pin |
| #842 | `b2020b9b875592ba9220a2059253a056191062ea` | [49930948262](https://github.com/hamedonassar95/Devobs/actions/runs/49930948262) | IN PROGRESS | claude-code-action v1.0.298 full-SHA pin |
| #843 | `9e8b17cd1a299770cc9a10a03ec4b7128f671903` | [49930978062](https://github.com/hamedonassar95/Devobs/actions/runs/49930978062) | IN PROGRESS | gh-aw-actions/setup v1.4.9 full-SHA updates across lock workflows |
| #847 | `10edb9b55ba1adaf07a97e17c4a4c53b0f189728` | [49930592997](https://github.com/hamedonassar95/Devobs/actions/runs/49930592997) | SUCCESS | This audit PR remains Draft; no merge approval |

### Security and dependency consolidation

- **VERIFIED:** #851's exact-head CI passed. Python 3.12 and 3.15 each completed 2,326 tests with 38 skips; npm audit reported 0 vulnerabilities; pip-audit reported no known vulnerabilities in both Python lock files; Trivy reported `CRITICAL=0 HIGH=0 MEDIUM=1 LOW=0 UNKNOWN=0`. The remaining MEDIUM finding is retained and visible.
- **VERIFIED:** #851's AI Code Review workflow completed successfully. The separate Optional PR-Agent review was skipped; no billable AI review is claimed.
- **BLOCKED:** #833–#837 retain old failed CI runs and diverged from current main by two commits. Their changes are separate console dependency bumps; rerun/rebase them only after the #851 security dependency fix is merged, to avoid validating them against a vulnerable base.
- **SUPERSEDED / REVIEW:** #838 only updates `websocket-driver` and does not include the `ws@8.23.0` remediation. #851 includes both `websocket-driver@0.8.3`, `websocket-extensions@0.3.0`, and `ws@8.23.0`; do not merge #838 independently.
- **VERIFIED:** #828's current diff updates `aws-actions/configure-aws-credentials` to v6.3.3 at full commit SHA `789683517d297d8e6dae7a179e3ab5483a61a739`. The PR title was corrected from v6.3.2 to v6.3.3 to match the actual diff.
- **VERIFIED:** #829 updates all observed setup-node v7.1.0 references to the v7.2.0 immutable SHA `8fccf151e3ba8038c300f83b40c8fd1e94f9c5ce`; its latest CI has not yet completed.

### Branch and approval boundaries

- Current `main` remains `ccd856ef0fec8b6039eabc07daece77684d9d198`; no direct write to main occurred.
- PR #851, #828, #829, #839–#843 and #847 remain open and unmerged in the latest observed metadata.
- No deployment, image publication, production release, secret/IAM mutation, cloud activation, or paid AI inference was performed.
- Do not merge #851 or any other PR based solely on this report. Exact-head CI success is technical evidence, not owner merge approval.
