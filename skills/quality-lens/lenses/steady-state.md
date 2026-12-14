# Steady-state resource use

Id: steady-state. Version: 1. Applies to: daemons, menu-bar and
background apps, long-running services, watchers. Not CLIs that exit
(their cost is per invocation: use `write-path` or a startup lens).

## Question

What does this product cost the machine while nothing is happening,
and does that cost stay flat over hours?

## Why it matters

A daemon runs all day on every machine it is installed on. Two percent
of a core, a hundred wakeups a second or a megabyte an hour of memory
growth is invisible in a test and obvious in a battery graph or a week
of uptime. Agents rarely notice, because their tests run for seconds.

## Measurement

Measure the release binary, beside the installed one where the product
allows (another port or socket, a copy of its data), under two loads:
**idle** (no clients, no input changes) and **typical** (the load the
owner's machine actually gives it, replayed or synthesised). Each run
lasts at least 30 minutes; the leak check lasts at least 4 hours. Do
three idle runs to see the spread.

| Number | How (macOS, no sudo) |
|---|---|
| CPU seconds per hour | `ps -o time= -p <pid>` at start and end; or Loadmon `GET /v1/processes/{id}/samples` |
| Idle wakeups per second | `top -l 2 -s 30 -pid <pid> -stats pid,idlew` (second sample) |
| Resident and footprint memory | `footprint <pid>`; `ps -o rss= -p <pid>` sampled every minute for the slope |
| Memory slope | least-squares slope of footprint over the 4-hour run, after the first 10 minutes |
| Threads and open files | `ps -M -p <pid> \| wc -l`; `lsof -p <pid> \| wc -l`, start and end |
| Disk bytes per hour | Loadmon `GET /v1/workloads/{key}/series`, or the `write-path` lens |
| Child processes spawned per hour | Loadmon lives (`GET /v1/lives`) filtered by parent; or count `exec` sites hit via logging |

Where Loadmon itself is the product under test, measure it with `ps`,
`top` and `footprint`, not with its own API.

## Symptoms

- **Fixed-interval polling** of something that can notify: a file,
  a directory, a process, a socket, a database. Search for tickers and
  timers (`time.NewTicker`, `time.Sleep` in loops, `Timer.scheduledTimer`,
  `asyncio.sleep`, `setInterval`) and check what each one reads.
- **Work nobody consumes:** sampling, rendering or computing while no
  client, view or subscriber exists. Check whether expensive loops
  check for a consumer first.
- **Recomputing unchanged results:** a periodic job that rebuilds the
  same answer from the same inputs. Look for derived data rebuilt on a
  timer with no input version or change check.
- **Unbounded growth:** maps, slices, caches, channels or queues keyed
  by something that keeps arriving (pids, paths, request ids, thread
  ids) with no eviction. Search for insertions without a matching
  delete, and for caches with no size or age limit.
- **Per-tick allocation and process spawning:** shelling out to a tool
  every tick (`ps`, `git`, `security`, `sqlite3`) instead of a library
  call or a long-lived child; allocating a fresh buffer per sample.
- **Timer storms:** many independent timers that could be one, or
  timers with no tolerance, which defeat the OS's coalescing.
- **Git history:** commits mentioning "CPU", "battery", "leak", "slow
  over time", "restart fixes it".

## Techniques

| Symptom | Technique | Trade-off |
|---|---|---|
| Polling a file or directory | kqueue / FSEvents / `DispatchSource` / fsnotify | A second delivery path; events can be coalesced or dropped, so keep a slow reconciling poll as a backstop |
| Polling a process for exit | kqueue `EVFILT_PROC`, `waitpid` in a goroutine | Needs the right to watch that pid |
| Work with no consumer | Gate the work on subscriber count; start on first subscriber, stop on last. Loadmon samples network only while the popover is open | First reading after a subscriber arrives is late or partial |
| Recomputing unchanged results | Cache keyed by an input version (mtime and size, a generation counter, a hash); invalidate on change | Staleness if the version misses a change; test the invalidation |
| Unbounded maps and caches | Size or age bound, LRU, or eviction on the owning object's end of life (process exit, connection close) | Re-fetch cost after eviction |
| Shelling out per tick | Library or syscall; or one long-lived child speaking a pipe protocol | More code than a one-line exec |
| Many timers | One scheduler loop; set timer leeway/tolerance | Slightly less precise timing |
| Constant-rate work when idle | Adaptive interval: back off while nothing changes, return to full rate on change | Detection latency rises while idle |

## Ratchet

A soak test in the repository: start the release binary with a
temporary home, apply the idle load for a fixed time (10 minutes is
enough for CPU and wakeups), and assert CPU seconds, idle wakeups and
end-of-run footprint against the locked baseline plus the measured
spread. Run the leak slope (4 hours) as a separate scheduled or
manual target run as a detached cv job (`cv -d`), not in `make test`. Wire the short soak
into the repository's gate (`make gate` or the target the repository
already uses for slow checks).

## Mechanical or design

- **Mechanical:** bounding a cache or map, gating work on a consumer
  that already exists in the code, replacing a per-tick exec with an
  existing library call, merging timers, adding timer tolerance,
  caching with an existing version signal.
- **Design:** moving from polling to events (a new delivery path and
  a new failure mode), changing sampling rates the user sees, changing
  what data is collected or retained.

## Not findings

- A poll whose target cannot notify (a remote HTTP endpoint without
  push, `sysctl` counters) at a rate the product's purpose needs.
- Memory that grows to a plateau during warm-up and then stays flat.
- CPU spent on the product's actual job under typical load. This lens
  is about idle cost and drift, not about the job itself.

## Origin

Loadmon (2026-12), whose history work showed how much of a daemon's
cost comes from per-sample overheads rather than from the sampling it
exists to do; and the network sampler that runs only while the
popover is open.
