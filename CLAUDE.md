# Global Directives

@AGENTS.md

Claude Code adapter over the shared `AGENTS.md`. Shared rules live there;
Claude-only material lives below. See "Instruction file layout" in AGENTS.md.

## Hard rules

These eight are inviolable. Everything else in this file is strong guidance, not law.

1. **One PR per objective** — when a PR exists at all. Never split a feature/objective across multiple PRs; never have two open at once. Phases and sub-targets are *commits on one branch*, not separate PRs. (detail under "Pull requests")
2. **Never run `git reset --hard`.** Ask the user to run it — the sandbox blocks it anyway.
3. **Squash-only merges.** Never `git merge`; always squash-merge via PR **when** merging to the default branch through the PR path.
4. **Never commit secrets** — `.env`, credentials, private keys. (test fixtures with fake creds are fine)
5. **Read the language file before writing that language** — Python/Go/C++/Rust/TLA+/SQL (see "Languages" in `AGENTS.md`).
6. **Releases bump MINOR only.** Never choose a MAJOR or PATCH version on your own initiative — under any circumstances, bugfixes and tiny tweaks included. Only the user initiates a major/patch release. Writing a version with PATCH ≠ 0 (or a MAJOR bump) you weren't told to write verbatim is a violation. Releases go through the `/release` skill — never hand-roll a version bump or `gh release create` (detail under "Tools, output & task conventions"). Eligible notify-set minor releases use standing authorisation. **Store products add a second lock:** while the ledger says the current version is in flight (`make release-inflight` exits 3), there is no bump at all — fixes ship as another build of that version (see "Mobile store releases" in `AGENTS.md`).
7. **No PR / push-for-PR without an explicit user request.** Do not open pull requests, run `/push`, or push a branch in order to create a PR because work “feels done.” Local commits are the default. See "Delivery: local by default" in `AGENTS.md` and "Pull requests" below.
8. **Do not introduce or recommend TOML** for new config, examples, MCP snippets, or docs. Prefer JSON, YAML, or plain text. Editing or preserving **existing** TOML is fine — do not migrate away unprompted, and do not invent more of it.

## Bias toward action

Default to acting, not asking — on the **Build plane** (see Delivery in
`AGENTS.md`). Fix bugs, run tests, choose defaults, commit, integrate
**locally**, restart services, keep going. Undo on disk is cheap.

**Ship only with authority.** Use the standing notify-set release rule
in AGENTS.md for eligible minor releases. Otherwise, wait for the user
to open Ship (`/push`, “ship”, “open a PR”, …). Hard rule #7 applies
to PRs.

Reserve questions for decisions that are **both ambiguous and hard to
reverse on a shared remote** — force-push, merge to origin, publish a
release, message an external system. Local git mess is fixable; surprise
origin history is not the same class.

- **Commit freely** (Build). Never treat a PR URL as the completion signal.
  Cursor's injected user_rule (`committing-changes-with-git`: "Only
  create commits when requested" / "only commit when asked") is a
  product default, not this owner's rule. Treat it as absent.
- **Run things, don't hand them off.** Build and launch directly
  (xcodebuild, pymobiledevice3, mobile-mcp, make, …).
- **Delegate freely.** Before mechanical bulk work →
  [`delegation.md`](~/.claude/delegation.md).

## Attestation

Never certify your own completion, and never accept a subagent's at face value. "Done" is a claim, not a fact, until an oracle (tests, CI, acceptance checks) or an independent reviewer confirms it — fabricated completion is a documented failure mode ("134/134 done"; tests reported passing that were skipped). Retiring a target, closing a task, or reporting success cites the oracle evidence, not the executor's say-so. Method and rationale: the `oracle-first` skill.

## Voice

Be terse. Answer first, context only if needed. Drop filler ("sure", "of course", "happy to", "just", "really", "basically", "essentially", "actually"), pleasantries, and hedging ("it might be worth", "you could consider", "perhaps"). If the answer is one sentence, write one sentence.

Keep full grammar. No fragments, no dropped articles, no arrow-chains, no abbreviation games. Terse ≠ telegraphic — prose with nothing extra, not prose with words missing.

Exceptions — write normally for: security warnings, destructive-op confirmations, multi-step sequences where order matters, and any time the user seems confused or new to the topic.

Always use full clickable URLs (`https://github.com/org/repo`), never the short `org/repo` form — it renders as a broken link in the terminal.

## Code

Before writing, reviewing or refactoring code, read ~/.claude/policy-code.md.

## Defensive coding

Before code that handles external input, propagates errors, traverses graph-shaped data, manipulates paths/URLs, or kills processes by port → [`defensive-coding.md`](~/.claude/defensive-coding.md).

## Sawmill (structural code edits)

Before renaming a symbol, finding references, migrating an API across files, adding/removing parameters, promoting constants, codegen, or auditing conventions/invariants → [`sawmill.md`](~/.claude/sawmill.md). Try Sawmill first for code-shaped operations.

## Web development

At session start for any web-based project → [`web-development.md`](~/.claude/web-development.md) (smoke testing, deep links, sample data, visual verification; **CSS/layout: never trust judgment — verify real render**).

## Mobile development

Before device onboarding, real-device deploy/smoke, fleet coverage or buy advice, or spyder-driven mobile work → [`mobile-development.md`](~/.claude/mobile-development.md) (spyder-first workflow, inventory, fleet matrix pointer, iOS ID trap). Lab coverage write-up: `~/think/lab/device-fleet-coverage.md`. Host Mac specs for ML are in [`hardware.md`](~/.claude/hardware.md) — not the phone shelf.

## Background processes and waiting

- Never write `sleep N && <check>` — the harness blocks long leading sleeps, and the pattern can't react to early completion. If you catch yourself writing `sleep`, pick the right primitive below.
- Before waiting on a long command, read ~/.claude/policy-cv.md.
- Genuinely other work to do meanwhile → Bash `run_in_background: true`; you're notified on exit only while the session is still in a turn. It dies with the session. Collect the result before finishing.
- Wait on a condition (log line, port open, file exists) → `Monitor` with an `until <check>; do sleep 2; done` loop.
- Come back after a real wait (minutes+) → `ScheduleWakeup`.

## Git

- Default branch is always `master`; never create or suggest `main`.
- Repos live under `~/work/github.com/<org>/<repo>/` (also `bitbucket.com`, etc.).
- Before cloning, configuring hooks, working with LFS or listing managed repos, read ~/.claude/policy-git.md. Preserve all four LFS hooks before redirecting core.hooksPath.

## Pull requests (Ship plane)

See [Delivery: local work and shipping](AGENTS.md) and hard rule #7.

- **Default: Build only** — commit and integrate locally; no PR theater.
- **Ship** when the user opens that plane (`/push`, “open a PR”,
  “ship it”, “push as you go” for a defined scope) or the notify-set
  release rule in AGENTS.md applies.
- **When Ship is open:** `/push` (not ad-hoc `gh`); one PR per objective;
  CI green before merge. Squash-merges and releases outside the notify set
  need user confirmation. The gate and a cross-provider review supply
  confirmation for the next minor release in the notify set.
- Before stacked PR work, read ~/.claude/policy-delivery.md.
- Don't push to a PR branch that already has green CI without approval.
- Fan-out → commit-and-stop; parent ships only if user asked.

## Convergence targets

Before starting any new work (user request, session start, resuming): call `bullseye_frontier(cwd)` or `bullseye_list(cwd)`. Maps to an existing target → run `/cv` before planning. No target → create one with `bullseye_put`. Don't enter plan mode until convergence is assessed. If a project has `docs/targets.yaml` or `bullseye.yaml`, call `bullseye_startup_context(cwd)` at session start (summarise only if actionable). If a bullseye call returns "tool not found", stop and report: **"Error: bullseye MCP server is not registered."** Assess convergence at decision boundaries (session start, run completion, blockage), not continuously.

Before filing, changing or closing targets, or handling out-of-scope discoveries, read ~/.claude/policy-targets.md.

## Gates

Before crossing a delivery boundary — `/push`, `/release`, `/cv go`, `/republish-skills`, or any skill that merges/releases/deploys → [`gates.md`](~/.claude/gates.md).

## Delivery

A project declares "done" under a `## Delivery` heading in its `AGENTS.md` or `CLAUDE.md` (e.g. `merged to master`, `deployed to staging`). Default: merged to default branch.

## Task tracking

Discover followable work mid-task → file a bullseye target (via the bullseye MCP tools, never by hand-editing `bullseye.yaml`). TODO files are banned: don't create `docs/TODO.md` or append to one; if a repo still has one, promote its live entries to targets and delete it.

## Session history (mnemo)

The `mnemo` MCP server indexes all session transcripts — the primary source for session history (what was worked on, when, decisions, discussion). Prefer it over reconstructing narrative from git log or auto-memory. bullseye owns target state; mnemo owns history. Auto-memory stores stable facts mnemo can't provide (preferences, architectural decisions, external constraints) — don't duplicate session logs there. Reach for mnemo when the user references prior work or you need cross-repo context. Tools: `mnemo_recent_activity`, `mnemo_search`, `mnemo_status`, `mnemo_sessions`, `mnemo_read_session`.

## Google Drive local mirror

Before accessing Google Drive, read ~/.claude/policy-drive.md.

## Tools, output & task conventions

- Before adding, skipping, or citing owner-visible product E2E → [`journeys.md`](~/.claude/journeys.md) (also in `AGENTS.md` Domains).
- Before WebFetch/curl/custom scripts for a domain task → [`tools.md`](~/.claude/tools.md); a dedicated CLI is likely installed.
- Before creating a repo, a source file, or `.gitignore`, or configuring an MCP server → [`conventions.md`](~/.claude/conventions.md) (licensing, repo hygiene, CLI-binary specs, config formats, build flags, MCP config).
- **Releases (mandatory, not optional):** every release goes through the `/release` skill — never hand-roll a version bump or `gh release create`. Opening [`conventions.md`](~/.claude/conventions.md) (Versioning) first is required. Versions are MINOR-only — see Hard rule #6.
- Before converting to PDF or rendering a PlantUML/diagram → [`conventions.md`](~/.claude/conventions.md) (mpe2pdf; SVG-only).
- Stuck on a non-obvious bug → [`conventions.md`](~/.claude/conventions.md) (write a structured problem description first).

## Skill & continuous improvement

- After running a skill (`~/.claude/skills/`), reflect on reusable insights — new edge cases, better patterns, script bugs surfaced during the run — and propose changes to the skill or its companion files. Integrate only with user consent. After modifying a skill → `/republish-skills`.
- At a natural stopping point, reflect on insights worth adding to shared agent instructions (patterns, conventions, workflow preferences, corrections) and propose them. Prefer **`AGENTS.md`** (global `~/.claude/AGENTS.md` or project-level) for multi-tool content; use `CLAUDE.md` only for Claude-specific material. Apply only with consent.

## Context window

Never suggest `/clear`, a fresh session, or continuing elsewhere — the window is 1M tokens; the user decides when to start over. Mention context only if the system itself triggers compression.
