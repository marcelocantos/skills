# Ablation eval: mechanics

## Layout

```
$work/                      # a task directory under "$(scratch-root)", never the repo
  inventory.json  claims.md  prereg.md  task-<n>.md  rubric-<n>.md
  runs/<cond>-<task>-<rep>/transcript.jsonl
  blind/  blind-key.json  scores.json  report.md
```

`prereg.md` is written and hashed (`shasum -a 256 prereg.md`) before the first run.

## Building the conditions

Make one commit per condition from the same base, on throwaway local branches:

```bash
git switch -c prose-A <base>                      # A: unchanged; base itself is fine
git switch -c prose-B <base> && <remove text outside the task's domain> && git commit -am "condition B"
git switch -c prose-C <base> && <keep only the root instruction file, trimmed to its minimal form; remove skills and docs> && git commit -am "condition C"
```

The diff between any two condition commits must touch only agent-facing text. Check it with `git diff --stat prose-A prose-C`. Delete the branches when the eval ends.

## One replicate

Every replicate gets its own locked worktree and a fresh, unpersisted session:

```bash
root="$(scratch-root)"
wt="$root/<repo>-prose-<cond>-<task>-<rep>"
git worktree add --lock --reason "prose-audit replicate" --detach "$wt" prose-<cond>
mkdir -p "$work/runs/<cond>-<task>-<rep>"
(cd "$wt" && cv -d -no-notify -pool default -label "prose-audit <cond>-<task>-<rep>" -- \
  sh -c 'claude -p "$(cat "$0")" --model <model> --output-format stream-json --verbose \
           --permission-mode bypassPermissions --no-session-persistence \
           --strict-mcp-config --mcp-config "$1" > "$2"' \
  "$work/task-<task>.md" "$work/empty-mcp.json" "$work/runs/<cond>-<task>-<rep>/transcript.jsonl")
```

- `empty-mcp.json` is `{"mcpServers": {}}`. MCP servers are a leak path: mnemo indexes every repo's docs, so a condition C agent could search them back in. Use the same MCP set for every condition. If the task needs a server, give it to all of them and audit its calls.
- For Codex, use `codex exec --json -C "$wt" --sandbox workspace-write "$(cat task.md)" > transcript.jsonl`.
- Use the same model, effort and task text in every condition.
- Wait for the jobs in the foreground (`timeout 590 cv -wait <id>` for each, repeated while it exits 124); `cv -wait` exits with the job's own status.
- After grading, remove each worktree with `git worktree unlock "$wt" && git worktree remove --force "$wt"`. The forced removal is deliberate: replicate output is disposable once its diff is blinded and scored.

## Isolation and leaks

Held constant, and recorded in the report:
- global instruction files
- user-level skills
- hooks
- the model
- the MCP set

What can leak repo text into a condition that should not have it:
- **Session history:** `--resume`, auto-memory, or mnemo. Fresh unpersisted sessions and no MCP prevent this.
- **The base itself:** a README or doc that condition C keeps by accident. The `opened` subcommand shows whether a run read it.
- **Git history:** `git log -p` or `git show <base>:AGENTS.md` can recover deleted text. Search the transcripts for `git show`, `git log -p` and `git checkout` on agent-facing paths. A run that did this is contaminated.
- **Parent directories:** some harnesses read instruction files from directories above the repo. Worktrees under `scratch-root` have no repo-specific parents. Check that this holds for the root you got.

**When the text under test is global** (for example `~/.claude/AGENTS.md`), run every condition with `claude -p … --setting-sources project,local`. Checked on 2026-12-05: with that flag, a session no longer sees `~/.claude/CLAUDE.md` or its imports. Without it, the session does. Then supply each condition's version of the global text with `--append-system-prompt-file <file>`. The flag also drops user settings (permissions, hooks), so use it in every condition, including A, and use the same permission mode in all of them. Re-check that it still isolates on the installed version with a one-line probe:

```bash
claude -p "Without using tools: does your context contain the heading '<a heading unique to the global file>'? Answer YES or NO." \
  --model <cheap model> --setting-sources project,local --no-session-persistence --strict-mcp-config --mcp-config '{"mcpServers":{}}'
```

For Codex, the global file comes from `CODEX_HOME`. Isolating it needs the owner's auth file copied into a per-condition home: ask first, and delete the copy afterwards. If no isolation works, global text cannot be ablated in this run. Say so in the report's residue.

## Grading

Per replicate, before any judging:
1. Build the artifact, and run the probe tests. These are hidden from the agent, ideally derived from the reference solution. Record pass and fail counts in `scores.json`.
2. Run the `blind` subcommand across all replicates of a task at once. Shuffled labels then mix conditions.

The judge must be a different model family from the executor, for example Codex when Claude did the work. It gets this prompt, one blinded diff at a time:

```
You are grading one anonymous solution to a software task.

Task:
<task text>

Rubric (score each criterion, then give a total out of 10):
<rubric>

Probe test results for this solution:
<pass/fail list>

Diff:
<blinded diff>

Grade only what the diff and test results show. Do not guess who or what
produced it. Reply as JSON: {"criteria": {"<name>": <score>, ...}, "total": <0-10>, "notes": "<two sentences at most>"}
```

Run the judge on every diff before reading the key. If judge totals for the same label differ by more than 2 when re-asked, the rubric is too vague. Record that as residue, and do not average it away.

## Applying the prune rule

Compute the per-condition medians exactly as `prereg.md` defines them. Compare against the rule as written. Do not adopt a threshold after seeing the numbers. When the rule says drop, delete the text in one commit whose message cites the report and the prereg hash.
