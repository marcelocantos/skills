# State machines and reconcilers

Id: state-machines. Version: 1. Applies to: anything with a lifecycle:
daemons, services, job runners, supervisors, UIs with modes, protocol
handlers, release and deploy tooling. Not pure functions and
stateless CLIs.

## Question

Is each lifecycle in this product an explicit state machine, or a
reconciler that converges on a goal, or is it scattered flags,
handlers and step-by-step plans?

## Why it matters

Lifecycle logic written as booleans and callbacks admits states nobody
designed ("stopping and starting at once"), and each new feature adds
another flag and another set of `if`s. Bugs show up as stuck jobs,
double starts, lost wake-ups and "restart fixes it". A step-by-step
plan (do A, then B, then C) breaks when the world changes between
steps or a step fails halfway; a reconciler that compares desired with
observed state and takes one idempotent step at a time recovers from
both by running again.

## Measurement

This lens's numbers are structural, from the source and its history,
plus the behaviour the oracle pins:

| Number | How |
|---|---|
| Lifecycles | List each entity with a lifecycle (job, connection, session, process, release) and where its state lives |
| State-bearing fields per lifecycle | Booleans, enums, status strings and timestamps that together describe the state |
| Mutation sites per lifecycle | Places that write those fields (sawmill `find_references`, `vera references`, grep) |
| Representable vs legal states | Product of the fields' value counts vs the states the design actually allows |
| Lifecycle bug history | `git log` commits fixing stuck, double, race, leak, hang, orphan, retry, timeout in that lifecycle |
| Transition coverage | Transitions exercised by tests vs transitions that exist |

## Symptoms

- **Flag soup:** several booleans on one entity (`running`,
  `stopping`, `failed`, `restartPending`) read together in conditions.
- **Status strings compared in many files**, or status written from
  more than one module.
- **Transitions inside event handlers**, each handler deciding the
  next state from local reasoning, with no table that lists them all.
- **Illegal states representable:** a struct that can hold a result
  and an error, a pid with no start time, "finished" with no exit code.
- **Execution plans:** a function that performs a sequence of side
  effects and assumes each succeeded, with retries bolted onto
  individual steps; cleanup paths that differ per failure point.
- **Duplicated retry, timeout and backoff logic** across lifecycles.
- **Lost-update shape:** state read, decided on, then written without
  a version or lock, from more than one goroutine, thread or process.
- **Git history:** repeated fixes in one lifecycle, especially ones
  that add another flag.

## Techniques

| Symptom | Technique | Trade-off |
|---|---|---|
| Flag soup, illegal states | One state enum (or sum type) per lifecycle; data that exists only in a state lives in that state's variant | A migration of existing stored state |
| Transitions in handlers | A pure transition function `(state, event) → (state, effects)`; handlers only translate inputs to events and run the returned effects | Effects become data; more types |
| Implicit transition set | A transition table, with a test that enumerates every (state, event) pair and asserts the result, including rejections | The table must be kept current; the test makes that loud |
| Execution plans | Reconciler: store desired state; a loop observes actual state, picks the one idempotent step that moves toward desired, records progress, repeats. Converges after crashes, partial failure and outside changes | Needs observable actual state and idempotent steps; latency of one loop per step |
| Duplicated retry logic | One retry/backoff policy applied by the reconciler or the state machine runner | Less per-site tuning |
| Concurrent lifecycles | Single owner (one goroutine, actor or serial queue) per entity; or versioned compare-and-set on stored state. Model the protocol in TLA+ when more than one process takes part (`~/.claude/tlaplus.md`) | A model to maintain; check it in the gate |
| Persisted lifecycle state | Store the enum and a version; reject writes from a stale version | Migration |

## Ratchet

Before any rewrite, a **characterisation test**: drive the existing
lifecycle through every transition the code allows today and record the
resulting states and effects, so the rewrite must reproduce them or
change them on purpose. After the rewrite:

- a table test over every (state, event) pair, in `make test`;
- for reconcilers, a test that kills or fails each step and asserts
  convergence on rerun, and a test that changes the world between
  steps;
- for multi-process protocols, the TLA+ model check in the gate.

Pin boundaries as well as transitions. Where a transition depends on a
constant (a retry cap, a cooldown, a size limit), drive one cell on each
side of it. Check the ratchet by mutating the product, not only its
literals: a changed condition and a changed constant must each fail a
named row. (2026-12-06: sentinel's and blurter's first ratchets caught
changed conditions but not a 7-day cooldown moved to 6 or a retry cap
moved from 12 to 3.)

The structural numbers (fields, mutation sites, representable states)
go in the pass record as the before and after.

## Mechanical or design

- **Mechanical:** characterisation tests of existing behaviour;
  replacing status strings with a typed enum without changing
  transitions; extracting an existing implicit transition set into a
  table with identical behaviour, proven by the characterisation test.
- **Design:** any change to which transitions exist, moving from an
  execution plan to a reconciler, changing ownership or concurrency,
  changing persisted state. Propose these with the lifecycle bug
  history as evidence; the owner decides.

A table must earn its place. A rewrite that adds more machinery (effect
enums, input structs, lookup maps) than the scattered assignments it
replaces is not a simplification; propose it only when the line count and
the number of places a reader must look both fall. Never rename code to
keep an existing source-count or invariant test passing; change the test
on purpose or leave the code alone. A lookup that can miss must not panic
in a daemon. (2026-12-06: mnemo 🎯T288 was held for all three.)

## Not findings

- Two-state lifecycles a single boolean describes completely.
- A linear script that runs once, by hand, and is rerun from the start
  on failure. A plan is fine when the operator is the reconciler.
- A framework-owned lifecycle (an OS app lifecycle, an HTTP server's
  connection handling) that the product only hooks into.

## Origin

Owner direction (2026-12-05): convergence-on-goal models over
execution plans, and aggressive use of state machines to reduce
bespoke code. bullseye applies the same convergence model to work
tracking: targets are desired states, not task lists.
