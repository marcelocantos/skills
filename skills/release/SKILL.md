---
name: release
description: Publish a release — version, release notes, CI, Homebrew tap, tag, and GitHub release.
user-invocable: true
---

# Publish a Release

End-to-end skill for cutting a release of an existing project. Covers discovery, versioning, release notes, CI workflow setup, Homebrew tap, tagging, and GitHub release creation.

## Locked-in decisions

- **GitHub account**: `marcelocantos` (personal)
- **Default branch**: `master`
- **Release platforms**: macOS arm64 + Linux x86_64 + Linux arm64
- **Binaries**: Prefer **local package** when the project already has a tapper-era builder (`# artifact_builder` = `local` from `discover.sh`: `scripts/release-package.sh`, `make release-dist`, or `cv release-dist`). Attach `dist/*.tar.gz` to `gh release create`. **Do not create `.github/workflows/release.yml`** on that path — vellum, tapper, and spyder ship this way. Only build via GitHub Actions when `# artifact_builder` is `gha` (a working `release.yml` already exists) or `none` on a **new** project that has no local package script yet. Never hand-build ad-hoc outside those two scripts.
- **Homebrew tap**: per project, reported by `discover.sh` as `homebrew_tap_repo` (from `tapper.yaml`; default `marcelocantos/homebrew-tap`; Canticode products use `canticode/homebrew-tap`). Publisher is `homebrew_publisher`: **`tapper`** (preferred — `tapper push` from the dev Mac after the release exists, token in the macOS keychain) or **`homebrew-releaser`** (legacy — the GitHub Action in `release.yml` with a `HOMEBREW_TAP_TOKEN` secret)
- **Versioning (HARD HALT — global Hard rule #6)**: Semantic versioning (`vMAJOR.MINOR.PATCH`). All releases bump MINOR (reset PATCH to 0). **Never select a MAJOR or PATCH version yourself, under any circumstances** — bugfixes, hotfixes, and tiny tweaks all ship as minor. The only exception is a version the user named *verbatim in this conversation*; inferring "this is small, so patch" is the exact rationalisation this rule forbids. If the version about to be written has PATCH ≠ 0 or bumps MAJOR and the user did not name that exact version this conversation → **STOP, do not proceed** — it is an error, not a judgement call.
- **Pre-1.0 → 1.0 gate**: A 1.0 release locks in a backwards-compatibility contract — after 1.0, breaking changes require forking the project (e.g., `foo` → `foo2`, see Phase B.3) rather than a major bump. The agent writes and maintains `## 1.0 judgment` in `STABILITY.md`. That section is the agent's evaluation of whether a later change would force a fork. Think about two qualities. Expandability: a not-yet-seen requirement met by addition, without revising a promise. Closure over the domain: the risk that an unmapped part of the domain later forces a breaking change — a kind of situation not yet seen that the locked contract could not absorb. Missing features that can still be added are a separate, lesser concern. Record each concern that would force a fork, or record that neither quality raises one. The owner does not supply this prose. The cut requires that section to be current. Beneath it, the public API must have had **at least 14 days** with no backwards-incompatible change since the last breaking release. Additive changes do not count; a further break resets the clock. The window keeps the judgment aimed at a contract that has been still, and it says nothing about the coming year. Stability levels, gaps, and bug counts remain inputs and do not pass the gate on their own. The check is B.3a. Catalogue maintenance and the standing review are `/stability`.
- **Tag ownership**: The release tag is created **once** by `gh release create` locally. CI workflows must **never** create tags or releases — they only build artifacts and upload them to the existing release.
- **Shipping path (HARD — default is gated push, not a PR)**: Read `# shipping_path` from `discover.sh`. **`gated-push` is the norm** — commit release prep on the default branch, run the local gate, `~/.claude/skills/release/discover.sh --checked git push origin <default>`, then `gh release create`. Do **not** open a release-prep PR, do **not** wait on GHA *test* jobs, do **not** run `merge.sh`. **`pr-fallback` is the exception** — Health-Management-Systems, minicadesmobile, arr-ai, third-party forks, and any `*/homebrew-tap` repo (plus an explicit `release_shipping: pr` in AGENTS.md / CLAUDE.md). Only on `pr-fallback` does this skill use a feature branch, PR, `gh pr checks`, and `merge.sh`. Inbound contributor PRs on public include-set repos stay possible; this skill never treats an inbound PR as the owner release path.
- **Declaring the posture (same key as `/push`)**: a repo states it ships owner work to the default branch by putting `- pr-workflow: skip` under `override:` in its `## Gates` section (`AGENTS.md`, else `CLAUDE.md`). That block is the only declaration site for shipping posture — do not invent a new file or key. `discover.sh` folds it into `# shipping_path`; precedence is `release_shipping:` (explicit, wins) → `pr-workflow: skip` → the owner/exclude-set heuristic, except that a fork or a `*/homebrew-tap` repo stays `pr-fallback` regardless (the owner does not own the upstream). For most owner repos the declaration and the heuristic agree — the declaration is what makes it *stated* rather than inferred, and it is what a shared-org repo (arr-ai, …) needs in order to ship this way at all.

## Parallelization

The skill has substantial parallelizable structure. Default to running independent work in parallel — the wall-clock and token wins are large, and the global directive's "default to parallel" bias applies with full force here. The skill historically read as a serial pipeline; it is not one.

**Fan out Phase B.1's audits (items 7–11).** CLI flag audit, agent-guide check (incl. gotcha staleness), README freshness, vendor licence attribution, and language-binding test coverage are independent read-only investigations with bounded outputs. Spawn each as an explore or general-purpose subagent and assemble the digests in the parent. These subagents must **not** commit, push, or open PRs — they investigate and report. Any fixes the audits surface are made in the parent context as part of the release-prep commits (on default for gated-push; on the release-prep branch for pr-fallback).

**Run B.5, B.6, and B.7 concurrently.** Once `discover.sh` output is parsed and the version number is decided in B.4 step 2, these substeps have no cross-dependencies:

- **B.7 (tests / local gate)** is the long pole — kick it off via `Bash(run_in_background: true)` first so it overlaps everything else.
- **B.5 (release notes drafting)** runs in the foreground while tests execute.
- **B.6 (release.yml creation, conditional)** runs in the foreground alongside B.5.
- **B.3 (breaking-change audit, post-1.0 only)** also belongs in this bracket — an independent `git diff` against the public surface.
- **B.4 step 3 (version-string commit)** can run alongside the above; it doesn't block B.5/B.6/B.7.

Collect B.7's background result before committing the version bump and pushing — a failing local gate / test run halts Phase B regardless of how clean the docs and workflow look.

**Phase C Go-submodule tags run in parallel with `gh run watch` on `release.yml`.** They touch disjoint state. Do **not** wait on test.yml / specs.yml as a release gate.

## Invocation

**Confidentiality needs the owner's fingerprint.** Discovery runs
`confidential-check` before showing commit subjects; a hit there is only
reported, and nothing is shown. In the checkout of the exact commit to
publish, run **every** push, merge and tag through the same guard, including
Phase B branches, generated files, release scripts, taps, submodule tags,
retries and held releases. Prefix the command and its arguments with
`~/.claude/skills/release/discover.sh --checked`. The guard runs
`confidential-check --action push|tag|release` (chosen from the command)
**before** the command runs, and executes it only on success with a clean
tracked tree. Never from a pre-push hook: a hit waits up to ten minutes for
the owner, and the connection a push opens would not survive that. On a hit
the checker asks for a step-up: a fingerprint on one of the owner's pads,
approving exactly this repo, commit and set of matches. Push that commit by
its hash; a different commit, or a retry after a refusal within thirty
minutes, asks again or is refused. A previous scan, gate or approval never
substitutes for it. On a refusal, no answer, a missing checker or service,
or a scan error, halt immediately. Report only locations or commit IDs.
Correct the cause locally and retry through the guard. Never print matching
text or proceed on confirmation alone.

The user runs `/release`, or an Overseer brief names a repo in the
notify set defined in shared AGENTS.md and identifies the commit whose
project gate and cross-provider review have passed. The brief authorises
the next minor release and its required pushes. Hard rule #7 still
applies. If the repo requires a release PR, obtain explicit permission
before creating or pushing to it.

Halt a notify-set run for a release freeze, a store version in flight,
a post-1.0 breaking change, a 1.0 cut, a new public package name or any
version other than the next minor. Apply the owner reservations in
AGENTS.md and all project gates.

## Workflow

`/release` runs in **three phases**. The ideal scenario is fully unattended from start to finish — only stop and ask the user when there is a genuine reason to. Bare `/release` is enough; do not ask the user to paste "ignore the PR chapters" instructions — this skill already defaults to gated push.

1. **Phase A — Up-front clarification.** Starts with a **release-freeze kill switch**: if the project declares `release_freeze: "<reason>"` in AGENTS.md / CLAUDE.md, halt immediately with that reason and do not proceed. Otherwise, a very quick analysis to identify any information likely to be needed from the user *given the specific context of the work being released*. If nothing is genuinely uncertain, ask nothing and move straight to Phase B. Do not invent questions; do not ask out of habit. The default is zero questions.

2. **Phase B — Unattended prep to a gated-ready default branch (or, on pr-fallback only, a mergeable PR).** Discovery, breaking-change audit, version bump, release notes, CI setup (binaries/tap only), local gate, commits. End by reporting current state, anything messy, and any concerns. Then **only stop for confirmation if a serious concern arose**. If everything is clean, proceed to Phase C without asking.

3. **Phase C — Complete the release.** On **gated-push**: push default (hook runs the gate), `gh release create`, watch `release.yml` only, **upgrade and restart the local install (including any supervised daemon), verify the running service**, report. On **pr-fallback**: squash-merge via `merge.sh`, then the same tag / `release.yml` / brew steps. **Never end `/release` by telling the owner to restart a service or upgrade manually** — that work is part of the skill, not a footnote.

The detailed substeps below are sequenced under these three phases. Where the previous workflow asked *"Proceed to Phase N+1?"* between substeps, that question is gone — substeps run back-to-back unless something in Phase B's concerns list fires.

**Push and tag.** The original invocation authorises the push, tag and
install in a straight-through run, subject to the repo's gates. If a run
was interrupted, amended or resumed from a hold, reconfirm with the owner
before the next push or tag. A notify-set run may resume without
reconfirmation if the release tree still matches the recorded reviewed
commit, the gate remains valid and the owner has cleared any explicit
hold. A held store release always requires reconfirmation.

### Phase A: Up-front clarification

#### A.0: Release-freeze check (kill switch)

**Before any other Phase A work**, run `~/.claude/skills/release/discover.sh` and read the `# release_freeze` field. If it is anything other than `(none)`:

- **Halt immediately.** Do not proceed with any further discovery, version bump, release-notes drafting, branch creation, push, or PR work.
- Print the freeze reason verbatim to the user, with a one-line summary: *"This repo declares a release freeze in AGENTS.md / CLAUDE.md. /release is blocked until the directive is lifted."*
- Tell the user explicitly that lifting the freeze requires editing the project's AGENTS.md / CLAUDE.md: remove the `release_freeze:` directive AND switch any port-freeze gate profile back to `base`.
- Do not offer to lift the freeze on the user's behalf, do not suggest workarounds, do not propose bypassing the gate profile. The freeze exists because the product is in a state where shipping is wrong; that judgement is the user's to revoke.

The `release_freeze:` directive is a single line of the form `release_freeze: "<reason>"` in AGENTS.md or CLAUDE.md (mirrors `homebrew_tap: disabled`). Projects in port/rewrite/migration phases use it to make the freeze explicit and machine-checkable.

If `# release_freeze` is `(none)`, proceed to the rest of Phase A below.

#### A.0a: Store products — version in flight (kill switch for the bump)

**Applies when the project's `## Gates` profile is `game`, or the repo has a
`docs/releases.yaml` store ledger.** These products ship through App Store /
Play processes that outlast a session, and everyone tracks that work by the
version number. Before any other Phase A work:

```
make release-inflight
```

- **Fails / prints `IN FLIGHT`** (a platform row for the current version is
  not `live` on its production track and not `halted` / `rejected`; `live`
  on `internal` / `testflight` is *not* done): **the release is another
  build of that version.** Skip B.4's version selection entirely; do not run
  `make bump-version`; do not invent a "next" number. The cut is the
  project's hotfix path — `make release` (or the platform target) — which
  bumps only the build number / versionCode, logs the ledger, and records the
  TestFlight build on GitHub itself. Say in the Phase B report that the
  version was held because it is in flight.
- **Prints "not in flight"**: a new version is legitimate; `make bump-version`
  is the only way to choose it (MINOR bump, Hard rule #6 still applies).
- `ALLOW_VERSION_BUMP=1` exists for the owner to type in their own words. The
  skill never sets it, and "the user asked for a release" is not that.

Why the version in flight is a hard stop: on 2026-09-12 "let's go for a release" on
stock-car-racing was executed as `bump-version` → 3.26 while 3.25 was still
on TestFlight / Play internal and every Slack ticket was numbered 3.25.
Unwinding it cost a rebuild, a stray TestFlight build that the API key could
not expire, a deleted tag, and ledger surgery.

#### A.1: Clarification

Do a fast scan of the repo (latest tag, commits since, working-tree state, version era, project type) and decide whether any of the following are genuinely ambiguous:

- The desired version bump differs from the default minor (only ask if there's a concrete signal — e.g., user said "patch release" earlier, or commits clearly indicate breaking changes that warrant a fork rather than a bump).
- The release scope is unclear (e.g., uncommitted WIP unrelated to the release, or a pile of unpushed commits that may or may not be part of this release).
- **Open PRs carry post-tag work** (`open_prs_with_release_work` reports a count > 0 from `discover.sh`). On **gated-push**, ask only when an open PR's commits are *not* already on default and might belong in this release — options: (a) wait for that PR to land then release, (b) land its commits onto local default (cherry-pick / merge) then release, or (c) release current default and leave the PR for a later cut. On **pr-fallback**, also offer bundling release-prep into that existing PR (one PR per objective). Skip the question when listed PRs are clearly orthogonal (dependabot, draft RFCs).

  **Check an open PR for duplication before folding it.** If the feature is already on master, close the PR as superseded (cite the master commit) and release master as-is — do not cherry-pick on top of its own successor.
- A pre-1.0 → 1.0 transition is plausible and the user hasn't signalled intent. Note: a 1.0 cut is a **major** bump that the agent never initiates on its own — only the user can request it. If they do, B.3a's gate fires.
- An MCP-server or service definition gap is suspected and the user's preference (ship anyway / block) is unclear.

If **none** of these apply, ask nothing. Proceed to Phase B silently. The whole point is that asking is the exception, not the rule.

If something does apply, ask only the specific questions that matter, in one batch. Do not enumerate the full discovery report — the user already knows what they pushed.

### Phase B: Unattended execution

Run the substeps below back-to-back without approval gates. Only halt at the **end** of Phase B if a serious concern arose.

#### B.1: Discovery

Assess the project's current release state. **Start by running the companion discovery script:**

```
~/.claude/skills/release/discover.sh
```

(It is already `chmod +x` — do **not** wrap it in `bash`, just invoke the path as the command.)

This script gathers all Phase 1 data **and** the inputs Phases 2 and 3 need (latest tag, commits since last tag, version era, build system, project type, CI workflows, Homebrew tap, repo description, version macros, vendored dependency licences, working tree status) in one invocation. Do **not** separately run `git tag`, `git log <last-tag>..HEAD`, or `gh release list` — the script already emits that data. Note that `# commits_since_last_tag` is computed against the repo's **default branch** (reported as `# default_branch` / `# release_ref`), *not* your checkout — so a feature-branch checkout no longer misreports its own commits as releasable. If `# release_ref` carries a `NOTE: HEAD is on '<branch>'…` warning, the working tree is on a non-default branch and the tag delta reflects what would actually ship from the default branch (the real release scope) — heed it, not the checkout. Parse its output, then verify or supplement the following items as needed:

1. **Existing releases**: The script's `# tags`, `# latest_tag`, and `# releases` sections cover this. `# latest_tag` is the most recent semver tag — use it directly for subsequent phases.

2. **Build system**: Determine how the project builds — cvfile, mkfile (legacy), Makefile, go build, cargo, cmake, etc. If the project has a `cvfile` (or legacy `mkfile`), run `cv --help-agent` to get build instructions and understand the cv syntax. cv binaries are available from https://github.com/marcelocantos/cv. Check for a distribution generation target (e.g., `make dist`, `cv dist`) that produces release artifacts (amalgamated headers, bundled files, etc.) that are checked into the repo. Note the target name for Phase 5.

3. **Project type**: Determine whether the project produces standalone binaries or is a library/tool that users consume as source. This affects whether CI binaries and Homebrew tap are relevant.

4. **CI workflows**: Check for existing `.github/workflows/` files, especially any release-related workflows.

   **Default-branch CI status** — `discover.sh` reports the conclusion of the latest completed push run on the default branch as `# default_branch_ci_status`. On **gated-push** this is informational only (local gate is authoritative; leftover test.yml must not block the cut). On **pr-fallback**, a red baseline is a near-certain pre-release block — triage as below.

   - `success` — proceed normally.
   - `failure` / `cancelled` / `timed_out` / `action_required` — **triage**. Pull the failing job log (`gh run view <runId> --log-failed | tail -60`), classify what broke, and decide:
     - **Code/test failure the release prep should also fix**: roll the fix into the release-prep commits. On pr-fallback, mention it in the PR body.
     - **Infrastructure failure orthogonal to artifacts** (e.g. expired deploy token): name it in the Phase B report and move on. A red `test` job is not infrastructure.
     - **Pre-existing broken-test target CI doesn't run**: file a bullseye follow-up, note Deferred, proceed. Do **not** silently delete broken tests as release prep.
     - On **gated-push**, do not wait for a re-run of test.yml to go green before tagging.
   - `skipped` / `neutral` — glance; usually fine.
   - `(no completed CI runs on <branch>)` — first release or no workflows; proceed.

5. **Homebrew tap**: Read `homebrew_tap_repo` and `homebrew_publisher` from `discover.sh`; check that the tap exists and whether it already has a formula for this project (`# homebrew_tap` lists its Formula/). **When `homebrew_publisher` is `tapper`**, the token lives in the dev Mac's keychain: run `tapper token verify` and, if it fails, `tapper token import-gh` (or `import-op`); there is no Actions secret to manage and the rest of this step does not apply. **When it is `homebrew-releaser`**, also check that the **`HOMEBREW_TAP_TOKEN` action secret is set on this repo** — `discover.sh` reports this as `homebrew_tap_token_secret` (`set` / `missing`). homebrew-releaser reads this secret to push the generated formula into the tap; when it's missing, the job fails with the unhelpful error *"You must provide all necessary environment variables."* on the first release.

   **Existence only on the happy path — no proactive `op read`.** Action secrets are write-only: `set` means a value was stored, not that it still authenticates. That is fine. The token lives in CI so releases do not require local 1Password every time. Do **not** refresh `HOMEBREW_TAP_TOKEN` on every release, and do **not** probe the 1Password source PAT during discovery (that was removed from `discover.sh` for the same reason — Touch ID spam).

   **When `homebrew_tap_token_secret` is `missing`** (first release of a new repo, or never set): set it once from 1Password before tagging, using the **guarded** form below. When it is already `set`, leave it alone and proceed.

   **When the homebrew job fails** after the tag (opaque `401 Unauthorized`, or *"You must provide all necessary environment variables"*): then — and only then — refresh from 1Password with the same guarded form and `gh run rerun <run-id> --failed`. If refresh still 401s, the PAT itself has lapsed: mint a new fine-grained PAT with access to the tap repo (`homebrew_tap_repo`), update the 1Password item, refresh again, re-run. See Phase C step 8 and B.6 known issues.

   **Guard the read — never pipe `op` straight into `gh secret set`.** If the 1Password CLI session is locked (`op` prints `account is not signed in` / `authorization timeout` to *stderr* and writes nothing to stdout), a bare `op read … | gh secret set …` pipes an **empty value** and silently overwrites a previously-valid token with nothing. Always read to a temp file, verify it's non-empty, and only then set the secret; on failure, surface `op`'s error and leave the existing secret untouched:

   ```bash
   tok=$(mktemp); trap 'rm -f "$tok"' EXIT
   if op read "op://Personal/GitHub Homebrew Tap PAT/token" > "$tok" 2>/tmp/op.err && test -s "$tok"; then
     gh secret set HOMEBREW_TAP_TOKEN --repo <owner>/<repo> < "$tok"
   else
     echo "op read failed — secret left unchanged:" >&2; cat /tmp/op.err >&2
     # If op is merely locked, the user can unlock (fingerprint/password) and you
     # retry; an interactive `op read` often succeeds via the desktop-app
     # integration even when `op whoami` reports "not signed in". Do NOT set the
     # secret from empty/error output.
   fi
   ```

   **Tap opt-out.** Some projects deliberately skip Homebrew distribution — e.g., a package manager that replaces Homebrew can't coherently ship via a tap. Opt out by adding a `homebrew_tap: disabled` directive to the project's AGENTS.md / CLAUDE.md (mirrors existing directives like `delivery:` and `profile:`). `discover.sh` honours the directive and reports `# homebrew_tap` as `(disabled — project declares homebrew_tap: disabled)` and `# homebrew_tap_token_secret` as `(n/a — tap disabled)`. When you see either sentinel, skip the tap checks entirely, skip Phase 4 step 2 (homebrew-releaser job), and skip Phase 5 step 9 (local `brew install` verification). Note the opt-out in the Phase B report instead.

6. **Repo description**: Check that the GitHub repo has a description set (`gh repo view --json description`). homebrew-releaser crashes on null descriptions. If missing, set one with `gh repo edit --description "..."`. Also verify the description is **accurate and up to date** — stale descriptions (e.g., referencing renamed concepts) should be updated.

**Fan out items 7–11.** The next five items are independent read-only investigations. Spawn one explore/general-purpose subagent per item in a single message and have each return a short digest. Spawn-prompt rule: "investigate and report findings — do **not** commit, do **not** push, do **not** open a PR. The parent will collect digests and decide what to fix in the release-prep commits." Items 1–6 and item 12 stay in the parent.

7. **CLI flags audit**: If the project produces standalone binaries, check that the following flags exist and work:

   - **`--version`**: Search the codebase for how the version string is set — hardcoded strings, constants, build-time injection (e.g., `-ldflags -X`, `#define VERSION`). Report whether it exists, where the string is defined, whether it matches the latest tag, and how it gets updated. The Homebrew formula `test` block relies on this.
   - **`--help`**: Verify the binary prints usage information. Most CLI frameworks provide this automatically.
   - **`--help-agent`**: Check whether the binary can emit its agent guide (e.g., `agents-guide.md` or `AGENTS-<PROJECT>.md`) for use by coding agents. The output should be prefixed with the `--help` usage text (flags and descriptions) so agents get both CLI reference and domain guide in one call. For Go programs, embed the guide with `go:embed` and capture `flag.PrintDefaults()` into a buffer to prepend it. For other languages, equivalent embedding or a bundled string constant.

   Flag any that are missing.

8. **Agent guide**: Check whether the project has an `agents-guide.md` (or equivalent). This applies to **all project types** — both standalone binaries and libraries:

   - **Libraries**: Must have `agents-guide.md` in the project root (or co-located with dist files if the library distributes as `dist/`). The guide should cover: what it does, how to include it, key API surface, common patterns, and gotchas. Flag if missing.
   - **Standalone binaries**: Should also have `agents-guide.md` as the source for `--help-agent` output (checked in step 7 above). If `--help-agent` exists but there's no standalone `agents-guide.md`, that's acceptable. If neither exists, flag both.

   Also verify that the README mentions the agent guide for discoverability (e.g., "If you use an agentic coding tool, include `agents-guide.md` in your project context").

   **Gotcha staleness check**: If the agent guide contains a "Gotchas" section (or equivalent list of known caveats), read each gotcha against the commits in this release. A release that *fixes* a behaviour previously described as a gotcha leaves a stale entry behind — future agents reading the guide will work around a problem that no longer exists, or worse, re-introduce it defensively. Look especially for commits whose messages mention parity fixes, removed workarounds, or "no longer needed" language. For each stale gotcha, either delete it, or rewrite it to reflect the new behaviour (e.g., a "was a hazard, now fixed" note if the historical context is useful). Flag any you find as a release-PR change rather than silently merging release notes over a stale guide.

   **MCP servers** (detected by MCP dependencies in the manifest, a `serve` subcommand, or "MCP" in the project description): The agents-guide and README must include complete installation instructions. The agents-guide must explicitly frame installation as a **multi-step process** and state that installation is not complete until all steps succeed — agents that see only `brew install` will stop there.

   Required steps (all must be documented):

   - Binary install command (e.g., `brew install <tap-owner>/tap/<project>`, where `<tap-owner>` is the owner half of `homebrew_tap_repo`)
   - **Service start command** (e.g., `brew services start <project>`) — if the server runs as a persistent daemon, a Homebrew service definition is required (see Phase 4 step 3). Flag if the project listens on a port but has no service definition.
   - Grok Build: `grok mcp add --transport http <name> http://localhost:<port>/mcp` (writes `~/.grok/config.toml`)
   - Claude Code: `claude mcp add --scope user --transport http <name> http://localhost:<port>/mcp` (global install to `~/.claude.json`)
   - Generic MCP client JSON config block for other tools
   - Explicit note that the agent session must be restarted after registration
   - **Verification steps** — how to confirm the server is running:
     - Pre-restart: `lsof -iTCP:<port> -sTCP:LISTEN` to confirm the process is listening. Include an explicit warning **not to use `curl`** — MCP endpoints only respond to POST requests with a JSON-RPC body, so a plain GET or empty POST returns nothing, which agents misread as "server not ready" and enter unnecessary diagnostic loops.
     - Post-restart: call a lightweight MCP tool (e.g., a stats or ping tool) to confirm end-to-end integration.

   These instructions must be specific and exact — not vague pointers. Agents that lack precise commands will improvise incorrect paths (wrong config files, wrong scope flags, wrong binary names, plain HTTP health checks). Flag any missing or imprecise steps.

9. **README**: Check that a `README.md` (or `README`) exists in the repo root and covers the essentials: what the project is, how to install or build it, how to use it, and a licence mention. A missing README is a blocker — every public release needs one. Flag if missing or if key sections (install/build, usage) are absent.

   **Content freshness**: Compare the README's feature/syntax documentation against the current codebase (AGENTS.md / CLAUDE.md syntax section, agent guide, or equivalent authoritative source). Flag any features present in the agent guide or agent docs that are missing from the README. New features being released should be documented in the README before tagging.

   **Quick start for agent-installed tools**: If the project is an MCP server or agent tool, the README should include a "Quick start" section with a copy-pasteable prompt that users can give their agent (e.g., *"Install X from &lt;repo URL&gt; — brew install, start the service, register it as an MCP server, and restart the session. Follow the agents-guide.md in the repo."*). This is distinct from the agents-guide (which the agent reads) — it's for the human who wants to say "install this" without spelling out every step. A fenced code block is ideal since GitHub renders a copy button on them. Flag if missing.

   **Own licence file (blocker)**: Verify the project ships its *own* top-level licence text — a `LICENSE`, `LICENCE`, `COPYING`, or equivalent file in the repo root. This is distinct from a mere README mention and from item 10 (third-party attribution): a declared licence with no actual licence text is a real gap, and the individual signals each look green without it (SPDX field set in `Cargo.toml`/`package.json`/`pyproject.toml`/etc., README says "Apache 2.0", a `NOTICE` file exists for dependencies). Specifically:
   - Confirm the file exists. A declared SPDX licence with **no** root licence file is a blocker — add the canonical text before tagging.
   - Confirm the detected licence type matches the declared SPDX field (e.g. don't ship a `license = "Apache-2.0"` manifest alongside an MIT `LICENSE`).
   - Confirm any README link to the licence resolves — `[LICENSE](LICENSE)` pointing at a non-existent file is a dead link and a tell that the file was never added.

10. **Third-party licence attribution & compatibility**: Scan the project for vendored or bundled third-party code — check `vendor/`, `third_party/`, `extern/`, or similar directories, and any headers/sources copied into the project. For each dependency found:
   - Identify its licence (MIT, BSD, Apache 2.0, etc.)
   - Check whether the project includes proper attribution — a root `NOTICE` file listing each dependency with its licence text or a reference to it. `NOTICE` (bare, singular, no extension) is the canonical filename: the form Apache-2.0 §4(d) names, and the fleet convention. `discover.sh` reports any other spelling (`NOTICES`, `NOTICES.md`, `THIRD_PARTY_NOTICES.md`, …) as a `drift:` line — resolve it with `git mv <old> NOTICE` plus a sweep of every reference (README, docs, `Makefile`, packaging lists, `hygiene.yaml` evidence pointers, CI path filters) before tagging.
   - Flag any missing attributions. These must be resolved before release — distributing code without required attribution is a licence violation.
   - **Licence compatibility (blocker)**: Flag any bundled component whose licence is incompatible with the project's own licence — most importantly copyleft (GPL/AGPL/LGPL) content vendored into a permissively-licensed (MIT/Apache/BSD) distribution. A single GPL file shipped in an Apache-2.0 binary taints the whole distribution. Also treat **unlicensed files copied from a copyleft-licensed upstream as copyleft by default** (a file with no licence header, taken from a GPL project, inherits that project's GPL). These must be removed or relicensed before release.

   This check applies to **all** bundled content, not just `vendor/` directories: copied header-only libraries, embedded source files, generated/bundled code, and **embedded data resources** — themes, icon/sprite data, fonts, sample datasets, and anything pulled in via `include_str!`/`include_bytes!`/embedded asset bundles. Embedded data files are the most commonly-missed vector because they don't live under `vendor/` and carry their own per-file licences (often in front-matter or sidecar files) that differ from both the project licence and each other.

11. **Language bindings / wrappers**: Check for language-specific bindings or wrappers in the repo (e.g., `go/`, `python/`, `wasm/`, or similar directories). If found, verify their test suites cover the features being released. Flag any new features that lack binding-level tests. Bindings that lag behind the core implementation should be updated before tagging.

12. **Working tree**: Verify the working tree is clean and up to date with the remote. If there are uncommitted changes or unpushed commits, flag them before proceeding. If the changes are unrelated WIP, the standard resolution is: `git stash push -u -m "WIP: ..."`, proceed with the release, then `git stash pop` at the end. Always restore the stash after the release completes.

    Read `# shipping_path` from discover.sh **before** Ahead-N handling.

    **Ahead-N on `gated-push` (default):** when `unpushed` ≥ 1 on the default branch, those commits are part of what will ship. Leave them on default; add release-prep commits on top; Phase C pushes once. Do **not** open a PR. Do **not** squash away atomic history unless the owner asked for a local squash before push. If HEAD is on a non-default branch, check out / fast-forward the default branch first (or halt and ask if the feature branch is the intended release scope).

    **Ahead-N on `pr-fallback` only:** choose by `# merge_strategy`:
    - **`merge-commit-allowed`** — fast-forward push unpushed commits to origin first, then open the release PR with only release-prep commits.
    - **`squash-only` / `rebase-allowed` / gh-unavailable** — bundle unpushed + release-prep into one feature branch and one PR; note squash collapse in the Phase B report.
    - If fast-forward is selected but not practical (origin has commits local lacks), fall back to the bundled PR.
    Do not use a two-PR variant.

    Resolve this before committing release-prep so later phases operate on a settled tree.

13. **macOS shell-script compatibility (bash 3.2)**: macOS ships **bash 3.2**
    (Apple froze it at the last GPLv2 release), so this applies to *every*
    shell script the release distributes for anyone to run on a Mac — not just
    the ones CI invokes, and not just build/install scripts. A product whose
    runtime *is* a shell script (an ingest pipeline, a wrapper, a daemon
    launcher) is the highest-risk case and the easiest to overlook, because
    nothing in CI or on the dev Mac executes it under 3.2.

    Constructs to grep for:
    - `declare -A` (associative arrays), `mapfile` / `readarray` — bash 4+,
      hard failures (`mapfile: command not found`, which `set -e` turns into an
      aborted run).
    - `"${arr[@]}"` on a possibly-empty array under `set -u` — bash <4.4
      errors with "unbound variable"; needs the `${arr[@]+"${arr[@]}"}` guard.
    - **Multi-line process substitution** — `< <(` whose body spans lines dies
      at *runtime* with ``bad substitution: no closing `)' in <(``. Restructure
      through a temp file.

    `bash -n` catches **none** of these — including the process-substitution
    case, which parses cleanly and then fails when reached. Grepping is a
    starting point, not the check.

    **The check is a CI job, not a grep.** A grep is a one-time audit that
    decays the moment someone writes `mapfile` again; per the *Verification
    honesty* directive, an oracle is a loop, not an artifact. If the project
    distributes shell scripts for macOS, it needs a macOS CI job that:
    - **asserts `/bin/bash` really is 3.x** — without this the job can pass
      while testing nothing, which is worse than not having it;
    - syntax-checks every distributed script under `/bin/bash`;
    - runs the script test suite with bash 3.2 shimmed first on `PATH`
      (`ln -sf /bin/bash "$RUNNER_TEMP/bash32/bash"`), so `#!/usr/bin/env bash`
      in the scripts *and their test mocks* resolves to 3.2.

    Verify locally the same way — `/bin/bash` on this machine is 3.2.57, the
    same version the runner has. The trap is that the bug is invisible locally
    when Homebrew's bash 5.x shadows `/bin/bash`, and invisible in CI when the
    script suite runs on Ubuntu: neither oracle covers the combination that
    actually fails.

    **Sibling trap — missing GNU tools degrade silently.** The same class bites
    without any bash-version involvement: macOS has no GNU `timeout`, `sed -i`
    semantics differ, `stat` flags differ. A script that probes for a tool and
    carries on without it (`TIMEOUT_BIN="$(command -v timeout || true)"`) turns
    a missing dependency into a *silently disabled feature* — in one real case,
    every per-call timeout and the run watchdog became no-ops, removing the
    protection that stops a stalled call wedging all future scheduled runs.
    Check that any such tool is a **declared formula dependency** (e.g.
    `coreutils`), and that the CI job installs it so the guarded path is
    genuinely exercised rather than skipped.

    This is a parent-context check, **not** part of the items 7–11 fan-out.
    Any hit is a release-PR fix, not a post-tag surprise — and if
    `release.yml` builds the affected script, the surprise lands only *after*
    the tag is cut.

Proceed straight to B.3 — no approval prompt.

#### B.3: Breaking change audit (post-1.0 projects only)

**Skip this substep** if discover.sh's `# version_era` reports `pre-1.0`.

For post-1.0 projects, audit all changes since the last release for backwards-incompatible changes. This is a **hard gate** — if breaking changes are found, the release **must not proceed**.

**What constitutes a breaking change:**
- Removing or renaming public API functions, types, methods, or fields
- Changing function signatures (parameter types, return types, parameter order)
- Changing the semantic behaviour of existing functions in ways that break callers
- Removing or renaming CLI flags/subcommands
- Changing configuration file format in non-additive ways
- Changing wire/file/output formats that existing consumers depend on
- Removing or narrowing enum variants, error types, or other extensible constructs
- Tightening input validation that previously accepted valid input

**Audit procedure:**

1. **Diff the public surface**: Run `git diff <latest-tag>..HEAD` against the project's public-surface files — exported headers (`*.h`, `*.hpp` outside `internal/` or `private/`), exported source symbols, CLI entry points (flag/subcommand definition sites), and any wire/config schema files. For Go, focus on capitalised identifiers in non-`internal/` packages; for Rust, on `pub` items outside `pub(crate)`; for C/C++, on items in installed headers.

2. **Classify each change** as additive (new functions, new optional fields, new CLI flags) or breaking (anything in the list above). Additive changes are fine for a minor release.

3. **If no breaking changes found**: Report the audit results and proceed to B.4.

4. **If breaking changes found**: This is a **serious concern** that halts Phase B. Report each breaking change with specific file:line references. Explain that post-1.0 breaking changes are not permitted as a minor or patch release.

   **The project's stance on breaking changes is absolute**: there is no "v2.0" of the same product. If a project genuinely needs to break backwards compatibility, the correct path is to **fork the project into a new product**. For example, `foo` would become `foo2` — a new repository (or a hard fork of the existing one) starting at `v0.1.0`. The original `foo` continues to exist at its last stable version for existing users.

   Present this recommendation to the user and halt Phase B. Do not proceed with the release.

#### B.3a: Pre-1.0 → 1.0 gate (1.0 cut only)

**Skip this substep** unless the user has explicitly requested a `v1.0.0` cut from a pre-1.0 version. The agent never initiates a 1.0 transition; this gate only fires when the user has asked for one.

Apply the **Pre-1.0 → 1.0 gate** locked-in decision. This substep only checks it. Catalogue maintenance, retiring a legacy clock, and a standing review are `/stability`, in the repo being worked.

**Write the judgment.** Read `## 1.0 judgment` in `STABILITY.md`. The agent writes and maintains it, as the locked-in decision describes. If the section is missing, or stale against the last breaking change, write or update it before the date check. Think about expandability and closure against the catalogue rows that bear on them — a cardinality frozen at one, an enum offered as exhaustive, a fixed layout, a Needs review or Experimental row, an open gap — and record whether any concern would force a fork. Name the rows the evaluation rests on. Commit the section.

The section is current when the commit that last touched it is after the last breaking tag, or the section names that tag or a later one. If the evaluation records a concern that would force a fork, halt Phase B and report that concern. The quiet period does not clear it. The owner can say to cut anyway; record that as the override in the Phase B report, and leave the concern in the section.

In the Phase B report, name any catalogue signal the judgment does not mention. A stricter condition written in the project's own `STABILITY.md` — a longer quiet period, N clean minor releases — still binds until `/stability` revises that file. Report it; do not waive it.

**Audit procedure:**

1. **Identify the last breaking release.** Walk back through the project's tags (use `# tags` from discover.sh) and identify the most recent tag that introduced a breaking change. If the project's STABILITY.md or release notes call this out explicitly, use that. Otherwise, diff each tag's public surface against its predecessor (same procedure as B.3) and find the most recent break. If unclear, ask the user. "Backwards-incompatible" matches the list in B.3.

2. **Write or refresh `## 1.0 judgment`.** Apply the check above. A missing or stale section is this step's work.

3. **Compute the gate date.** `gate_date` is the last breaking tag's date plus the quiet period in the locked-in decision. Read the tag date with `git log -1 --format=%aI <tag>`.

4. **Compare against today.**
   - If the judgment is current, records no fork-forcing concern, and today is on or after `gate_date`: the gate is satisfied. Proceed to B.4. In the Phase B report, state that the quiet period has elapsed and that the agent's judgment records no fork-forcing concern.
   - If today is before `gate_date`: halt Phase B and report the last breaking tag and date, the earliest eligible date, and the days remaining. A finished judgment does not override an open window.

**Bullseye integration:** projects pursuing 1.0 encode this as one sub-target blocking the showcase target, so `/cv` does not recommend the cut on a green clock alone. The target name records expandability of the contract and closure over the domain, with no breaking public change for the locked-in quiet period since the last breaking tag. Acceptance names the `## 1.0 judgment` section and a `not_before:` date computed from that period, with a clock-reset clause. When this gate halts for a project that has no such sub-target, offer to create one.

#### B.4: Version

Determine the next version number. **Do not ask for confirmation** — just use the version determined below.

1. **Changes since last release**: Use the `# commits_since_last_tag` output already produced by discover.sh — do not re-run `git log`. Summarise the changes.

2. **Determine version**: If `# latest_tag` is `(none)`, use `v0.1.0`. Otherwise, bump MINOR and reset PATCH to 0 (e.g., `v0.1.0` → `v0.2.0`, `v1.3.0` → `v1.4.0`). Only use a different bump if the user explicitly requested one.

3. **Update version string**: If the project has a hardcoded version string (found in Phase 1 step 7), update it to match the new version. Commit the change before proceeding. If the version is injected at build time (e.g., via `-ldflags` or CI env vars), verify the injection mechanism uses the tag correctly and no manual update is needed.

   **C/C++ libraries with version macros**: If the header defines version macros (e.g., `#define PROJECTNAME_VERSION "x.y.z"` with `_MAJOR`, `_MINOR`, `_PATCH` companions), update all four macros to match the new version. Verify consistency: the string must equal `"MAJOR.MINOR.PATCH"`.

   **Go module version constants**: If the project has Go wrapper modules with
   version constants (e.g., `Version = "x.y.z"` with `VersionMajor`,
   `VersionMinor`, `VersionPatch`), update them to match the new version.

   **Top-level package `Version` constant**: Some Go libraries expose a
   single top-level `const Version = "x.y.z"` (typically in a small
   `version.go` at the repo root) so consumers can report the library
   version at runtime. Detect with
   `grep -l '^const Version = ' *.go 2>/dev/null` at the repo root —
   if a match exists, update the quoted string value to the new version
   with the leading `v` stripped (e.g., `v0.10.0` → `"0.10.0"`). The
   tag itself keeps the `v` prefix; only the constant drops it.

   **No version macros found**: If a C/C++ library has no version macros at all, note this as a gap in the Phase B report. Don't block the release.

#### B.4a: Sweep leftover open targets (bullseye projects only)

**Skip this substep** if the project does not use bullseye.

Coded is done. A target whose fix is in this release should already
have been achieved in the landing PR. This step is a sweep for
leftovers, not a second lifecycle.

1. **Gather candidates.** Pull `🎯T*` references out of every commit message in `# commits_since_last_tag`. Add any still-active target whose name/acceptance describes work the release notes claim.

2. **Retire if the code landed.** If the fix is in the diff, retire it — even if acceptance still talks about a tag, Homebrew, or "the released binary". Do not keep a sibling whose only remaining work is `/release`.

3. **Leave it open only if the code itself is unfinished** (a criterion the diff does not satisfy, e.g. "documented in agents-guide.md" and the guide was not updated).

4. **List the retirements in the Phase B report.**

Do not create "v0.N.0 is shipped" / "released binary has the fix" targets. Shipping is `/cv`'s unreleased-fixes → `/release` path, not a target status. A recurrence after ship is a new report.

#### B.5–B.7: Concurrent bracket

B.5 (release notes), B.6 (release.yml creation), and B.7 (local gate / tests) **run concurrently**. The minimal harness:

1. As soon as B.4 step 2 has decided the version, kick off B.7's gate run in the background:
   ```
   Bash(command: "<local-gate-command>", run_in_background: true)
   ```
   The harness will notify when it finishes — do not poll, do not sleep.

   **`<local-gate-command>` preference order:**
   1. `make gate` / `cv gate` if the repo defines it (this is the owner gate).
   2. Else the exact suite a pre-push hook runs, if present.
   3. Else CI's exact test invocation from `.github/workflows/*` (flags included — sawmill v0.17.0 taught that `go test ./...` locally vs `-race` in CI ships bugs). If Makefile/`make test` diverges from CI, align them as a release-prep fix and prefer a pre-push hook so the gap stays closed.
   4. Else the project's documented test command.

   On **gated-push**, this local run *is* the blocking correctness gate — do not also wait for GHA test jobs. On **pr-fallback**, still run it locally; PR CI is an additional check after push.

   On **gated-push**, the repo's pre-push hook does not re-run this gate; it checks the attestation the gate wrote (`.git/gate-attestation` — see `~/.claude/gates.md`, "Pre-push hooks"). So the gate must run **in the clone that will push**, not only under `bin/gate -clean` in a temp checkout, or the hook has nothing to verify. If a gated-push repo's hook still runs the full suite, fix it as release prep: git opens SSH before the hook, and GitHub closes an idle connection long before a 25-minute gate ends (claudia, 2026-09-22 — two green gates, nothing pushed). This does not apply on **pr-fallback**: there the PR's GitHub Actions run is the oracle and takes as long as it takes.
2. In the foreground, draft release notes (B.5) and write the workflow file (B.6, if needed).
3. When the gate-run notification arrives, fold its result into B.7.
4. Only after all three substeps are settled do you commit the bundled release-prep changes.
   - **gated-push:** commit on the default branch. Do **not** open a PR. Push happens in Phase C (so a held-tag deferral can stop after local commits without having pushed).
   - **pr-fallback only:** run `~/.claude/skills/release/discover.sh --checked git push -u origin HEAD` on the feature branch and open a PR. **Name the PR for its contents — not the version** (squash title becomes the master commit message). No `Release` prefix and no version in the title — e.g. `TODO discovery covers all known roots`. Version lives on the tag / `gh release create --title`.

If any of the three fail, halt Phase B. See the Parallelization section.

#### B.5: Release notes

Draft release notes from git history.

1. **Gather material**: Use the `# commits_since_last_tag` output from discover.sh — do not re-run `git log`. Read the commit subjects (and look up merged PRs if needed).

2. **Draft**: Write concise release notes. Group changes by category where natural:
   - Added (new features)
   - Changed (modifications to existing behaviour)
   - Fixed (bug fixes)
   - Removed (deprecated features removed)

   Don't force categories — if there are only a few changes, a simple bullet list is fine.

3. **Display**: Print the draft release notes in the transcript so the user can see them. Do not wait for approval — proceed immediately. (The `changelog-reviewed` gate is automated, not manual.)

#### B.6: CI setup (conditional)

**Skip creating `release.yml`** if any of these hold:

- The project is a library without standalone binaries.
- A release CI workflow already exists and is working (`# artifact_builder` = `gha`).
- `# artifact_builder` is `local` (tapper-era: `scripts/release-package.sh` / `make release-dist` / `cv release-dist`). **Do not recreate `.github`.**
- `tapper.yaml` exists and there is no `.github/workflows/release.yml`. Local package + `tapper push` is the whole path (vellum, tapper, spyder).

If skipped because the builder is local: still confirm `tapper.yaml` is present when Homebrew is in play (B.1 step 5). Do **not** add a homebrew-releaser Actions job.

1. **Create release workflow** (only when `# artifact_builder` is `none` and the project is a binary with no local package script): Create `.github/workflows/release.yml` that triggers on `release` events (`types: [published]`). The workflow must **only build and upload artifacts** — it must **never create tags, releases, or draft releases** (the release already exists, created by `gh release create` in Phase 5). The workflow should:
   - Run tests
   - Build for macOS arm64, Linux x86_64, Linux arm64 using a matrix strategy
   - Package each binary as `<project>-<version>-<os>-<arch>.tar.gz`
   - Upload tarballs to the **existing** release with `gh release upload`

   **Cross-platform builds with CGO**: When the project requires CGO (e.g., for SQLite via `go-sqlite3`), cross-compilation is painful. Prefer **native ARM runners** (`ubuntu-24.04-arm`) for linux-arm64 builds over installing a cross-compiler (`gcc-aarch64-linux-gnu`). Native runners are simpler and more reliable. Use `runs-on: ${{ matrix.os }}` with per-target runner entries in the matrix. macOS arm64 builds on `macos-latest` (Apple Silicon) natively.

   **Generated/embedded files**: If the Makefile has copy or generate steps that feed `go:embed` (or similar compile-time embedding), CI must replicate those steps before building. For example, if the Makefile copies `agents-guide.md` to `internal/cli/help_agent.md` for `go:embed`, add an explicit step in the workflow (e.g., `cp agents-guide.md internal/cli/help_agent.md`) before the build step. Check for Makefile prerequisites of the `build` target that produce files listed in `.gitignore` — these are generated files that CI won't have.

   **cv-based projects**: If the project uses `cvfile` (or legacy `mkfile`) instead of `Makefile`, CI must install cv before building. Fetch the appropriate binary from `https://github.com/marcelocantos/cv/releases`. Example step:
   ```yaml
   - name: Install cv
     run: |
       CV_VERSION=$(gh release view --repo marcelocantos/cv --json tagName -q .tagName)
       curl -sL "https://github.com/marcelocantos/cv/releases/download/${CV_VERSION}/cv-${CV_VERSION#v}-linux-amd64.tar.gz" | tar xz -C /usr/local/bin cv
     env:
       GH_TOKEN: ${{ github.token }}
   ```
   Adjust the OS/arch in the tarball name to match the runner. Use `cv` instead of `make` in all build and test steps.

2. **Tap publishing**: Prefer **tapper** — add a `tapper.yaml` (`repo`, `tap.owner`/`tap.name`, `push.*` targets, `test`, `install_file: tapper/install.rb`, `formula_includes_file: tapper/formula_includes.rb`) plus a `release-tap` target/script that runs `tapper push --version <tag>` once the release assets exist; no Actions secret is needed and the tap can be any owner (see `marcelocantos/vellum` or `canticode/orthograph` for the shape). Only if the project must publish from CI, add a homebrew-releaser job that runs after binaries are uploaded, using [homebrew-releaser](https://github.com/Justintime50/homebrew-releaser):

   ```yaml
   homebrew:
     needs: build  # wait for binary uploads
     runs-on: ubuntu-latest
     steps:
       - uses: Justintime50/homebrew-releaser@v3
         with:
           homebrew_owner: <tap-owner>
           homebrew_tap: homebrew-tap
           github_token: ${{ secrets.HOMEBREW_TAP_TOKEN }}
           formula_folder: Formula
           version: ${{ github.event.release.tag_name }}
           install: 'bin.install "<project>" => "<project>"'
           target_darwin_arm64: true
           target_linux_amd64: true
           target_linux_arm64: true
           test: 'system bin/"<project>", "--version"'
           skip_checksum: true
           update_readme_table: true
   ```

   Key setup requirements:
   - **`HOMEBREW_TAP_TOKEN` secret**: A shared PAT for all repos is stored in 1Password as the source of truth; each repo holds a write-only Actions copy. On a **new** repo (`homebrew_tap_token_secret: missing`), set it once with the guarded `op read` → `gh secret set` form in B.1 step 5. Do **not** re-set it on every subsequent release — that is CI's job. Refresh only after a homebrew job failure (see known issues below and Phase C step 8).
   - The tap repo (`homebrew_tap_repo`) must exist with a `Formula/` directory.
   - Binary tarballs must follow the naming convention `<project>-<version>-<os>-<arch>.tar.gz` where `<version>` has **no `v` prefix** (e.g., `myapp-1.2.0-darwin-arm64.tar.gz`). homebrew-releaser strips the `v` from the tag when searching for assets.
   - The `install` and `test` fields must match the project's actual binary name and CLI interface.
   - Add `depends_on` if the binary needs runtime dependencies.

   **Known homebrew-releaser issues:**
   - **`skip_checksum: true` is required** when `HOMEBREW_TAP_TOKEN` is scoped to the tap repo only. Without it, homebrew-releaser tries to upload `checksum.txt` to the source repo's release and gets a 403.
   - **The GitHub repo must have a description set.** homebrew-releaser crashes (`TypeError: 'NoneType' object is not subscriptable`) if the repo description is null. Set it with `gh repo edit --description "..."` before the first release.
   - **Formula description truncation.** homebrew-releaser truncates the repo description to fit Homebrew's field limit (~80 chars). Keep repo descriptions concise to avoid mid-word cutoffs.
   - **Version detection from arch-specific URLs.** Without an explicit `version` input, homebrew-releaser auto-detects the version from download URLs. Platform-specific URLs like `foo-1.0.0-darwin-arm64.tar.gz` can confuse the parser — it may extract "64" from "arm64" instead of "1.0.0". Always set `version: ${{ github.event.release.tag_name }}` to override auto-detection.
   - **Stale `HOMEBREW_TAP_TOKEN` → opaque `401 Unauthorized`.** homebrew-releaser's first GitHub API call (`GET /repos/<owner>/<repo>`) fails with `requests.exceptions.HTTPError: 401` when the stored repo secret's PAT no longer matches the live one — even though `homebrew_tap_token_secret: set`. The binaries upload before this job, so the release is intact; only the tap formula is unpushed. This is the **intended** time to touch 1Password: refresh with the guarded `op read` → `gh secret set` form from B.1 step 5, then `gh run rerun <run-id> --failed`, then re-watch. Do not try to prevent this with pre-tag refreshes.

   **Lint the formula before you release it — `check-formula.py`.** The tap's formulae are generated and carry a `DO NOT EDIT` banner, so an offence discovered after the release cannot be fixed where it appears; it has to be fixed in the project fragment and carried by the *next* release. Run this first:

   ```
   python3 ~/.claude/skills/release/check-formula.py <project-dir> [--online]
   ```

   It renders the formula exactly as homebrew-releaser will — from `tapper.yaml` or the `homebrew-releaser` step in `release.yml` — then runs `ruby -c` and `brew style` on the result. `--online` additionally checks the GitHub repo's description and licence, which the generator reads and no project file contains. `--emit` prints the render. Its own oracle is `test-check-formula.sh`, which re-renders real projects and requires a byte-for-byte match against the formulae already in the tap; run that after touching either script.

   **The lint is mandatory on any release whose diff touches `formula_includes`, `install`, `test`, `depends_on`, or a `service` block — and on the first release that introduces one.** That is when a defect *enters* the formula, and it is the only moment at which it can be fixed before users get it. Running the lint on later releases still helps, but by then the offence has already shipped at least once. A `service` block is the highest-risk case and the easiest to skip, because it is written once, works, and is never looked at again: mnemo carried personal directories ahead of `/usr/bin` on its daemon's PATH — and `ENV["HOME"]` baked in at formula-load time — through every release from the one that added the block until a lint run finally read it. Nothing in the release flow reads the generated formula otherwise; `brew install` succeeding says nothing about what the service is running with.

   What it catches, and where the fix goes:

   - **Service PATH.** Use `std_service_path_env`, Homebrew's name for `#{HOMEBREW_PREFIX}/bin:#{HOMEBREW_PREFIX}/sbin:/usr/bin:/bin:/usr/sbin:/sbin`. Never write `/opt/homebrew` (wrong on Intel and Linuxbrew) and never interpolate `ENV["HOME"]` — that is the home of whoever ran the install, resolved when the formula loads rather than when launchd starts the daemon. Personal directories such as `~/.cargo/bin` or `~/.py/bin` ahead of `/usr/bin` mean anything planted there wins for a background service; if the daemon needs a tool, declare a `depends_on`. When the daemon needs a tool Homebrew does not package — an agent CLI such as `claude`, say — a `depends_on` is not available, so put `std_service_path_env` first and append the per-user directory behind it. The hazard is precedence, not presence: fixing it by deleting the entry silently breaks whatever spawns that tool, which no formula lint and no `brew install` will notice. Drop an entry only when you can name what it was for and confirm nothing needs it.
   - **Only one `on_macos` block.** The generator emits its own for the bottles, so a second one in `formula_includes` makes Homebrew reject the formula outright. Express a platform-only dependency as `depends_on "x" if OS.mac?`.
   - **`depends_on` order** must be alphabetical, and **heredoc bodies** must be indented uniformly — `<<~` strips the *common* leading whitespace, so one flush-left line leaves every other line over-indented in what the user reads.
   - **Description** comes from the GitHub repo, not from any file. Keep it under ~80 characters and phrase it the way `brew style` wants (`command-line`, not `command line`); fix it with `gh repo edit --description`.
   - **Licence** also comes from the repo. GitHub detects it from a root `LICENSE` file, and the formula's `license` field is filled at generation time — so adding `LICENSE` today fixes the formula on the **next** release, not retroactively. A formula with no `license` line means the repo had no detected licence when it was last released.

   **One class of offence is not yours to fix.** homebrew-releaser injects `formula_includes` above `desc`, so every formula that uses includes fails `FormulaAudit/ComponentsOrder: desc should be put before …`. The fix belongs upstream in Justintime50/homebrew-releaser. `check-formula.py` reports these as notes and does not fail on them; do not try to work around it in the project, and do not hand-edit the tap.

3. **Homebrew service definition** (conditional — persistent servers only): If the project is a long-running server (detected by: listening on a port, `--addr` flag, `serve` subcommand, MCP server), the Homebrew formula needs a service definition so `brew services start <project>` works. There are two approaches:

   - **`formula_includes`** in homebrew-releaser: Add a `formula_includes` field with a Ruby `service` block that configures launchd (macOS) and systemd (Linux). Example:
     ```yaml
     formula_includes: |
       service do
         run [opt_bin/"<project>"]
         keep_alive true
         log_path var/"log/<project>.log"
         error_log_path var/"log/<project>.log"
       end
     ```
   - **Manual formula edit**: If the publisher doesn't support the needed service options, edit the formula in the tap repo directly after the first release.

   The agents-guide should document both macOS (`brew services start`) and Linux (`systemd --user` unit file) setup. Flag if the project is a persistent server but has no service definition.

4. **Verify**: Show the workflow file to the user for review. Commit it to `master` and push before tagging.

#### B.7: Gate check

Enforce the project's delivery gates before releasing.

1. Read `# shipping_path` from discover.sh. Read the project's `## Gates` section from `AGENTS.md` or `CLAUDE.md` to determine the profile (default: `base`).
2. Read `~/.claude/gates/base.yaml` and the profile YAML (if not base). Merge them: profile gates add to base; `override: [gate: skip]` removes specific base gates.
3. Check each `pre-release` gate (and applicable `pre-merge` gates):
   - **automated**: Verify the condition. Report pass/fail.
   - **routed**: Delegate to the named skill — **except** on `shipping_path=gated-push`, do **not** route `pr-workflow` through `/push`. Treat `pr-workflow` / `ci-green` (PR-CI) as **N/A**; the local gate run in B.5–B.7 is the correctness oracle (`gate-green`). Never skip both `ci-green` and the local gate.
   - **manual**: Surface in the Phase B report at the end; do not present as an in-flight blocker.
4. If any applicable **automated** gate fails, that's a serious concern — surface it in the Phase B report.

**Run env-gated live tests as part of the `tests-exist` check.** Many projects gate expensive or API-costing tests behind an environment variable (`CLAUDIA_LIVE=1`, `RUN_LIVE_TESTS=1`, etc.). When verifying `tests-exist`, re-run with those variables set (or prefer `make live` / `make test-live` when documented). A pass that only ran the non-live subset is not sufficient for a release. Name skipped live backends as residue, not a pass.

**Shipping path — land release prep:**

- **`gated-push` (default):** Release-prep commits land on the **default branch**. No feature branch, no `gh pr create`, no `gh pr checks`, no `merge.sh`. Never `git push --no-verify`. If there is nothing to commit (no version string, no STABILITY snapshot, no dist, no other prep edits) and the tree is clean, skip the commit step and proceed to Phase C with a one-line note.
- **`pr-fallback` only:** Feature branch + PR; CI on the PR when present; squash-merge later via `~/.claude/skills/push/merge.sh` (never raw `gh pr merge`). Empty no-op PRs are still forbidden — if there is nothing to commit, skip the PR and proceed to Phase C.

```
# pr-fallback only:
~/.claude/skills/release/discover.sh --checked ~/.claude/skills/push/merge.sh <pr-number> master <feature-branch>
```

#### B.8: End-of-Phase-B report and decision point

Produce a brief report covering:

- `# shipping_path` used (`gated-push` or `pr-fallback`).
- Version selected and version-string updates applied.
- Local gate command + result; on pr-fallback also PR URL / CI status.
- Any messiness: rewritten tests, deferred items, infrastructure failures triaged, dist regen, stash/restore, etc.

Then **decide whether to proceed unattended**. Default is **yes — proceed straight into Phase C without asking**. Only stop and ask if a *serious concern* arose:

- Breaking change found post-1.0 (already halted in B.3).
- Tests were rewritten in a way that suggests a regression rather than a deliberate change.
- A licence-attribution gap that wasn't resolvable automatically.
- A `manual` pre-merge or pre-release gate fired (surface its prompt now).
- An unresolved **local gate** failure; on pr-fallback, also unresolved PR CI that overlaps release artifacts.

Use the release authority established at invocation for routine items.

**Defer the tag.** If the owner requests a hold, follow their instructions
on whether to land the prep commits and report the release as held.
Apply the push and tag reconfirmation rules before resuming.

If the report shows no serious concerns: print the report, say *"proceeding to Phase C"*, and continue.

If a serious concern fires: print the report with the concern called out at the top and ask one focused question (*"push/tag anyway, or stop here?"* on gated-push; *"merge anyway, or stop here?"* on pr-fallback).

### Phase C: Complete the release

Push (or merge), tag, and create the GitHub release. Run unattended unless something fails along the way.

**Re-entrancy and the held-release state.** Phase C is one continuous flow under a normal `/release` invocation — push/merge *and* tag *and* brew install. The split-in-time case only arises when the user interrupted Phase B to defer the tag:

- Land prep on default (gated-push push, or pr-fallback merge) and stop. Master is held-untagged.
- Further commits can land on master before the tag. Apply the
  reconfirmation rules against the release tree before resuming.

For a notify-set release, verify before publishing that the project gate
and cross-provider approval cover the tree to be shipped, including any
release-prep changes. Apply this check again before tagging if HEAD changed.

1. **Land on the default branch:**
   - **gated-push:** Ensure HEAD is the default branch with release-prep commits. Apply the push and tag reconfirmation rules above and check that Phase B's local gate passed. Run `~/.claude/skills/release/discover.sh --checked git push origin <default>` with hooks enabled. If a hook refuses the push, fix the issue and recheck the gate before retrying.
   - **pr-fallback only:** Squash-merge via `~/.claude/skills/release/discover.sh --checked ~/.claude/skills/push/merge.sh <pr-number> master <feature-branch>`. Bypassed-check / post-merge CI reporting from the old PR flow applies only here — and only as post-hoc signal, not as the owner gate.

   In the held-release case, stop after this step and report plainly; pick up at step 3a where the repo has one, otherwise step 5, when authorisation arrives.

2. **Validate version strings**: Before tagging, verify that any in-source version strings match the release version. For C/C++ projects with version macros, check that the `#define` values match the tag (strip leading `v`). Fail early if they don't — the version commit from B.4 should have already handled this, but double-check.

3. **Push check**: Ensure all commits (version bump, etc.) are on `origin/<default>` before tagging. After step 1, local default should already match origin; double-check with `git status -sb`.

3a. **npm preflight (only when the Makefile has a `publish-npm-preflight:` target).** Run it before anything is tagged. When resuming a held release, run it again before step 5: the default branch may have moved while the release was held.
   ```bash
   log=$(mktemp -t npm-preflight.XXXXXX)
   if ! make publish-npm-preflight VERSION=<ver-without-v> >"$log" 2>&1; then
     echo "npm preflight FAILED — do not create the release:" >&2
     tail -20 "$log" >&2
     echo "full log: $log" >&2
     exit 1
   fi
   tail -3 "$log"
   rm -f "$log"
   ```
   It reads the tip of origin's default branch, not the working tree. A failure stops the release before step 5.

4. **Regenerate distribution files / local package**: If `# artifact_builder` is `local`, build the tarballs **now**, before tagging:
   - `VERSION=<ver-without-v> make release-dist` if that target exists,
   - else `cv release-dist`,
   - else `scripts/release-package.sh <ver-without-v>`.
   Confirm `dist/<project>-<ver>-*.tar.gz` exist. These are the assets for step 5.
   If B.1 identified a committed dist generation target (e.g., amalgamated headers via `make dist`) that dirties the tree, commit those on `master` and run `~/.claude/skills/release/discover.sh --checked git push origin master` before tagging. `dist/*.tar.gz` from `release-package.sh` is gitignored — do not commit it.

4a. **Pre-tag dry-run of `release.yml` (only when it builds macOS artefacts via project scripts)**: If `release.yml` builds artefacts on macOS by running a project shell script (a `build-libs.sh`, a packaging script, or any non-trivial `run:` step — as opposed to a pure `go build` / `cargo build` matrix), dispatch its `workflow_dispatch` dry-run and confirm the **macOS** job is green **before** creating the tag:
   ```bash
   gh workflow run release.yml --ref <branch-or-master>
   rid=$(gh run list --workflow=release.yml --event workflow_dispatch --limit 1 --json databaseId -q '.[0].databaseId')
   gh run watch "$rid" --exit-status
   ```
   Rationale: macOS runners use bash 3.2 (see B.1 item 13) and differ from the dev Mac (Homebrew bash 5.x shadows `/bin/bash`), so a script that builds locally can still fail only on the runner. Because the real build fires on `release: published` — i.e. *after* the tag exists — a script bug there forces a **re-cut** (delete + recreate the release and move the tag). The `workflow_dispatch` dry-run builds and link-tests without uploading, so it catches the failure while the tag can still move freely. This is the dynamic complement to B.1 item 13 (which owns the standing CI job); run it whenever the release workflow's macOS path executes project shell scripts. Skip it otherwise.

5. **Create the release**: Use `gh release create` which both tags and creates the release. When `# artifact_builder` is `local`, attach the tarballs from step 4:
   ```bash
   ~/.claude/skills/release/discover.sh --checked gh release create <version> --title "<version>" --notes-file <notes-file> dist/*.tar.gz
   ```
   When `# artifact_builder` is `gha`, create the release without assets and let `release.yml` upload them:
   ```bash
   ~/.claude/skills/release/discover.sh --checked gh release create <version> --title "<version>" --notes-file <notes-file>
   ```
   The GHA path triggers `release.yml` (artifact build, and the homebrew-releaser job only when `homebrew_publisher` is `homebrew-releaser`). The local path has no workflow to watch.

6. **Sync local tags with the remote**: `gh release create` creates the
   tag on the remote but does **not** update the local `.git/refs/tags/`.
   Any tool that reads local tags immediately after a release (another
   `/cv` run, a manual `git describe`, a subagent spawned for follow-up
   work) will see the previous tag as the latest, re-detect the
   already-shipped commits as unreleased, and potentially recommend
   shipping them again. Close the gap here:
   ```bash
   git fetch --tags
   ```
   This is a git-protocol round-trip, not a `gh` API call — fast and
   cheap. Run it unconditionally after every `gh release create`. The
   downstream invariant this enforces is: *"after /release returns,
   local tags reflect reality."* Several other skills (notably `/cv`'s
   Step 0.5 "unreleased fixes" check) rely on that invariant holding
   and explicitly do **not** call `gh` for latency reasons, so it must
   be the release skill that keeps local state in sync.

6a. **npm publish (only when the Makefile has a `publish-npm:` target).** Run it on its own, not in parallel with steps 7 and 8, and branch on its exit status, never through a pipe.
   ```bash
   log=$(mktemp -t npm-publish.XXXXXX)
   if ! make publish-npm VERSION=<ver-without-v> >"$log" 2>&1; then
     echo "npm publish FAILED — the GitHub release exists but the npm package does not:" >&2
     tail -30 "$log" >&2
     echo "full log: $log" >&2
     exit 1
   fi
   tail -3 "$log"
   rm -f "$log"
   ```
   The target builds from origin's tag in a fresh checkout with a scrubbed environment and exits 0 only when the registry lists the version, so it is safe to re-run. Do not wire in a publisher that reads the working tree. On failure, do not delete the release or the tag; fix the cause and run the step again. Name the npm version in the step 10 report.

7. **Go module tags**: If the project contains Go modules in subdirectories
   (e.g., `go/sqlpipe/go.mod`), create subdirectory-prefixed tags for each
   Go module so that `go get` can resolve them. For a module at path
   `go/sqlpipe` and release version `v0.11.0`, create and push:
   ```bash
   ~/.claude/skills/release/discover.sh --checked git tag go/sqlpipe/<version> <version>
   ~/.claude/skills/release/discover.sh --checked git push origin go/sqlpipe/<version>
   ```
   Also update the Go module's version constants (if any) to match the
   release version during the Phase 2 version bump.

   **Run this in parallel with step 8.** The submodule tag push and `gh run watch` touch disjoint state. Kick step 7 off as a foreground action and start step 8 immediately after — or run step 8 in the background and do step 7 while it watches.

8. **Monitor release CI only**: Wait for **`release.yml`** (artifact build, and the homebrew-releaser job when that is the publisher) — not test.yml / specs.yml. Those leftover test workflows must not gate the cut. Skip this step entirely when there is no `release.yml` (assets were uploaded locally in step 5).
   ```bash
   gh run list --workflow=release.yml --limit=1
   gh run watch <run-id>
   ```
   **8a. tapper publish (when `homebrew_publisher` is `tapper`)**: once the release carries its tarballs (CI green, or uploaded locally), publish the formula from the dev Mac: run the project's target through the guard (`~/.claude/skills/release/discover.sh --checked make release-tap`, `~/.claude/skills/release/discover.sh --checked cv release-tap`, `~/.claude/skills/release/discover.sh --checked scripts/release-tap.sh <tag>`), else `~/.claude/skills/release/discover.sh --checked tapper push --version <tag>` in the repo root. A `missing token` error means `tapper token import-gh`; a 403 on the tap means the token lacks push on `homebrew_tap_repo`. **tapper runs homebrew-releaser in a container, so it needs a running Docker daemon** — after a reboot that often means OrbStack/Docker Desktop has not been started, and the error names the socket path.

   **Branch on the exit status, never on the output — and never through a pipe.** This is the one step in the whole skill where a missed failure is silent: by the time it runs the release and its assets are already published, so nothing downstream contradicts you. `brew update` then serves the *previous* formula, `brew upgrade` installs the *previous* version, and the run reports the new one as shipped. Piping the command into `tail`/`grep` for brevity makes `$?` the pager's status, which is 0 even when the publish failed:

   ```bash
   # WRONG — $? is tail's, and the real error may scroll past the window
   ./scripts/release-tap.sh | tail -4

   # RIGHT — status decides, output is kept for diagnosis
   if ! ~/.claude/skills/release/discover.sh --checked ./scripts/release-tap.sh >/tmp/tap.log 2>&1; then
     echo "tap publish FAILED — do not install; release is published but the formula is not:" >&2
     tail -20 /tmp/tap.log >&2
     exit 1
   fi
   ```

   Verified: `tapper` exits 1 and `scripts/release-tap.sh` propagates it, so the signal is there to be read — it is only lost by how the command is invoked. Do not start step 9 until this returns success.

   If CI fails, help diagnose — do not delete the release or tag without asking. **If only the `homebrew` job failed with a `401 Unauthorized` or *"must provide all necessary environment variables"*** (stale/empty `HOMEBREW_TAP_TOKEN`; see B.6 known issues), the binaries already uploaded — this is the failure-driven refresh path: use the **guarded** `op read` → `gh secret set` form from B.1 step 5 (never the bare pipe, which clobbers the secret with empty output when `op` is locked), then `gh run rerun <run-id> --failed`, then re-watch. Do **not** start the brew install in step 9 until this returns success — running `brew update` against a tap that hasn't received the formula yet will install the previous version.

9. **Install locally**: Only after step 8 returns success. This step is **mandatory** for projects with a Homebrew tap — do not skip it and do not ask for permission.

   ```bash
   brew update
   log=$(mktemp -t brew-upgrade-<project>.XXXXXX) && trap 'rm -f "$log"' EXIT
   brew upgrade <tap-owner>/tap/<project> 2>&1 | tee "$log" || \
     brew install <tap-owner>/tap/<project> 2>&1 | tee "$log"
   ```

   `brew update` is required to pull the fresh formula from the tap. Use `upgrade || install` so the command works whether or not the formula is already installed. **Always tee the full output to a temp file** — when something goes wrong, a `tail -5` of the truncated output never shows the actual failure mode, and you'll be guessing instead of diagnosing. Keep the `mktemp` path so you can inspect it if the verify step below fails.

   **Persistent services**: If the project is a long-running server, restart the daemon so the new binary takes effect. Prefer the project's documented supervisor when CLAUDE.md / `supervisor/` says **not** to use `brew services` (spyder on this Mac: `supervisorctl restart spyder` after `brew services stop spyder`). Only then fall back to:
   ```bash
   brew services restart <project>
   ```

   **When the daemon IS the product's interface, this restart is mandatory and the verify step below cannot catch skipping it.** `brew upgrade` replaces the binary on disk; the running process keeps executing the old image until it is restarted. So for an MCP server, a scheduler, or anything else consumers reach through a socket rather than by spawning it, omitting the restart leaves every consumer on the previous version while `<project> --version` — which runs the *new* CLI binary — happily reports the new one. The release then reports success against a signal that never looked at the thing consumers actually talk to.

   Restart it, then verify the **running process**, not just the binary:

   ```bash
   supervisorctl restart <project>        # or the project's documented supervisor
   # confirm the daemon came back on the new image, not just that something is up:
   ps -o command= -p "$(supervisorctl status <project> | awk '{print $4}' | tr -d ,)"
   ```

   Two failure shapes this catches that a version check does not: the supervisor
   restarted but the unit still points at a stale path (a tree build, an old
   Cellar path), and the daemon died on restart so nothing is listening at all.
   If the project exposes a port, `lsof -iTCP:<port> -sTCP:LISTEN` is the cheapest
   confirmation that it is genuinely serving again.

   **Exercise the release's actual change, not just `--version`.** A
   version check cannot fail no matter how broken the feature is. When
   the headline change is something the owner can see or do — a new
   command, a new flag, a changed output — run *that* on the installed
   binary before reporting success, and where an independent path to the
   same answer exists (the HTTP endpoint a CLI wraps, the library a tool
   wraps, the file a generator writes), get the answer both ways and
   compare. The comparison is the oracle; the version string is not.

   mnemo v0.99.0 shipped CLI counterparts for every MCP tool. It passed
   `--version`, passed a full test suite, and every command taking a
   positional argument silently returned the wrong answer: Go's `flag`
   package stops parsing at the first non-flag argument, so `mnemo
   search compaction --limit 1` searched for the literal string
   "compaction --limit 1" and reported "No results found". Nothing
   errored. It was caught only by running the same call through `curl`
   against the endpoint the CLI wraps and getting a hit the CLI did not.

   A corollary for the smoke test itself: **exercise flags and
   positionals together**. A check that uses one or the other misses the
   most common real invocation, which is both.

   **Verify the install**: Run `<project> --version` (or the equivalent) and confirm the output matches the released version. If it doesn't match, **inspect `"$log"` first** — the full upgrade output is there, including any "Failed to fix install linkage" warnings, missing-symlink hints, or Cellar-vs-bin-symlink mismatches. Then **fail loud**: print the expected version, the observed version, `which <project>`, and the relevant lines from `"$log"`. Common causes:

   - **Cellar populated but `bin/<project>` missing**: a formula-name collision with a published Homebrew cask shadows the symlink-creation step. `brew link --overwrite <tap-owner>/tap/<project>` resolves it; report the formula's name as a candidate for renaming if this recurs.
   - **PATH shadow**: a different `<project>` binary earlier in `$PATH`. `which -a <project>` shows all candidates.
   - **`brew upgrade` ran but skipped link**: the symptom is "Cellar has new version, `which` returns command-not-found, no obvious error in the truncated tail." This is exactly why `tee`-ing the full log matters; grep the log for `link` / `symlink` / `Error:` to find the actual cause.

   Do not enter a diagnostic loop of repeated `brew update` / `brew reinstall` attempts — the timing race that used to motivate that loop has been eliminated by the step-8 wait.

   **Never hand-edit the brew-managed tap working tree** at `/opt/homebrew/Library/Taps/<tap-owner>/homebrew-tap`. It is Homebrew's working copy of the tap, not a scratch space. Uncommitted edits there get autostashed and re-applied around the next `brew update`, which will trip a stash-pop conflict against the homebrew-releaser-regenerated formula and abort the next `brew upgrade` mid-release with a Ruby parse error full of `>>>>>>> Stashed changes` markers. Treat that state as a bug, not a workflow.

   **Non-Homebrew projects**: If the project has no Homebrew tap (e.g., a library, or a binary distributed another way), skip this step and note it in the Phase B report.

10. **Report**: Print:
    - Release URL
    - Homebrew install command (if tap was set up): `brew install <tap-owner>/tap/<project>`
    - Confirmation that the new version is installed locally: **CLI** `--version` output **and**, for MCP servers / supervised daemons, the **listening process** (supervisor status, port, pid, binary path). Do not suggest the owner restart supervisord or `brew services` — you already did that in step 9.

    For a notify-set release, give the owner one line after publication
    and applicable install verification with the repo, version and rollback.

    **Local publish scripts** (e.g. bullseye `scripts/release-publish.sh`) should embed the supervised restart and port/process check so `make release` cannot report success on a stale daemon.

10b. **Notify subscribers.** After the release exists and the step 10
    report is ready. This never decides whether the release succeeded,
    but a list that could not reach anyone must be reported as a failure.
    Quote every value you substitute. One notice per recipient for this
    tool and version; a recipient is told only after a sent fact exists.

    ```bash
    log=$(mktemp -t release-notify.XXXXXX)
    ~/.claude/skills/release/notify.py \
      --tool "<project>" \
      --version "<version>" \
      --notes-file "<notes-file>" \
      --release-url "<release-url>" \
      --upgrade "<upgrade-command>" \
      >"$log" 2>&1
    rc=$?
    cat "$log"
    echo "notify exit: $rc"
    rm -f "$log"
    ```

    `<upgrade-command>` is the one command from step 10:
    `brew upgrade <tap-owner>/tap/<project>` when a tap exists,
    otherwise the `go install` or `npm install -g` command for that
    release. One command, not one per platform. Keep it inside the
    quotes above.

    The log starts with one address-free `outcome:` line. Paste that
    line into the final report. Paste the block as well when the
    outcome is `block`. Do not add an address to the report.

    - `outcome: sent` — the notice went out by itself and was
      verified (address, subject and body as built, message id
      returned). No approval step exists: a release notice to the
      subscriber list is sent automatically at the end of every
      release (owner decision, 22 Dec 2026). The sender is the owner's
      Gmail connector through one `claude -p` call; no new credential.
    - `outcome: refused` — a correctness guard stopped the notice, with
      the reason on the next line: the notice or its links name a
      repository that is not public (or whose visibility could not be
      confirmed), or it contains a subscriber address. Fix the cause
      and run step 10b again. Never bypass it with `--repo-check off`.
    - `outcome: block` — no sender could start (`claude` is not on the
      PATH, or `--sender none`), so subscribers have not been told. The
      `reason:` line says why. The email body is only the text between
      `----- BODY -----` and `----- END BODY -----`. The Jevons
      Overseer sends it, then runs `notify.py --pending` and records
      the result with `notify.py --mark-sent --lines`. Do not send it
      yourself.
    - **Opt-outs.** Each notice ends with `reply "unsubscribe"`. Opt-outs
      live per tool in `~/.config/release/optout` (`<address> <tool>[,<tool>|*]`)
      and the sender refuses to address anyone listed for that tool. When
      a recipient asks to stop, record it at once with
      `notify.py --add-optout <address> <tool|*>`. Replies are not
      scanned automatically.
    - `outcome: handoff-waiting` — a handoff is already with the
      Overseer. Do not paste a second block.
    - `outcome: already-complete` — every current recipient has a
      sent fact.
    - `outcome: partly-sent` — counts only, with a `reason:`. A
      `failed-lines:` send recorded nothing and is retried by the next
      run. An `unverified-lines:` send may have gone out and is never
      resent (see `outcome: uncertain`).
    - `outcome: filtered (intended)` (exit 0) — every subscriber's own
      `tools=` list excludes this tool. That is the intended outcome:
      paste the line, with no alert. Never edit the list to change it.
    - `outcome: nobody` (exit 3) — no line could receive notices: the
      list is missing, unreadable, empty, all malformed or all opted
      out. This is a failed notice. The final report must carry its own
      line, `NOTICE NOT SENT: <project> <version>`, with the `reason:`
      and any `opted-out-lines:` or `malformed-lines:`. Never edit the
      list or the opt-out file to make the notice go out. The release
      itself still stands.
    - `outcome: failed` — the notice failed, with a reason that has
      no address.
    - `outcome: in-progress` — another run holds this release.
    - `outcome: uncertain` — a previous run died mid-send. The log
      gives two commands (`--settle delivered` and `--settle again`).
      Do not send those recipients again yourself.

    A non-zero `notify exit:` does not fail or undo the release, and
    never justifies a second release. A missing sender, an empty list,
    a failed send, or a script failure is news in the report. The log
    and exit status are what keep a miss from being silent.

11. **Clean the tree**: If `bullseye.yaml` is dirty, run
    `~/.claude/skills/release/finalize.sh <version>` to commit it
    locally (no push). Do **not** retire targets here. Achievement
    happened when the code landed (B.4a is the leftover sweep).
    Hunting for "the tag exists now" targets is how retirements
    lag the fix and then get shoved into the next push.

## Error handling

- If `gh` CLI is not installed or not authenticated, tell the user and stop.
- If the working tree is dirty, ask the user to commit or stash before proceeding.
- If CI workflow fails after tagging, help diagnose — do not delete the tag without asking.
- Never force-push or rewrite history.
- **Never let a pipe swallow an exit status.** `cmd | tail -n` reports the
  pager's status, not the command's, so a failed step reads as success.
  `PIPESTATUS` is not a reliable rescue: in a compound command, and
  especially one sent to the background, the array can be clobbered
  before you read it, leaving `GATE_EXIT=` empty while the wrapper exits
  0 — a gate that looks green and was never checked. Redirect to a file
  (`cmd > /tmp/gate.log 2>&1; echo "exit=$?"`) and branch on that status;
  read the file for detail. And never infer a pass from the *absence* of
  FAIL lines in filtered output: the filter that hides the noise hides
  the failure too. Where a
  step gates a later one — the tap publish before the brew install above,
  the local gate before the tag — branch on the exit status and keep the full
  output in a file for diagnosis. Truncating output for readability is fine;
  truncating it *through a pipe whose status you then test* is not.
- Run the entire skill unattended unless a serious concern arose during Phase B (see B.8). The ideal `/release` invocation finishes without asking the user a single question. Per-phase approval prompts are gone — do not reintroduce them.

## Commit messages under MCP-mediated executors

When running `git commit` through an MCP-mediated executor (e.g. `doit_execute`, or any tool that ultimately runs the command through a single-line `sh -c` invocation), **do not use the `git commit -m "$(cat <<'EOF' ... EOF)"` heredoc pattern**. The executor serialises the entire command into a single line before passing it to `sh -c`, which collapses all the newlines in the heredoc body onto one line. The heredoc terminator then sits on the same line as the message body and `sh` fails with `syntax error near unexpected token '('`, producing an empty commit message and aborting the commit.

The reliable pattern is to write the message to a temp file and pass it via `-F`. Always use `mktemp` for the path — a fixed path like `/tmp/release-commit.txt` will collide with leftovers from a prior run, and the Write tool refuses to overwrite an existing file without first Reading it, forcing a fallback to `rm -f` that needs user approval. `mktemp` sidesteps that:

```sh
# 1. Allocate a unique temp file and arrange cleanup on exit.
msg=$(mktemp -t release-commit.XXXXXX)
trap 'rm -f "$msg"' EXIT

# 2. Write the message to "$msg" with the Write tool (not echo/cat) to preserve formatting.

# 3. Commit from the file.
git commit -F "$msg"
```

Same applies to `gh pr create --body-file ...` and `gh release create --notes-file ...` — prefer the `-file` variants over inline `--body`/`--notes` with multi-paragraph content, and allocate the path via `mktemp` with a `trap` to clean it up. This pattern is MCP-safe, gives you a reviewable artefact on disk before the command runs, and avoids the stale-file collision. Under a direct shell (not via an MCP-mediated executor), heredocs work fine — but the skill should default to the `-F`/`--*-file` variants so it works identically in both environments.

## Skill improvement

After each release, reflect *silently* on whether any reusable insights were gained during the process — new edge cases encountered, better patterns discovered, additional checks that would have caught problems earlier, or workflow improvements that would benefit future releases across any project. Pay special attention to unexpected failures in companion scripts (e.g., `discover.sh`) or tool invocations encountered during the run — these may indicate bugs to fix in the skill or its scripts, not just one-off issues.

**Only surface this reflection if you have a concrete improvement to propose.** If nothing broke and no change is warranted, say nothing — do **not** announce that you reflected, that the run was smooth, or that there is nothing to recommend. A "no improvements needed" note is pure noise; its absence is the signal. When you *do* have a specific change, propose it against this skill file (or its companion files) and integrate only with user consent. This keeps the release skill evolving from real-world usage rather than hypothetical planning.
