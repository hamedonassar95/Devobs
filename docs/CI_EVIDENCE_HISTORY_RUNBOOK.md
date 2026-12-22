# Local engineering memory runbook

## Synthetic A → B → C scenario

The fixtures describe invented executions for `example/engineering-memory`.
A has two passing jobs, B has a Build failure with Tests missing, and C
recovers Build and observes Tests again. To exercise the existing
normalizer separately, run
`python3 -m devobs.ci_evidence normalize tests/fixtures/evidence/history_baseline.json`.
The history ingest command accepts that canonical output or the source
envelope used below. Ordinary evidence commands create no database.

```sh
set -e
work=$(mktemp -d)
db="$work/history.db"
fixtures=tests/fixtures/evidence
python3 -m devobs.ci_evidence history init --store "$db"

ingest() {
  python3 -m devobs.ci_evidence history ingest --store "$db" --workflow CI "$fixtures/history_$1.json"
}
a=$(ingest baseline | python3 -c 'import json, sys; print(json.load(sys.stdin)["snapshot_ids"][0])')
b=$(ingest regression | python3 -c 'import json, sys; print(json.load(sys.stdin)["snapshot_ids"][0])')
c=$(ingest recovery | python3 -c 'import json, sys; print(json.load(sys.stdin)["snapshot_ids"][0])')

python3 -m devobs.ci_evidence history list --store "$db" --repository example/engineering-memory --limit 10
python3 -m devobs.ci_evidence history show --store "$db" "$a"
python3 -m devobs.ci_evidence history compare --store "$db" "$a" "$b" --format markdown
python3 -m devobs.ci_evidence history trends --store "$db" "$a" "$b" "$c" --output "$work/trend.json"
python3 -m devobs.ci_evidence history trends --store "$db" "$a" "$b" "$c" --format markdown
ingest baseline
```

Each CLI invocation reopens the store. The A→B comparison reports one
regression and one missing check. B→C reports one recovery and one newly
observed check. There are five distinct workflow job observations.
The last import reports `ALREADY_PRESENT`, zero inserted and one duplicate.
`history_conflict.json` is a separate synthetic observation of A's Build
job with a different outcome. It is intentionally excluded from the trend
above. Import it separately to exercise conflict reporting.

## Query and exit behavior

`list` filters include `--repository`, `--revision`, `--run`, `--attempt`,
`--kind`, `--environment`, `--origin`, `--result`, `--component`, inclusive
`--after` and `--before` source observation times, and `--limit`. Use the
canonical lowercase repository spelling. Component and result must match
the same evidence row. An observation-time filter excludes null times.
Results sort by source observation time descending, with unknown dates last
and ID as a stable tie-breaker. `show` returns the selected snapshot and IDs
of historical execution conflicts. Structured comparison and trend output
uses stdout unless `--output` selects a new file.

| Exit | Meaning |
| --- | --- |
| 0 | Operation completed. Duplicates, historical conflict and regressions are advisory findings. |
| 2 | Invalid command, input, filter or snapshot selection. |
| 3 | Required input file could not be read. |
| 4 | Output failed or the destination already exists. If an ingest committed before a report write failed, rerun the import to recover the IDs idempotently. |
| 6 | Store unavailable, already initialized, read-only for ingestion, or unable to commit a write. |
| 8 | Unsupported history storage or evidence input schema. |
| 9 | Configured SQLite capacity reached. |

## Backup, restore and rollback

Close all processes using the store. For the default rollback-journal
database, verify no journal or WAL sidecar remains before copying.
Copy the closed database byte-for-byte to a new private path. Use
exclusive creation so an existing backup cannot be overwritten.
Restore the copy into a separate location and run `history list` and
`history show` with a known ID. The tests exercise a closed-store copy
and reopen. For a backup of a running database, follow SQLite's online
backup API with an exclusive destination and verify the restored copy.
To roll back the program, revert the feature through a reviewed PR and
keep the SQLite files and original evidence for a supported reader.
There are no automatic data removals or schema downgrades.
[SQLite backup API](https://docs.python.org/3/library/sqlite3.html#sqlite3.Connection.backup)

## Reproducible verification and performance

```sh
python3 -m unittest discover -s tests -p 'test_ci_evidence*.py' -v
python3 -m unittest discover -s tests -v
unshare --user --map-root-user --net python3 -B -m unittest discover -s tests -p 'test_ci_evidence*.py'
for records in 100 1000 10000; do
  unshare --user --map-root-user --net python3 -B -m benchmarks.ci_evidence_history "$records"
done
git diff --check
```

The synthetic benchmark uses two equal-sized snapshots of the same workflow.
Ingestion includes validation and index writes. Query includes listing and
loading the snapshots. Comparison, trend calculation, and rendering are
timed separately. Peak RSS covers the whole process, including fixture
creation. Results depend on machine, filesystem, Python and SQLite.
There are no timing thresholds in unit tests.

**VERIFIED local measurements** taken in a Linux x86-64 Cloud workspace
with Python 3.12.14 and SQLite 3.53.1. Durations are milliseconds.

| Records | Ingest | Query | Compare | Trend | Render JSON + Markdown | SQLite bytes | Peak RSS KiB |
| ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| 100 | 16.15 | 2.88 | 0.39 | 0.59 | 0.31 | 184,320 | 19,176 |
| 1,000 | 191.56 | 18.24 | 3.65 | 5.60 | 1.31 | 1,503,232 | 24,788 |
| 10,000 | 1,773.15 | 196.50 | 38.32 | 62.75 | 13.76 | 14,712,832 | 89,552 |

[Python unittest discovery](https://docs.python.org/3/library/unittest.html#test-discovery)
· [Python sqlite3](https://docs.python.org/3/library/sqlite3.html)
· [Linux unshare](https://man7.org/linux/man-pages/man1/unshare.1.html)
· [Git diff options](https://git-scm.com/docs/git-diff)
