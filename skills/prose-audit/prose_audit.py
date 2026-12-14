#!/usr/bin/env -S uv run --script
# /// script
# requires-python = ">=3.11"
# dependencies = []
# ///
"""Mechanical helpers for the prose-audit skill.

Three subcommands, all read-only with respect to the audited repo:

  inventory  List every agent-facing text file in a repo with its size and how
             it reaches an agent (always loaded, on demand, or unreferenced).
  opened     Read agent transcripts (Claude stream-json or Codex --json) and
             report which inventory files the agent actually opened, as
             opposed to files that only sat in its system prompt.
  blind      Turn replicate worktrees into anonymised diffs for a judge, with
             the label-to-condition key written to a separate file.

Run `prose_audit.py <subcommand> --help` for options.
"""

import argparse
import fnmatch
import json
import os
import random
import re
import subprocess
import sys
import tempfile
from pathlib import Path

# Files an agent harness loads into context without being asked.
ROOT_INSTRUCTION_NAMES = {"AGENTS.md", "CLAUDE.md", "GEMINI.md", "AGENT.md"}

# Glob patterns (matched against repo-relative paths) for agent-facing text.
AGENT_TEXT_PATTERNS = [
    "AGENTS.md", "*/AGENTS.md", "CLAUDE.md", "*/CLAUDE.md", "GEMINI.md", "*/GEMINI.md",
    "AGENT.md", "*/AGENT.md", "CLAUDE.local.md",
    ".cursorrules", ".cursor/rules/*", ".windsurfrules", ".clinerules", ".clinerules/*",
    ".github/copilot-instructions.md", ".github/instructions/*",
    ".claude/skills/*", ".claude/agents/*", ".claude/commands/*",
    ".agents/*", ".codex/*", "skills/*/SKILL.md", "skills/*/references/*",
    "ARCHITECTURE.md", "*/ARCHITECTURE.md", "SPEC*.md", "DESIGN*.md",
    "CONTRIBUTING.md", "docs/*.md", "doc/*.md", "README.md", "*/README.md",
]

TEXT_SUFFIXES = {".md", ".mdc", ".txt", ".yaml", ".yml", ".json", ""}

# A bytes-per-token ratio for English prose and Markdown; good enough to rank.
BYTES_PER_TOKEN = 4

IMPORT_RE = re.compile(r"(?m)^\s*@(\S+)")
LINK_RE = re.compile(r"\]\(([^)#\s]+)")
CODE_SPAN_PATH_RE = re.compile(r"`([\w./~-]+\.(?:md|mdc|yaml|yml))`")


def git_files(repo: Path) -> list[str]:
    out = subprocess.run(
        ["git", "-C", str(repo), "ls-files", "--cached", "--others", "--exclude-standard"],
        check=True, capture_output=True, text=True,
    ).stdout
    return [line for line in out.splitlines() if line]


def is_agent_text(rel: str) -> bool:
    if Path(rel).suffix.lower() not in TEXT_SUFFIXES:
        return False
    for pattern in AGENT_TEXT_PATTERNS:
        # A trailing /* means "anything under this directory".
        if pattern.endswith("/*") and rel.startswith(pattern[:-1]):
            return True
        if fnmatch.fnmatch(rel, pattern):
            return True
    return False


def references_in(text: str) -> list[str]:
    refs = IMPORT_RE.findall(text) + LINK_RE.findall(text) + CODE_SPAN_PATH_RE.findall(text)
    return [r for r in refs if "://" not in r]


def resolve_ref(ref: str, source: Path, repo: Path) -> Path | None:
    path = Path(ref).expanduser()
    candidates = [path] if path.is_absolute() else [source.parent / path, repo / path]
    for candidate in candidates:
        try:
            resolved = candidate.resolve()
        except OSError:
            continue
        if resolved.is_file():
            return resolved
    return None


def cmd_inventory(args: argparse.Namespace) -> int:
    repo = Path(args.repo).resolve()
    rels = sorted(rel for rel in git_files(repo) if is_agent_text(rel))
    files = {(repo / rel).resolve(): rel for rel in rels if (repo / rel).is_file()}

    # Always-loaded set: root instruction files, then their @imports, transitively.
    # Imports may leave the repo (e.g. ~/.claude/AGENTS.md); those are reported too.
    always: dict[Path, str] = {}
    queue = [p for p, rel in files.items() if Path(rel).name in ROOT_INSTRUCTION_NAMES]
    while queue:
        path = queue.pop()
        if path in always:
            continue
        always[path] = files.get(path, str(path))
        text = path.read_text(errors="replace")
        for ref in IMPORT_RE.findall(text):
            target = resolve_ref(ref, path, repo)
            if target is not None:
                queue.append(target)

    # Referenced set: anything any agent-facing file links to or names.
    referenced: dict[Path, list[str]] = {}
    for path, rel in files.items():
        for ref in references_in(path.read_text(errors="replace")):
            target = resolve_ref(ref, path, repo)
            if target is not None and target != path:
                referenced.setdefault(target, []).append(rel)

    rows = []
    for path in sorted(set(files) | set(always), key=lambda p: always.get(p, files.get(p, str(p)))):
        size = path.stat().st_size
        name = files.get(path, str(path))
        if path in always:
            reach = "always"
        elif path in referenced or "/skills/" in f"/{name}" or name.startswith(".cursor/rules/"):
            reach = "on-demand"
        else:
            reach = "unreferenced"
        rows.append({
            "path": name,
            "in_repo": path in files,
            "bytes": size,
            "approx_tokens": size // BYTES_PER_TOKEN,
            "lines": path.read_text(errors="replace").count("\n"),
            "reach": reach,
            "referenced_by": sorted(set(referenced.get(path, []))),
        })

    if args.json:
        json.dump(rows, sys.stdout, indent=2)
        print()
        return 0

    always_tokens = sum(r["approx_tokens"] for r in rows if r["reach"] == "always")
    print(f"{'reach':<13} {'bytes':>8} {'~tokens':>8}  path")
    for r in sorted(rows, key=lambda r: (r["reach"], -r["bytes"])):
        print(f"{r['reach']:<13} {r['bytes']:>8} {r['approx_tokens']:>8}  {r['path']}")
    print(f"\n{len(rows)} files; always-loaded ≈ {always_tokens} tokens per session")
    return 0


# Keys of a tool call that name what it touches. Contents (Write bodies,
# command output) are deliberately excluded: they mention paths without opening them.
CALL_TARGET_KEYS = ("file_path", "notebook_path", "path", "paths", "command", "cmd", "pattern", "glob")


def tool_calls(event: object):
    """Yield (tool name, target text) for every tool call in one transcript event.

    Claude stream-json puts calls at message.content[].{type: tool_use, input}.
    Codex --json emits items carrying a `command` or `path`. Anything else with
    those keys is treated as a call too, so an unknown format over-reports
    rather than going silent.
    """
    if isinstance(event, dict):
        if event.get("type") == "tool_result":
            return
        source = event["input"] if event.get("type") == "tool_use" and isinstance(event.get("input"), dict) else event
        targets = [json.dumps(source[k]) for k in CALL_TARGET_KEYS if k in source]
        if targets:
            yield event.get("name") or event.get("type", "?"), " ".join(targets)
        if source is event:
            for key, value in event.items():
                # wire_tool_inputs repeats the tool_use inputs of the same Claude message.
                if key not in CALL_TARGET_KEYS and key not in ("aggregated_output", "wire_tool_inputs"):
                    yield from tool_calls(value)
    elif isinstance(event, list):
        for value in event:
            yield from tool_calls(value)


def cmd_opened(args: argparse.Namespace) -> int:
    inventory = json.loads(Path(args.inventory).read_text())
    names = {row["path"]: row for row in inventory}
    # A name matches only as a whole repo-relative path, so README.md does not
    # match docs/README.md. Absolute paths are made relative by stripping the
    # session's cwd (Claude reports it in its init event) and any --root.
    patterns = {name: re.compile(r"(?<![\w./-])" + re.escape(name) + r"(?![\w-])") for name in names}
    report = {}
    for transcript in args.transcripts:
        lines = Path(transcript).read_text(errors="replace").splitlines()
        events = []
        for line in lines:
            try:
                events.append(json.loads(line))
            except json.JSONDecodeError:
                continue
        roots = set(args.root)
        roots |= {e["cwd"] for e in events if isinstance(e, dict) and isinstance(e.get("cwd"), str)}
        hits: dict[str, list[str]] = {}
        for event in events:
            # Claude tool results arrive as "user" events; only the call side counts.
            if isinstance(event, dict) and event.get("type") == "user":
                continue
            for tool, target in tool_calls(event):
                for root in sorted(roots, key=len, reverse=True):
                    target = target.replace(root.rstrip("/") + "/", "")
                for name, pattern in patterns.items():
                    if pattern.search(target):
                        hits.setdefault(name, []).append(tool)
        report[transcript] = {name: sorted(set(tools)) for name, tools in sorted(hits.items())}

    if args.json:
        json.dump(report, sys.stdout, indent=2)
        print()
        return 0

    for transcript, hits in report.items():
        print(f"== {transcript}")
        for name in sorted(names):
            mark = ",".join(hits[name]) if name in hits else "-"
            print(f"  {names[name]['reach']:<13} {mark:<24} {name}")
    never = [n for n in names if not any(n in h for h in report.values())]
    print(f"\nNever opened in any transcript ({len(never)}):")
    for name in never:
        print(f"  {names[name]['reach']:<13} {name}")
    return 0


SHA_RE = re.compile(r"\b[0-9a-f]{7,40}\b")


def cmd_blind(args: argparse.Namespace) -> int:
    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    worktrees = [Path(w).resolve() for w in args.worktrees]
    labels = [f"S{i + 1:02d}" for i in range(len(worktrees))]
    random.SystemRandom().shuffle(labels)
    scrub = [re.escape(s) for s in args.scrub]
    scrub_re = re.compile("|".join(scrub), re.IGNORECASE) if scrub else None

    key = {}
    for label, worktree in sorted(zip(labels, worktrees)):
        # Stage everything (new untracked files included) into a throwaway index,
        # so the diff covers what the agent left behind, committed or not,
        # without touching the replicate's own index.
        with tempfile.TemporaryDirectory() as tmp:
            env = {**os.environ, "GIT_INDEX_FILE": str(Path(tmp) / "index")}
            git = ["git", "-C", str(worktree)]
            subprocess.run([*git, "read-tree", args.base], check=True, env=env)
            subprocess.run([*git, "add", "--all", "."], check=True, env=env)
            diff = subprocess.run(
                [*git, "diff", "--cached", "--no-color", "--no-ext-diff", args.base, "--",
                 *[f":(exclude){p}" for p in args.exclude]],
                check=True, capture_output=True, text=True, env=env,
            ).stdout
        diff = "\n".join(line for line in diff.splitlines() if not line.startswith("index "))
        diff = SHA_RE.sub("<sha>", diff)
        if scrub_re:
            diff = scrub_re.sub("<redacted>", diff)
        (out / f"{label}.diff").write_text(diff + "\n")
        key[label] = str(worktree)

    Path(args.key).write_text(json.dumps(key, indent=2) + "\n")
    print(f"wrote {len(key)} blinded diffs to {out}; key in {args.key} (do not show the judge)")
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = parser.add_subparsers(dest="cmd", required=True)

    inv = sub.add_parser("inventory", help="list agent-facing text files")
    inv.add_argument("repo", nargs="?", default=".")
    inv.add_argument("--json", action="store_true")
    inv.set_defaults(func=cmd_inventory)

    opened = sub.add_parser("opened", help="which inventory files did agents open")
    opened.add_argument("--inventory", required=True, help="output of `inventory --json`")
    opened.add_argument("transcripts", nargs="+")
    opened.add_argument("--root", action="append", default=[], help="worktree path to strip from absolute paths")
    opened.add_argument("--json", action="store_true")
    opened.set_defaults(func=cmd_opened)

    blind = sub.add_parser("blind", help="anonymise replicate diffs for a judge")
    blind.add_argument("--base", required=True, help="commit every replicate started from")
    blind.add_argument("--out", required=True, help="directory for the blinded diffs")
    blind.add_argument("--key", required=True, help="file for the label-to-worktree key; keep it from the judge")
    blind.add_argument("--exclude", action="append", default=[], help="pathspec to leave out (the text under test, notes)")
    blind.add_argument("--scrub", action="append", default=[], help="string to redact (branch or condition names)")
    blind.add_argument("worktrees", nargs="+")
    blind.set_defaults(func=cmd_blind)

    args = parser.parse_args()
    return args.func(args)


if __name__ == "__main__":
    sys.exit(main())
