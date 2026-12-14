---
name: prose-audit
description: "Audit a repo's agent-facing prose (AGENTS.md, CLAUDE.md, skills, cursor rules, architecture and spec docs), convert every mechanically enforceable rule into code, types, lints or tests, delete prose that restates code, then prove with a blinded ablation eval which remaining text earns its context window. Use when the user runs /prose-audit, asks whether instructions or skills are pulling their weight, wants to shrink AGENTS.md/CLAUDE.md, or asks to replace docs with enforcement. Modes: full (default), inventory, enforce, ablate."
user-invocable: true
---

# Prose audit

Agent-facing text costs context in every session and decays silently. Code, types, lints and tests do not. This skill moves everything it can from the first kind to the second, then measures whether what is left helps.

Adapted from a prompt by poteto: https://x.com/poteto/status/2128595523787431957

## Modes

- **full** (default): inventory, enforce, ablate, report.
- **inventory**: step 1 only. Read-only.
- **enforce**: steps 1 and 2. No eval.
- **ablate**: step 3 and the report, on the text as it stands.

## Boundaries

- **The repo's own files.** Edit and commit normally (Build plane). Each conversion lands as its own commit: the check first, then the prose deletion, so the history shows what replaced each rule.
- **Shared or global text.** That means `~/.claude/AGENTS.md`, `~/.claude/CLAUDE.md`, the language and domain companions, and shared skills under `~/.claude/skills/`. Audit and propose freely, but change these only with the owner's consent. After a shared skill changes, `/republish-skills` is needed, which is the owner's call.
- **The eval spends tokens in a burst.** Before step 3, state the run count: tasks × conditions × replicates, plus judge runs. Get a go-ahead.
- **Never push.** This skill makes local commits only.
- **Out-of-scope findings.** A rule that needs real engineering to enforce (a new analyzer, a CI job) becomes a bullseye target, not a TODO and not inline work.

## 1. Inventory

```bash
uv run ~/.claude/skills/prose-audit/prose_audit.py inventory <repo>
uv run ~/.claude/skills/prose-audit/prose_audit.py inventory <repo> --json > "$work/inventory.json"
```

`$work` is a task directory under `scratch-root`, not the repo. The listing gives each file's bytes, approximate tokens, and its *reach*:
- **always**: root instruction files and their `@` imports. These include imports outside the repo, such as `~/.claude/AGENTS.md`.
- **on-demand**: skills, cursor rules, and files that other agent-facing files link to.
- **unreferenced**: nothing points at it, so an agent finds it only by searching.

The pattern list is in the script. Add anything it misses, such as a repo-specific spec directory.

Then read every file and classify each claim, not each file:

| Class | Test | Fate |
|---|---|---|
| **Restates code** | The code, types, `--help`, Makefile or config already say it. | Delete. |
| **Enforceable** | A program could decide pass or fail: naming, layout, forbidden imports or calls, required files, formatting, API shape, "always run X before Y". | Convert to a linter rule, compiler or type check, typed API, test, CI step or hook. Then delete the prose. |
| **Judgment** | Needs taste or context no check can encode: when to ask, trade-offs, why a design is the way it is. | Keep only if concise. Candidate for the ablation. |
| **Stale** | Contradicts the code, names things that no longer exist, or duplicates another file. | Fix the source of truth and delete the copy. |

Record the classification in `$work/claims.md`: file, claim (quoted briefly), class, and the planned replacement.

## 2. Prune and enforce

Work through the enforceable claims first, largest reach first: always-loaded text costs the most.

1. Write the check, using the repo's existing tools first (its linter config, test framework, `go vet` analyzers, `ruff` rules, type system, Makefile gate, hooks). Add a dependency only when nothing existing can express the rule.
2. Prove the check bites. Introduce a violation in a scratch copy, see the check fail, then revert. A check that has never failed is not evidence.
3. Wire the check into a standing gate (CI, `make gate`, pre-commit or pre-push), so it runs without anyone remembering it.
4. Delete the prose it replaces, or reduce it to a one-line pointer if agents need to know the check exists ("`make lint` enforces import layering").
5. Delete the restates-code and stale claims.
6. Shrink root instruction files to what no check can catch.

Verify the repo's gate passes after each conversion commit.

## 3. Blinded ablation eval

This step decides which surviving text stays. Read [references/ablation.md](references/ablation.md) before starting. It has the run commands, isolation rules and the judge prompt.

1. **Tasks.** Pick 1–2 real, representative tasks from the repo's history or backlog. Each needs an objective rubric and stress tests. Prefer a task a past commit solved, so a reference solution exists and the hidden tests can come from it.
2. **Pre-register.** Before any run, write `$work/prereg.md` with:
   - the tasks, rubric and probe tests
   - the conditions and replicate count
   - the prune rule, for example "drop the larger text set unless its median beats the smaller set by at least 2 points on a 10-point rubric"
   Record its SHA-256 in the report. Do not edit it after the first run. If it turns out wrong, say so in the report, and rerun with a new pre-registration.
3. **Conditions.** Build clean commits from the same base that differ only in the text under test:
   - **A:** full current instructions and skills.
   - **B:** domain-only. Root instructions plus the docs and skills specific to the task's area.
   - **C:** minimal root instructions only, with no skills or extra docs.

   Text outside the repo (global `~/.claude` files, user skills) is held constant across conditions. Record what loads. When the text under test is itself global, `--setting-sources project,local` removes it. The reference's isolation section has the details.
4. **Replicates.** Run 3 fresh, isolated replicates per condition, each in its own locked worktree under `scratch-root`, with a fresh session and no shared state. Run them as detached cv jobs (`cv -d -pool default`) so they survive a session restart.
5. **Leak audit.** For every transcript, list which agent-facing files the agent opened, as opposed to files that merely sat in its system prompt:
   ```bash
   uv run ~/.claude/skills/prose-audit/prose_audit.py opened --inventory "$work/inventory.json" "$work"/runs/*/transcript.jsonl
   ```
   A condition C run that opened a file C was not supposed to have is contaminated. Find out how it reached the file, fix the isolation, and rerun.
6. **Blind and grade.**
   - Anonymise the diffs:
     ```bash
     uv run ~/.claude/skills/prose-audit/prose_audit.py blind --base <base> --out "$work/blind" --key "$work/blind-key.json" \
       --exclude AGENTS.md --exclude CLAUDE.md --exclude '.claude/**' --scrub <branch-or-condition-names> <worktrees...>
     ```
   - Run the automated probe tests against each replicate's built artifact.
   - Have a **different model** from the one that did the work judge the blinded diffs against the rubric. The judge sees only the blinded diff, the test results and the rubric: no transcripts, branch names, SHAs, notes or condition labels.
   - Unblind only after every score is recorded.

## 4. Report and act

Write the report to `$work/report.md`, and give the owner a summary in the reply:

- **Scorecard:** per task and condition, median and spread of the judge scores, plus probe-test pass rates.
- **Never opened:** files no replicate opened in any condition.
- **Where text mattered:** where extra text helped, hurt (more tokens, worse or equal score) or made no difference. Cite transcript evidence where it explains the result.
- **Prune decisions:** apply the pre-registered rule as written. Delete what fails it, in a commit that cites the report.
- **Recurring failures:** any failure mode seen in two or more replicates becomes a test, lint or check (step 2's procedure), not new prose.
- **Residue:** what the eval could not decide, such as tasks too few to generalise, or judge disagreement. State it rather than smoothing it over.

The report and scorecard stay out of the repo unless the owner wants them committed. Raw transcripts may hold secrets, so they never go into the repo, `~/think`, or any synced directory.
