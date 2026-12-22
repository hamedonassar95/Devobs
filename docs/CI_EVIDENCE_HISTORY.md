# Versioned engineering memory

**VERIFIED source baseline** `5c394ebe5896d8868934d2671b14d17d0741aacd`
contains [PR #869](https://github.com/hamedonassar95/Devobs/pull/869) at
`b481e8d2b0b171653b296a09f416836b16a06927` and
[PR #870](https://github.com/hamedonassar95/Devobs/pull/870) at
`673528c9851d79100f8bc57a5140ca6fb4d54117`.
Mission 06 live acceptance remains **BLOCKED**. The authorized public Devobs
request returned `UNAVAILABLE` after a refused connection and the private
NOOR-AI request returned `DENIED`. These are inherited results. This subsystem
works on supplied evidence and makes no provider calls. [Collector boundaries](CI_EVIDENCE_COLLECTION.md)

## Contracts and relationships

The [snapshot v1 schema](../schemas/ci-evidence-history-v1.schema.json)
references the existing [canonical CI evidence schema](../schemas/ci-evidence-v1.schema.json).
Use the existing normalizer, record IDs, and assessment functions.
A snapshot has one repository, revision, execution environment and canonical
source kind. Workflow jobs carry run and run-attempt IDs. Imported browser
results can carry a source execution ID. Each record already links a logical
check and component (`check_id`) to one execution (`execution_id`) and one
observed variant (`evidence_id`). Comparisons match logical checks only once
their scopes are compatible.

| Input | Stored provenance and assessment |
| --- | --- |
| Canonical batch or supported local source envelope | Canonical `synthetic` remains synthetic. Canonical `user_supplied` becomes history origin `imported`, with the record field kept intact. Local browser execution remains distinguishable via `local:<engine>`. Collection status is `NOT_COLLECTED`. An optional `--policy` is scoped to this snapshot. |
| Saved collector result | Retains collector status, observed and requested attempt, completeness, and the reported origin. A `provider_observed` claim remains unauthenticated. An empty request outcome can have origin `not_observed` and null source revision. When present, the canonical report and original assessment are validated with its recorded required checks. A report that exposes an empty check list cannot establish whether an empty policy was supplied. |

Mixed-scope input is rejected. Normalize separate repositories, workflows,
browser engines or attempts into separate snapshots. Canonical workflow
records may lack a workflow name. Supply a verified name with `--workflow`
when importing that batch. Saved collector results already carry the name.
Imports retain safe canonical data and fixed diagnostics. Unrestricted logs,
headers and provider payloads are excluded. Local storage provides traceability
for supplied claims. It provides no attestation.

## Identity and time

The snapshot ID uses the existing canonical JSON digest utility over all
snapshot content except the ID and local `imported_at`. This includes the
repository, revision, run and attempt, environment, workflow name when
known, provenance, source observations and diagnostics, completeness,
normalized required-check policy, and recorded assessment. Canonical
records and policy selectors have stable order. Input path, JSON key order,
and arrival time have no effect. A duplicate retains its first import time.

`observed_at` is the maximum source observation time when every record in
the snapshot supplies one. It is null for missing source times or no
observations. Individual canonical timestamps remain intact. Import time
records receipt and is never used for chronology.

## Local storage and transaction

Store initialization is explicit. SQLite application ID `0x44455648` and
`user_version=1` identify this store. V1 accepts only its own schema.
Unsupported existing versions fail closed. There is no downgrade or
production migration. Snapshots are immutable. A separate index links
snapshots to canonical executions and enables query filters and conflict
checks without duplicating the full evidence records.

Ingestion validates every document before starting a write transaction.
The snapshot and its index entries commit together. A SQLite write
failure rolls back the entire import. Equivalent inputs produce
`ALREADY_PRESENT` when no rows are added. A batch returns separate inserted
and duplicate counts. `CONFLICT` means observations of the same canonical
execution disagree and the variants were retained. It is an advisory
result, so ingestion can succeed while returning it. Original quality
assessments remain available with historical conflict flags. No comparison
promotes a conflicted execution to a passing check. Canonical conflicts
within a snapshot remain visible even if its source execution ID is
missing. Across unidentified browser executions, differing observations
remain unknown instead of establishing a conflict in one execution.

The main database defaults to 64 MiB. Initialization accepts 64 KiB through
256 MiB, rounded down to 4 KiB pages. On every writable open SQLite's
maximum page count is reapplied. Transaction journal space can be needed
in addition to this file limit. The CLI reads at most 16 MiB of aggregate
input, including up to 32 documents, with a 10,000 record/diagnostic batch
limit. Queries list up to 100 snapshot summaries, and reports can select
up to 32 snapshots and 30,000 canonical records. Limit errors preserve
existing observations. There is no background cleanup or automatic
retention deletion. Reassess capacity explicitly before starting a
separate store. [SQLite transactions](https://www.sqlite.org/lang_transaction.html)
· [SQLite page limits](https://www.sqlite.org/pragma.html#pragma_max_page_count)

Snapshot references and comparison outputs are intended as versioned
inputs to a future advisory layer. See the [comparison policy](CI_EVIDENCE_TRENDS.md)
and [local runbook](CI_EVIDENCE_HISTORY_RUNBOOK.md).
