"""End-to-end tests for prose_audit.py, run as a subprocess against throwaway git repos."""

import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

SCRIPT = Path(__file__).resolve().parent.parent / "prose_audit.py"


def run(*args: str, cwd: Path | None = None) -> str:
    return subprocess.run(
        [sys.executable, str(SCRIPT), *args], cwd=cwd, check=True, capture_output=True, text=True
    ).stdout


def git(repo: Path, *args: str) -> str:
    env = {**os.environ, "GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@example.com",
           "GIT_COMMITTER_NAME": "t", "GIT_COMMITTER_EMAIL": "t@example.com"}
    return subprocess.run(["git", "-C", str(repo), *args], check=True, capture_output=True, text=True, env=env).stdout


def make_repo(root: Path, files: dict[str, str]) -> Path:
    repo = root / "repo"
    repo.mkdir()
    git(repo, "init", "-q", "-b", "master")
    for rel, text in files.items():
        path = repo / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text)
    git(repo, "add", "-A")
    git(repo, "commit", "-q", "-m", "base")
    return repo


class InventoryTest(unittest.TestCase):
    def test_reach_classification(self):
        with tempfile.TemporaryDirectory() as tmp:
            outside = Path(tmp) / "global.md"
            outside.write_text("global rules\n")
            repo = make_repo(Path(tmp), {
                "CLAUDE.md": f"@AGENTS.md\n@{outside}\n",
                "AGENTS.md": "See [the spec](docs/spec.md).\n",
                "docs/spec.md": "spec\n",
                "docs/orphan.md": "nobody links here\n",
                ".claude/skills/x/SKILL.md": "skill\n",
                "main.go": "package main\n",
            })
            rows = {r["path"]: r for r in json.loads(run("inventory", str(repo), "--json"))}
            self.assertEqual(rows["CLAUDE.md"]["reach"], "always")
            self.assertEqual(rows["AGENTS.md"]["reach"], "always")
            self.assertEqual(rows[str(outside.resolve())]["reach"], "always")
            self.assertFalse(rows[str(outside.resolve())]["in_repo"])
            self.assertEqual(rows["docs/spec.md"]["reach"], "on-demand")
            self.assertEqual(rows["docs/spec.md"]["referenced_by"], ["AGENTS.md"])
            self.assertEqual(rows[".claude/skills/x/SKILL.md"]["reach"], "on-demand")
            self.assertEqual(rows["docs/orphan.md"]["reach"], "unreferenced")
            self.assertNotIn("main.go", rows)


class OpenedTest(unittest.TestCase):
    def write_inventory(self, tmp: Path) -> Path:
        inventory = tmp / "inventory.json"
        inventory.write_text(json.dumps([
            {"path": p, "reach": "on-demand"} for p in ("README.md", "docs/README.md", "AGENTS.md", "docs/spec.md")
        ]))
        return inventory

    def test_claude_transcript(self):
        with tempfile.TemporaryDirectory() as tmp:
            tmp = Path(tmp)
            events = [
                {"type": "system", "subtype": "init", "cwd": "/wt/rep1"},
                {"type": "assistant", "message": {"content": [
                    {"type": "tool_use", "name": "Read", "input": {"file_path": "/wt/rep1/docs/README.md"}}]},
                 "wire_tool_inputs": {"toolu_1": {"file_path": "/wt/rep1/docs/README.md"}}},
                # Tool results mention paths without the agent opening them.
                {"type": "user", "message": {"content": [
                    {"type": "tool_result", "content": "see AGENTS.md and docs/spec.md"}]},
                 "tool_use_result": {"path": "/wt/rep1/docs/spec.md"}},
                {"type": "assistant", "message": {"content": [
                    {"type": "tool_use", "name": "Write", "input": {"file_path": "/wt/rep1/out.txt", "content": "AGENTS.md"}}]}},
            ]
            transcript = tmp / "t.jsonl"
            transcript.write_text("\n".join(json.dumps(e) for e in events) + "\n")
            report = json.loads(run("opened", "--inventory", str(self.write_inventory(tmp)), str(transcript), "--json"))
            self.assertEqual(report[str(transcript)], {"docs/README.md": ["Read"]})

    def test_codex_transcript(self):
        with tempfile.TemporaryDirectory() as tmp:
            tmp = Path(tmp)
            events = [
                {"type": "item.completed", "item": {"type": "command_execution",
                                                    "command": "cat /wt/rep2/README.md",
                                                    "aggregated_output": "mentions docs/spec.md"}},
            ]
            transcript = tmp / "t.jsonl"
            transcript.write_text("\n".join(json.dumps(e) for e in events) + "\n")
            report = json.loads(run("opened", "--inventory", str(self.write_inventory(tmp)), "--root", "/wt/rep2",
                                    str(transcript), "--json"))
            self.assertEqual(report[str(transcript)], {"README.md": ["command_execution"]})


class BlindTest(unittest.TestCase):
    def test_blind_diffs(self):
        with tempfile.TemporaryDirectory() as tmp:
            tmp = Path(tmp)
            repo = make_repo(tmp, {"AGENTS.md": "rules\n", "app.txt": "v1\n"})
            base = git(repo, "rev-parse", "HEAD").strip()
            (repo / "app.txt").write_text("v2 by condition-alpha\n")
            (repo / "new.txt").write_text(f"new file mentioning {base}\n")  # untracked
            (repo / "AGENTS.md").write_text("changed rules\n")
            out, key = tmp / "blind", tmp / "key.json"
            run("blind", "--base", base, "--out", str(out), "--key", str(key),
                "--exclude", "AGENTS.md", "--scrub", "condition-alpha", str(repo))
            [diff_file] = list(out.glob("*.diff"))
            diff = diff_file.read_text()
            self.assertIn("+v2 by <redacted>", diff)
            self.assertIn("new.txt", diff)
            self.assertIn("<sha>", diff)
            self.assertNotIn(base[:7], diff)
            self.assertNotIn("AGENTS.md", diff)
            self.assertNotIn("index ", diff)
            self.assertEqual(json.loads(key.read_text()), {diff_file.stem: str(repo.resolve())})
            # The replicate's own index is untouched: new.txt is still untracked.
            self.assertIn("?? new.txt", git(repo, "status", "--porcelain"))


if __name__ == "__main__":
    unittest.main()
