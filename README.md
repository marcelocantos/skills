# Skills

Claude Code skills for use with `~/.claude/skills/`.

Also includes my global [`CLAUDE.md`](CLAUDE.md) directives and the [`convergence.md`](convergence.md) reference.

## Available Skills

- **[`/build-perf-audit`](skills/build-perf-audit/SKILL.md)** — Audit a build system for performance issues — profile the build, identify hotspots, match against known anti-patterns, and propose (or apply) fixes with before/after measurements. Use when a build is slow, when CI times are creeping up, or when you suspect caching/parallelism is misconfigured.
- **[`/commit`](skills/commit/SKILL.md)** — Stage and commit changes with an auto-drafted message.
- **[`/cv`](skills/cv/SKILL.md)** — Evaluate convergence gaps on active targets and recommend next work.
- **[`/docs`](skills/docs/SKILL.md)** — End-to-end documentation sherpa — audit, plan, and write all project documentation.
- **[`/entropy-audit`](skills/entropy-audit/SKILL.md)** — "Audit a whole repository or substantial code change for structural entropy: unclear top-level architecture, boundary violations, dependency cycles, redundant implementations, competing sources of truth, change amplification, dead code, needless abstraction, and broader SDLC drift. Use for deep code-quality reviews, architecture audits, technical-debt assessments, clean architecture or duplication concerns, modernization baselines, and periodic repository health reviews. By default run the entropy audit and then invoke the hygiene skill; use entropy-only to skip hygiene. Do not trigger for routine narrow PR review unless the user explicitly asks for architecture, redundancy, entropy, or repository-wide quality analysis. Use when the user runs /entropy-audit."
- **[`/hygiene`](skills/hygiene/SKILL.md)** — Declare and drift-validate a repo's steady-state hygiene posture (tests, security scans, code quality, governance, …) and aggregate coverage across the fleet. Use to check a repo's hygiene.yaml against reality, onboard a repo, or answer "is X covered in repo Z?" / "which repos lack X?".
- **[`/open-source`](skills/open-source/SKILL.md)** — Open-source a project — audit, fix, document, publish, and release.
- **[`/oracle-first`](skills/oracle-first/SKILL.md)** — Verification-economics method for AI-assisted work. Use when porting or migrating legacy code, replicating an existing system's behaviour ("match the old app exactly"), doing visual/physics/feel parity work (especially spatial/geometry), authoring the correctness spec for new code (property tests, invariants, TLA+), designing acceptance criteria for a target, planning verification for a codebase analysis, or when repeated tweak-and-check against human judgment isn't converging.
- **[`/progress-report`](skills/progress-report/SKILL.md)** — Generate and publish a weekly progress report from git activity across all repos.
- **[`/prose-audit`](skills/prose-audit/SKILL.md)** — "Audit a repo's agent-facing prose (AGENTS.md, CLAUDE.md, skills, cursor rules, architecture and spec docs), convert every mechanically enforceable rule into code, types, lints or tests, delete prose that restates code, then prove with a blinded ablation eval which remaining text earns its context window. Use when the user runs /prose-audit, asks whether instructions or skills are pulling their weight, wants to shrink AGENTS.md/CLAUDE.md, or asks to replace docs with enforcement. Modes: full (default), inventory, enforce, ablate."
- **[`/push`](skills/push/SKILL.md)** — Push current work through a PR-based CI workflow. Creates branch and PR if needed.
- **[`/quality-lens`](skills/quality-lens/SKILL.md)** — Examine one repository through one engineering-quality lens (steady-state resource use, write path and disk I/O, state machines and reconcilers, …), measure the shipped product on that dimension, and turn what it finds into bullseye targets guarded by a ratchet. Use for /quality-lens, for "is this product as good as it can be on <dimension>", for performance, memory, disk or architecture improvement passes, and when Press Gang dispatches a lens pass. Not for bug hunts, security review, build speed (build-perf-audit) or structural entropy (entropy-audit).
- **[`/release`](skills/release/SKILL.md)** — Publish a release — version, release notes, CI, Homebrew tap, tag, and GitHub release.
- **[`/remind`](skills/remind/SKILL.md)** — >
- **[`/republish-skills`](skills/republish-skills/SKILL.md)** — Sync ~/.claude/skills/ to the marcelocantos/skills GitHub repo.
- **[`/stability`](skills/stability/SKILL.md)** — >
- **[`/vera`](skills/vera/SKILL.md)** — Semantic code search, regex pattern search, and symbol lookup across a local repository. Returns ranked markdown codeblocks with file path, line range, content, and optional symbol info. Use `vera search` for conceptual/behavioral queries (how a feature works, where logic lives, exploring unfamiliar code). Use `vera grep` for exact strings, regex patterns, imports, and TODOs. Use `vera references` to trace callers/callees. Use rg only for bulk find-and-replace or files outside the index.
- **[`/waw`](skills/waw/SKILL.md)** — "Where Are We? - Context restoration after being AFK. Default is a quick recap; `/waw all` runs the full deep briefing."

## License

Apache-2.0
