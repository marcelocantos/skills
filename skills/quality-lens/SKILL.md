---
name: quality-lens
description: Examine one repository through one engineering-quality lens (steady-state resource use, write path and disk I/O, state machines and reconcilers, …), measure the shipped product on that dimension, and turn what it finds into bullseye targets guarded by a ratchet. Use for /quality-lens, for "is this product as good as it can be on <dimension>", for performance, memory, disk or architecture improvement passes, and when Press Gang dispatches a lens pass. Not for bug hunts, security review, build speed (build-perf-audit) or structural entropy (entropy-audit).
user-invocable: true
---

# quality-lens

A lens is one question that experienced engineers ask of a system by
instinct, written down so that an agent asks it too. Asked "find
improvements", an agent lists generic ideas; asked "is every sample a
synchronous database write on the hot path?", it finds the specific
fix. Each lens names the symptoms to look for, the techniques that
answer them, and the measurement that proves a change helped.

Lenses live in `lenses/`, one file each, in the format described in
[`lens-format.md`](lens-format.md). Current lenses:

| Id | Question |
|---|---|
| `steady-state` | What does this product cost the machine while nothing is happening? |
| `write-path` | How many bytes and syncs does one unit of work cost on disk, and how fast does storage grow? |
| `state-machines` | Is lifecycle logic an explicit state machine or reconciler, or is it scattered flags and plans? |

## Invocation

- `/quality-lens <lens-id>`: run one lens on the current repository.
- `/quality-lens`: list the lenses that apply to this repository's
  product kind and when each was last run (from `docs/lenses/`).
- `--apply`: after the analysis, implement the mechanical findings
  (see below). Without it, the pass changes no product code.

## Procedure

1. **Read the repository's `AGENTS.md`/`CLAUDE.md`** and the language
   files they name. Then read the lens file in full.
2. **Classify the product.** Decide its kind (daemon, CLI, library,
   GUI app, service, game) and check the lens's *Applies to* line. If
   the lens does not apply, record that with a one-line reason
   (step 7) and stop. A wrong-kind lens is not run "for coverage".
3. **Measure the baseline on the shipped path.** Follow the lens's
   *Measurement* section. Use the release build and a copy of real
   data, run beside the installed product, never against its live
   store (see "A release is not a development loop" in
   `~/.claude/AGENTS.md`). Record the command, the inputs, the numbers
   and the run-to-run spread. An unmeasured baseline ends the pass:
   record the blocker and stop.
4. **Find candidates.** Use the lens's *Symptoms* section: code
   search, runtime probes, git history. For each candidate, write down
   where it is, which symptom it matches, and how much of the baseline
   it accounts for, measured rather than guessed (profile, counter, or
   an experiment that disables the code path).
5. **Rank and classify.** Rank candidates by measured share of the
   cost. Label each one, using the lens's *Mechanical or design*
   section:
   - **mechanical:** a local change with no observable behaviour
     change beyond the measured dimension, guarded by a ratchet.
     Eligible for unattended work.
   - **design:** changes an architecture, a durability guarantee, a
     wire or file format, a public API, or a user-visible behaviour.
     Proposed with evidence; the owner decides.
6. **File targets.** Through the bullseye tools, never by hand-editing
   `bullseye.yaml`:
   - First, one target for the ratchet itself: the lens's *Ratchet*
     section, wired into the repository's standing gate (`make test`,
     `make gate`, CI), locked to the baseline from step 3.
   - Then one target per candidate, each depending on the ratchet
     target. Acceptance criteria state the measured number and the
     direction it must move (for example "bytes written per sample at
     most 8 KiB, from 210 KiB"). A design candidate's target says
     "owner decision required" in its description.
7. **Record the pass** in `docs/lenses/<lens-id>.md` in the repository:
   date, lens version, product kind, baseline numbers with the command
   that produced them, targets filed, and anything skipped. Overwrite
   the previous record; git keeps the history. This file is how the
   fleet knows a lens has been run.
8. **With `--apply`:** implement the ratchet target first, then the
   mechanical targets one commit each, each showing the ratchet number
   before and after. Never implement a design target. Achieve a target
   only on a measured number from the ratchet, not on the change being
   made.

## Rules

- **No measurement, no optimisation.** A change without a before and
  after number from the shipped path is not a finding.
- **The ratchet comes first and stays.** A gain that no gate guards
  decays. If the repository has no gate to wire into, the first target
  is the gate.
- **Tolerances come from measured spread,** not from round numbers.
  Run the baseline enough times to see the noise, and set the
  tolerance just outside it.
- **Name trade-offs.** Batching widens a loss window; caching adds
  staleness; event-driven code adds a delivery path. A finding states
  what it gives up and the test that pins that limit (for example a
  kill-and-recover test for a durability window).
- **One lens per pass.** Do not drift into other lenses' questions.
  Note other observations in the pass record under "Seen, not
  examined".
- **Security-sensitive code** (auth, credentials, sandboxing, signing,
  wire protocols) is reported, not changed, by a lens pass.

## Writing a new lens

When an owner prod or a review produces an improvement that a lens
would have found, write the lens (or extend an existing one) in the
same session and cite the change as its *Origin*. Follow
[`lens-format.md`](lens-format.md). Propose new lenses to the owner
before adding them; then `/republish-skills` with their consent.

## Related

- `entropy-audit`: structure, redundancy and dependency direction.
- `build-perf-audit`: build and CI speed.
- `oracle-first`: how to design the measurements and ratchets used here.
- `hygiene`: steady-state posture; lens coverage may become a hygiene
  dimension once the pilot shows the format works.
