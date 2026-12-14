# Write path and disk I/O

Id: write-path. Version: 2. Applies to: anything that persists data:
daemons, services, apps with local stores, CLIs that keep a cache or
database. Not stateless tools.

## Question

How many bytes and how many syncs does one unit of work cost on disk,
and how fast does the product's storage grow?

## Why it matters

Write amplification is invisible in a functional test: the row is
there either way. On a laptop it costs SSD wear, battery and I/O
contention with everything else; in storage it shows up weeks later as
a database the owner has to delete. A product that writes a 4 KiB page
and an fsync per five-second sample does several gigabytes a day for a
few megabytes of data.

## Measurement

Define the **unit of work** first (one sample, one request, one
indexed file, one job) and count units during the run. Run the release
binary beside the installed one, against a copy of its data, for at
least 30 minutes under typical load; three runs for the spread.

| Number | How (macOS, no sudo) |
|---|---|
| Bytes written per unit | Process disk-write counter (`proc_pid_rusage` `ri_diskio_byteswritten`; Loadmon `GET /v1/processes/{id}/samples` or `/v1/workloads/{key}/series`), divided by units |
| Syncs per unit | Count `fsync`/`F_FULLFSYNC`/commit calls with a counter in the code or a debug log; SQLite: one per transaction in WAL `synchronous=FULL`, fewer in `NORMAL` |
| Transactions per unit | SQLite: wrap the connection or count `COMMIT`s; other stores: their own stats |
| Storage growth per day | Size of the data directory (`dust -d 1`) at start and end, scaled; include WAL and journal files |
| Logical bytes per unit | Size of the data the unit actually adds (row payload, encoded record): the floor that amplification is measured against |
| Recovery time and loss | Kill the process (`kill -9`) mid-run, restart, measure time to serve and which units are missing |

Amplification is bytes written per unit divided by logical bytes per
unit. Report both numbers and the ratio.

**File size is not bytes written.** A WAL is reused after each
checkpoint and pages are rewritten in place, so a store's size delta
can fall while its writes rise. Count cumulative writes instead:

- In a harness, read the test process's own counters before and after
  the run: `proc_pid_rusage(getpid(), RUSAGE_INFO_V4, …)` gives
  `ri_logical_writes` and `ri_diskio_byteswritten`. The physical
  counter can read 0 when the kernel defers the flush; use
  `ri_logical_writes` then, and say so.
- For SQLite, also count what the engine does: commits (wrap the
  connection's commit), WAL frames (`sqlite3_wal_hook` gives pages per
  commit; multiply by page size), checkpoints, and syncs (a counting
  VFS shim, or `PRAGMA synchronous` plus the commit count for a lower
  bound).
- Attribute by stage: run the harness with each write stage (samples,
  aggregates, lifecycle events, maintenance) enabled alone, so the
  shares sum to the total. A ranking without stage attribution is not
  a measured share.

A harness that drives only part of the write traffic says so, and
names what it left out.

## Symptoms

- **One transaction per event** on the hot path: an `INSERT`/`UPDATE`
  and commit for every sample, request or event. Search for database
  writes inside per-event loops and handlers.
- **Synchronous durability nobody asked for:** `synchronous=FULL`,
  fsync per write, or `F_FULLFSYNC` for data that is reproducible or
  can lose the last few seconds.
- **Rewriting whole files** to change a small part: JSON or YAML state
  files rewritten on every change, whole-blob updates of a growing
  document.
- **Write-heavy indexing:** indexes on hot tables that no query uses;
  updates that touch indexed columns needlessly.
- **Unbounded retention:** no rollup, no pruning, or pruning that
  deletes without reclaiming (`VACUUM`, `auto_vacuum`, compaction).
- **Chatty logging:** logs written per event at info level, never
  rotated, or larger than the data the product keeps.
- **Updating aggregates row by row:** incrementing counters in the
  database per event instead of accumulating in memory and folding.
- **Git history:** commits mentioning "database is locked", "disk
  full", "slow write", "WAL", "vacuum".

## Techniques

| Symptom | Technique | Trade-off |
|---|---|---|
| Transaction per event | Batch: accumulate in memory, commit every N units or T seconds in one transaction | Loss window of up to T seconds on crash; pin it with a kill-and-recover test |
| Hot-path database writes | Append-only encoded log (length-prefixed, checksummed records) on the hot path; a background indexer backfills the database in batches; replay complete records after a restart. Loadmon: "system ticks and completed workload folds are appended to checksummed capture files and indexed independently in SQLite" | A second store and a replay path to test; readers must accept a short lag or merge the tail from memory |
| Per-event aggregate updates | Keep the open aggregation window in memory; write it once when it closes (Loadmon accumulates the open workload minute in memory) | The open window is lost on crash unless it is also in the append log |
| Fsync per write | WAL with `synchronous=NORMAL`, group commit, or durability only at batch boundaries | A crash can lose the last batch; state the window |
| Rewriting whole files | Append-only journal plus periodic compaction; or write-new-then-rename only when the content changed | Compaction logic; rename is atomic, the journal is not by itself |
| Unused indexes | Drop them; index only what a query plan uses (`EXPLAIN QUERY PLAN`) | Slower ad hoc queries |
| Unbounded retention | Tiered rollup (raw → minute → hour) with retention per tier, and incremental vacuum | Detail is gone after the tier expires |
| Chatty logging | Level discipline, rate limits, rotation | Less detail when debugging; keep a debug switch |

## Ratchet

Two tests in the repository's gate:

1. **Amplification:** drive N units through the real write path into a
   temporary store and assert bytes written (from the process counter,
   or from the store's size delta plus a write counter) and commits per
   unit at most the locked baseline plus spread.
2. **Recovery:** kill the process mid-batch, restart, and assert that
   at most the stated loss window is missing and that nothing is
   duplicated or corrupt. This pins the durability trade-off the
   batching made.

Measure the spread the gate will live with. Three runs in a quiet
window understate it: mnemo's issued bytes varied by 37 KB in three
quiet runs and by about 200 KB in gate runs under the shared machine's
normal load (2026-12-08). Take the tolerance from at least ten runs,
some of them under load, or gate on a quantity that does not move with
load (WAL commit frames and WAL frames did not). Never loosen a bound
to make a red gate green; re-measure and change it on purpose.

Storage growth per day goes in the pass record and, where the product
has one, in its own health endpoint.

## Mechanical or design

- **Mechanical:** batching inside an existing transaction boundary
  where the loss window does not change, dropping an index no query
  uses, log level and rotation fixes, `VACUUM`/`auto_vacuum` for
  existing pruning, write-only-on-change for state files.
- **Design:** anything that widens a loss window, adds a second store
  (append log plus index), changes a file or schema format, or changes
  retention the user can see. These are the large wins, so propose
  them with numbers.

## Not findings

- Per-event fsync for data the user cannot reproduce and expects to
  survive a crash (financial records, user documents).
- Small, rare writes: a config save, a once-a-day rollup.
- Amplification under 2× for page-based stores; that is the storage
  engine's floor.

## Origin

Loadmon (2026-12-05: commits c728a90 "Recover captured history after
daemon interruption" and 46671d5 "Keep hourly history behind capture
replay"). The owner moved realtime samples from direct SQLite writes to
checksummed append-only capture files with batched backfill into SQLite
and an in-memory open minute. The agent doing the work did not
propose it unprompted.

Calibration (2026-12-06, version 1): a Codex pass on Loadmon at
b266760, the commit before the change, with this section withheld,
proposed the capture design on its own (checksummed append log synced
every five seconds, background SQLite indexer with a replay cursor,
readers merging the in-memory tail). It could not rank costs, because
it measured file-size growth rather than bytes written. Version 2's
measurement notes came from that run.
