# CI quality comparison and trends

The [report v1 schema](../schemas/ci-evidence-trend-v1.schema.json)
defines both comparison and trend JSON. Markdown renders the same
classifications using the evidence engine's literal escaping. Reports
contain source references, classification details, counts, provenance and
limitations. No import timestamp or wall clock appears in these reports.

## What can be compared

Two snapshots must have known repository and revision identities and the
same repository, origin, source kind, environment and required-check scope.
The scope compares logical required selectors after removing revision,
workflow run and attempt bindings. Each snapshot's original policy digest
is retained. Workflow labels must match. Without a label, comparisons
stay within a single known run. A workflow label is a supplied identity
hint. This contract cannot distinguish two workflows that share the label.

An execution counts for one check only when it is uniquely identified in
the snapshot. Multiple jobs sharing a check identity are ambiguous.
The canonical engine's conflicting outcome rules apply within and across
snapshots with matching canonical execution identity. Recorded historical
assessments stay intact. Conflicts are flagged and excluded from comparable
results. Browser engines differ by environment, and browser observations
without a source execution ID cannot establish distinct attempts within
the same revision. Missing timestamps do not prevent explicit comparisons.

| Baseline and candidate | Advisory transition |
| --- | --- |
| PASS to FAIL | REGRESSION |
| FAIL to PASS | RECOVERY |
| PASS to SKIPPED | COVERAGE_LOSS |
| PASS to BLOCKED | EVIDENCE_LOSS |
| FAIL to FAIL | PERSISTENT_FAILURE |
| PASS to PASS | STABLE_PASS |
| Candidate lacks an observed or required check | MISSING |
| Baseline lacks an observation that the candidate supplies | NEW |
| Canonical execution variants disagree | CONFLICT |
| Different scope or ambiguous logical check | INCOMPARABLE |
| Other observed result pairs | INCOMPLETE |
| Underlying execution already compared to itself in a trend | SAME_EXECUTION |

## Counting and chronology

Trends preserve the explicit sequence of snapshot IDs and discard
duplicate IDs. Adjacent selected snapshots form the comparison edges.
Strictly increasing known observation times establish chronology.
Otherwise the report labels its order as user-selected. Neither
commit SHA nor insertion order is used as an execution clock.

The distribution counts distinct execution IDs **per repository, evidence
unit, environment, origin, workflow and policy scope**. Unnamed workflows
are split by run. When that scope has comparable checks and no known
coverage or evidence loss, the rate is PASS divided by PASS plus FAIL.
The rate is null for an empty denominator, zero comparable checks, or
an incomplete or conflicted scope. Skipped, blocked,
pending, cancelled, unknown and conflicted results stay visible outside
the denominator. Missing checks are counted as transitions. They cannot
increase the passing-observation total. The comparable-check count is
the number of transitions in the first six rows of the table. A workflow
job contributes one observation and says nothing about its test count.

Repeated failure analysis groups distinct, unambiguous failed executions
by compatible check and scope. It flags different revisions separately
from different attempts of one run. Duplicated imports and unknown local
execution IDs cannot establish repeated attempts. Recovery after a failure
does not establish flakiness.

## Future advisory use

A future consumer should validate the report version and follow snapshot
and execution references before explaining a failure or requesting
additional evidence. It should cite the revision, scope, provenance and
limitations, retain hypotheses as hypotheses, and leave the recorded
assessment intact. Trend findings grant no execution, merge, cloud,
inference or release authority.
