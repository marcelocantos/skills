#!/usr/bin/env python3
"""The record is one sent fact per recipient. These tests plant the misses."""

from __future__ import annotations

import base64
import importlib.util
import json
import os
import signal
import stat
import subprocess
import tempfile
import textwrap
import time
import unittest
from email import message_from_bytes
from pathlib import Path

HERE = Path(__file__).resolve().parent


def load_notify():
    spec = importlib.util.spec_from_file_location("release_notify", HERE / "notify.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


notify = load_notify()


def write(path: Path, text: str, mode: int = 0o600) -> None:
    path.write_text(text, encoding="utf-8")
    path.chmod(mode)


class NotifyTest(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.subs = self.root / "subscribers"
        self.state = self.root / "state"
        self.state.mkdir()
        self.spy = self.root / "spy"
        self.send_cmd = self.root / "send.py"
        write(
            self.send_cmd,
            textwrap.dedent(
                """\
                #!/usr/bin/env python3
                import os, sys, time
                body = sys.stdin.read()
                to = os.environ["NOTIFY_TO"]
                spy = os.environ["SPY"]
                with open(spy, "a", encoding="utf-8") as handle:
                    handle.write(to + "\\n")
                    handle.write(body)
                    handle.write("\\n---END---\\n")
                n = open(spy, encoding="utf-8").read().count("---END---")
                sys.stderr.write("rejected " + to + "\\n")
                fail_n = os.environ.get("FAIL_N", "")
                if fail_n and n == int(fail_n):
                    sys.exit(1)
                if os.environ.get("SEND_EXIT", "0") != "0":
                    sys.exit(int(os.environ["SEND_EXIT"]))
                if os.environ.get("SLEEP_N") and n == int(os.environ["SLEEP_N"]):
                    time.sleep(float(os.environ.get("SLEEP_SECS", "30")))
                """
            ),
            mode=0o700,
        )
        self.gws = self.root / "gws.py"
        write(
            self.gws,
            textwrap.dedent(
                """\
                #!/usr/bin/env python3
                import json, os, sys
                log = os.environ.get("FAKE_GWS_LOG", "")
                if log:
                    with open(log, "a", encoding="utf-8") as handle:
                        handle.write(json.dumps(sys.argv[1:]) + "\\n")
                if sys.argv[1:3] == ["auth", "status"]:
                    print("{}")
                    sys.exit(0)
                sys.exit(int(os.environ.get("FAKE_GWS_EXIT", "0")))
                """
            ),
            mode=0o700,
        )
        self.last_err = ""

    def base(self, *extra: str) -> list[str]:
        return [
            "--tool",
            "vellum",
            "--version",
            "v0.53.0",
            "--notes",
            "Ships the file watch fix.",
            "--release-url",
            "https://github.com/marcelocantos/vellum/releases/tag/v0.53.0",
            "--upgrade",
            "brew upgrade marcelocantos/tap/vellum",
            "--subscribers",
            str(self.subs),
            "--state-dir",
            str(self.state),
            "--claude-bin",
            str(self.root / "no-such-claude"),
            "--repo-check",
            "off",
            *extra,
        ]

    def run_notify(self, argv: list[str], env: dict[str, str] | None = None) -> tuple[int, str]:
        saved = os.environ.copy()
        for key in ("SPY", "SEND_EXIT", "FAIL_N", "SLEEP_N", "SLEEP_SECS", "FAKE_GWS_LOG", "FAKE_GWS_EXIT"):
            os.environ.pop(key, None)
        if env:
            os.environ.update(env)
        try:
            from io import StringIO
            from contextlib import redirect_stderr, redirect_stdout

            out = StringIO()
            err = StringIO()
            with redirect_stdout(out), redirect_stderr(err):
                code = notify.main(argv)
            self.last_err = err.getvalue()
            return code, out.getvalue()
        finally:
            os.environ.clear()
            os.environ.update(saved)

    def stored_text(self) -> str:
        chunks = []
        for path in self.state.rglob("*"):
            if path.is_file():
                chunks.append(path.read_text(encoding="utf-8", errors="replace"))
        return "\n".join(chunks)

    def assert_no_addresses(self, text: str, addresses: list[str]) -> None:
        for address in addresses:
            self.assertNotIn(address, text)
            self.assertNotIn(address, self.last_err)
            self.assertNotIn(address, self.stored_text())

    def test_body_has_no_address_argument(self) -> None:
        body = notify.message_body("notes", "https://example.test/v", "brew upgrade x", "vellum")
        self.assertNotIn("@", body)
        self.assertIn("notes", body)
        self.assertIn(notify.unsubscribe_text("vellum"), body)
        self.assertNotIn("ask Marcelo", body)
        self.assertEqual(notify.subject_for("vellum", "0.53.0"), "vellum v0.53.0 released")

    def test_upgrade_command_is_not_executed(self) -> None:
        marker = self.root / "should-not-exist"
        write(self.subs, "a@example.com\n")
        code, out = self.run_notify(self.base("--dry-run", "--upgrade", f"brew upgrade x; touch {marker}"))
        self.assertEqual(code, 0, out)
        self.assertIn(f"touch {marker}", out)
        self.assertFalse(marker.exists())
        self.assertFalse((self.state / "vellum").exists())

    def test_optout_is_per_tool_and_refuses_the_send(self) -> None:
        write(self.subs, "a@example.com\nb@example.com\n")
        write(self.root / "optout", "A@Example.com vellum  # asked\nb@example.com cv\n")
        code, out = self.run_notify(self.base("--dry-run"))
        self.assertIn("would-send: 1", out)
        self.assertIn("lines: 2", out)
        self.assertIn("opted-out-lines: 1", out)
        self.assert_no_addresses(out, ["a@example.com", "b@example.com"])
        spy = self.root / "spy"
        code, out = self.run_notify(
            self.base("--sender", "command", "--send-cmd", str(self.send_cmd)), {"SPY": str(spy)}
        )
        sent = spy.read_text(encoding="utf-8")
        self.assertIn("b@example.com", sent)
        self.assertNotIn("a@example.com", sent)

    def test_wildcard_optout_and_add_command(self) -> None:
        write(self.subs, "a@example.com\n")
        code, out = self.run_notify(["--add-optout", "a@example.com", "*", "--subscribers", str(self.subs)])
        self.assertIn("outcome: opted-out", out)
        code, out = self.run_notify(self.base("--dry-run"))
        self.assertIn("would-send: 0", out)
        self.assertIn("reason: every subscriber has opted out", out)

    def test_dry_run_is_address_free_and_writes_nothing(self) -> None:
        write(self.subs, "a@example.com\nb@example.com tools=vellum\nc@example.com tools=cv\nnot-an-email\n", mode=0o644)
        before = stat.S_IMODE(self.subs.stat().st_mode)
        code, out = self.run_notify(self.base("--dry-run"))
        self.assertEqual(code, 0, out)
        self.assertIn("outcome: dry-run", out)
        self.assertIn("would-send: 2", out)
        self.assertIn("lines: 1,2", out)
        self.assertIn("filtered-lines: 3", out)
        self.assertIn("malformed-lines: 4", out)
        self.assertNotIn("to:", out)
        self.assert_no_addresses(out, ["a@example.com", "b@example.com", "c@example.com"])
        self.assertEqual(stat.S_IMODE(self.subs.stat().st_mode), before)
        self.assertIn("looser than 600", self.last_err)
        self.assertFalse(any(self.state.rglob("*")))

    def test_stray_word_is_malformed_not_a_tool_filter(self) -> None:
        write(self.subs, "a@example.com vellum\n")
        code, out = self.run_notify(self.base("--dry-run"))
        self.assertEqual(code, 0, out)
        self.assertIn("would-send: 0", out)
        self.assertIn("malformed-lines: 1", out)
        self.assertRegex(out, r"(?m)^lines:$")

    def test_markdown_notes_become_plain_text(self) -> None:
        write(self.subs, "a@example.com\n")
        notes = "## Changed\n\n- Alpha item\n- Beta **item**\n\n## Fixed\n\n1. First\n"
        code, out = self.run_notify(self.base("--sender", "none", "--notes", notes))
        self.assertEqual(code, 0, out)
        self.assertIn("CHANGED", out)
        self.assertIn("FIXED", out)
        self.assertIn("  Alpha item", out)
        self.assertIn("  Beta item", out)
        self.assertIn("  1. First", out)
        self.assertNotIn("##", out)
        self.assertNotIn("**", out)
        for line in out.splitlines():
            self.assertFalse(line.startswith("- "))
        body = out.split(notify.BODY_BEGIN, 1)[1].split(notify.BODY_END, 1)[0]
        self.assertNotIn("Overseer", body)
        self.assertIn(notify.HANDOVER_INSTRUCTION, out)

    def test_subscriber_address_in_notes_is_not_printed(self) -> None:
        write(self.subs, "a@example.com\n")
        code, out = self.run_notify(self.base("--sender", "none", "--notes", "Ping a@example.com please."))
        self.assertEqual(code, 0, out)
        self.assertIn("outcome: refused", out)
        self.assertIn("subscriber address", out)
        self.assert_no_addresses(out, ["a@example.com"])
        self.assertFalse((self.state / "vellum" / "0.53.0" / "handoff").exists())

    def test_public_address_in_notes_may_pass(self) -> None:
        write(self.subs, "a@example.com\n")
        code, out = self.run_notify(self.base("--sender", "none", "--notes", "See stranger@example.com."))
        self.assertEqual(code, 0, out)
        self.assertIn("outcome: block", out)
        self.assertIn("stranger@example.com", out)
        self.assert_no_addresses(out, ["a@example.com"])

    def test_second_handoff_does_not_print_another_block(self) -> None:
        write(self.subs, "a@example.com\nb@example.com\n")
        code, first = self.run_notify(self.base("--sender", "none"))
        self.assertIn("outcome: block", first)
        self.assertEqual(first.count(notify.HANDOVER_BEGIN), 1)
        code, second = self.run_notify(self.base("--sender", "none"))
        self.assertEqual(code, 0, second)
        self.assertIn("outcome: handoff-waiting", second)
        self.assertIn("handoff-time:", second)
        self.assertIn("pending: 2", second)
        self.assertNotIn(notify.HANDOVER_BEGIN, second)
        self.assert_no_addresses(second, ["a@example.com", "b@example.com"])

    def test_signed_in_sender_does_not_start_while_handoff_is_outstanding(self) -> None:
        write(self.subs, "a@example.com\n")
        self.run_notify(self.base("--sender", "none"))
        code, out = self.run_notify(
            self.base("--sender", "command", "--send-cmd", str(self.send_cmd)),
            {"SPY": str(self.spy)},
        )
        self.assertEqual(code, 0, out)
        self.assertIn("handoff-waiting", out)
        self.assertFalse(self.spy.exists())
        self.assert_no_addresses(out, ["a@example.com"])

    def test_pending_and_mark_sent_use_line_numbers_only(self) -> None:
        write(self.subs, "# comment\n\na@example.com\nb@example.com tools=cv\nnot-an-email\n")
        code, pending = self.run_notify(self.base("--pending"))
        self.assertEqual(code, 0, pending)
        self.assertEqual(pending, "3\n")
        self.assert_no_addresses(pending, ["a@example.com", "b@example.com"])
        code, refused = self.run_notify(self.base("--mark-sent"))
        self.assertIn("outcome: refused", refused)
        code, bad = self.run_notify(self.base("--mark-sent", "--lines", "4,5"))
        self.assertIn("filtered out", bad)
        self.assertIn("malformed", bad)
        self.assertFalse((self.state / "vellum" / "0.53.0" / "facts").exists())
        code, marked = self.run_notify(self.base("--mark-sent", "--lines", "3"))
        self.assertIn("outcome: marked", marked)
        self.assertIn("lines: 3", marked)
        code, again = self.run_notify(self.base("--pending"))
        self.assertEqual(again, "")
        self.assert_no_addresses(marked, ["a@example.com", "b@example.com"])

    def test_list_change_between_handoff_and_marking(self) -> None:
        write(self.subs, "a@example.com\nb@example.com\n")
        self.run_notify(self.base("--sender", "none"))
        write(self.subs, "b@example.com\nc@example.com\n")
        code, waiting = self.run_notify(self.base("--sender", "none"))
        self.assertIn("handoff-waiting", waiting)
        self.assertNotIn(notify.HANDOVER_BEGIN, waiting)
        code, pending = self.run_notify(self.base("--pending"))
        self.assertEqual(pending, "1\n2\n")
        code, refused = self.run_notify(self.base("--mark-sent", "--lines", "3"))
        self.assertIn("outcome: refused", refused)
        code, marked = self.run_notify(self.base("--mark-sent", "--lines", "1"))
        self.assertIn("outcome: marked", marked)
        code, left = self.run_notify(self.base("--pending"))
        self.assertEqual(left, "2\n")

    def test_empty_and_all_malformed_record_nothing(self) -> None:
        write(self.subs, "# nobody\n\n")
        code, out = self.run_notify(self.base("--sender", "none"))
        self.assertIn("outcome: nobody", out)
        self.assertIn("no valid subscribers", out)
        self.assertFalse((self.state / "vellum").exists())
        write(self.subs, "not-an-email\nalso bad\n")
        code, bad = self.run_notify(self.base("--sender", "none"))
        self.assertIn("outcome: nobody", bad)
        self.assertIn("malformed", bad)
        self.assertIn("malformed-lines: 1,2", bad)
        self.assertFalse((self.state / "vellum").exists())
        code, marked = self.run_notify(self.base("--mark-sent", "--lines", "1"))
        self.assertIn("outcome: refused", marked)
        self.assertFalse((self.state / "vellum").exists())

    def each_sender(self):
        for sender in (["--sender", "none"], ["--sender", "command", "--send-cmd", str(self.send_cmd)]):
            yield self.run_notify(self.base(*sender), {"SPY": str(self.spy)})

    def test_nobody_is_a_visible_failure(self) -> None:
        cases = (
            (None, ""),
            ("", ""),
            ("# nobody\n", ""),
            ("not-an-email\n", ""),
            ("a@example.com\n", "a@example.com vellum\n"),
        )
        for listing, optout in cases:
            if listing is None:
                self.assertFalse(self.subs.exists())
            else:
                write(self.subs, listing)
            write(self.root / "optout", optout)
            for code, out in self.each_sender():
                self.assertEqual(code, notify.EXIT_NOBODY, out)
                self.assertTrue(out.startswith("outcome: nobody\n"), out)
                self.assertIn("alert: NOTICE NOT SENT", out)
                self.assert_no_addresses(out, ["a@example.com"])
        self.assertFalse(self.spy.exists())

    def test_tools_filter_is_intended(self) -> None:
        cases = (
            ("a@example.com tools=cv\n", ""),
            ("a@example.com tools=cv\nb@example.com\n", "b@example.com vellum\n"),
        )
        for listing, optout in cases:
            write(self.subs, listing)
            write(self.root / "optout", optout)
            for code, out in self.each_sender():
                self.assertEqual(code, 0, out)
                self.assertTrue(out.startswith("outcome: filtered (intended)\n"), out)
                self.assertNotIn("NOTICE NOT SENT", out)
                self.assert_no_addresses(out, ["a@example.com", "b@example.com"])
        self.assertFalse(self.spy.exists())

    def test_reaching_someone_exits_zero(self) -> None:
        write(self.subs, "a@example.com\n")
        argv = self.base("--sender", "command", "--send-cmd", str(self.send_cmd))
        for expected in ("outcome: sent", "outcome: already-complete"):
            code, out = self.run_notify(argv, {"SPY": str(self.spy)})
            self.assertIn(expected, out)
            self.assertEqual(code, 0, out)
            self.assertNotIn("alert:", out)

    def test_skill_step_surfaces_nobody(self) -> None:
        """Run the shell block the release skill ships, against a temp list."""
        skill = (HERE / "SKILL.md").read_text(encoding="utf-8")
        step = skill.split("10b. **Notify subscribers.**", 1)[1]
        block = textwrap.dedent(step.split("```bash\n", 1)[1].split("```", 1)[0])
        script = "~/.claude/skills/release/notify.py \\\n"
        self.assertEqual(block.count(script), 1)
        write(self.root / "notes", "Ships the fix.\n")
        write(self.subs, "# nobody\n")
        redirected = (
            f'"{sys_executable()}" "{HERE / "notify.py"}" --subscribers "{self.subs}" '
            f'--state-dir "{self.state}" --repo-check off --sender none \\\n'
        )
        block = block.replace(script, redirected)
        for name, value in (
            ("<project>", "vellum"),
            ("<version>", "v0.53.0"),
            ("<notes-file>", str(self.root / "notes")),
            ("<release-url>", "https://github.com/marcelocantos/vellum/releases/tag/v0.53.0"),
            ("<upgrade-command>", "brew upgrade marcelocantos/tap/vellum"),
        ):
            block = block.replace(name, value)
        proc = subprocess.run(["bash", "-c", block], check=False, capture_output=True, text=True)
        self.assertIn("outcome: nobody", proc.stdout)
        self.assertIn("alert: NOTICE NOT SENT", proc.stdout)
        self.assertIn(f"notify exit: {notify.EXIT_NOBODY}", proc.stdout)

    def test_failed_send_stays_pending_and_retry_sends_only_that_one(self) -> None:
        write(self.subs, "a@example.com\nb@example.com\n")
        env = {"SPY": str(self.spy), "FAIL_N": "2"}
        code, out = self.run_notify(self.base("--sender", "command", "--send-cmd", str(self.send_cmd)), env)
        self.assertEqual(code, 0, out)
        self.assertIn("outcome: partly-sent", out)
        self.assertIn("failed: 1", out)
        self.assertIn("failed-lines: 2", out)
        self.assertIn("reason: sender exited 1", out)
        self.assert_no_addresses(out, ["a@example.com", "b@example.com"])
        self.assertEqual(self.spy.read_text(encoding="utf-8").count("---END---"), 2)
        code, again = self.run_notify(
            self.base("--sender", "command", "--send-cmd", str(self.send_cmd)),
            {"SPY": str(self.spy)},
        )
        self.assertIn("outcome: sent", again)
        text = self.spy.read_text(encoding="utf-8")
        self.assertEqual(text.count("---END---"), 3)
        self.assertEqual(text.count("a@example.com"), 1)
        self.assertEqual(text.count("b@example.com"), 2)

    def test_total_failure_does_not_block_a_retry(self) -> None:
        write(self.subs, "a@example.com\n")
        code, out = self.run_notify(
            self.base("--sender", "command", "--send-cmd", str(self.send_cmd)),
            {"SPY": str(self.spy), "SEND_EXIT": "1"},
        )
        self.assertIn("outcome: partly-sent", out)
        self.assertNotIn("already-complete", out)
        self.assert_no_addresses(out, ["a@example.com"])
        code, again = self.run_notify(
            self.base("--sender", "command", "--send-cmd", str(self.send_cmd)),
            {"SPY": str(self.spy)},
        )
        self.assertIn("outcome: sent", again)
        self.assertEqual(self.spy.read_text(encoding="utf-8").count("---END---"), 2)

    def test_empty_directory_and_in_progress_report_are_not_already_sent(self) -> None:
        leaf = self.state / "vellum" / "0.53.0"
        leaf.mkdir(parents=True)
        write(self.subs, "a@example.com\n")
        code, out = self.run_notify(self.base("--sender", "none"))
        self.assertIn("outcome: block", out)
        self.assertNotIn("already-complete", out)
        # A leftover in-progress report that names an address is not replayed.
        handoff = leaf / "handoff"
        handoff.unlink()
        (leaf / "facts").mkdir(exist_ok=True)
        for fact in (leaf / "facts").iterdir():
            fact.unlink()
        (leaf / "report").write_text("status: in progress\nnotified: a@example.com\n", encoding="utf-8")
        code, again = self.run_notify(self.base("--sender", "none"))
        self.assertIn("outcome: block", again)
        self.assertNotIn("a@example.com", again)
        self.assertNotIn("a@example.com", self.last_err)
        self.assertNotIn("a@example.com", self.stored_text())
        self.assertFalse((leaf / "report").exists())
        self.assertIn("removed-address-records: 1", self.last_err)

    def test_old_success_report_migrates_without_replaying_the_address(self) -> None:
        leaf = self.state / "vellum" / "0.53.0"
        leaf.mkdir(parents=True)
        (leaf / "report").write_text("notified: a@example.com\n", encoding="utf-8")
        write(self.subs, "a@example.com\n")
        code, out = self.run_notify(self.base("--sender", "none"))
        self.assertIn("outcome: already-complete", out)
        self.assertNotIn("a@example.com", out)
        self.assertNotIn("a@example.com", self.stored_text())
        self.assertFalse((leaf / "report").exists())
        self.assertIn("migrated-sent: 1", self.last_err)

    def test_run_that_dies_leaves_the_second_recipient_uncertain(self) -> None:
        write(self.subs, "a@example.com\nb@example.com\n")
        env = os.environ.copy()
        env.update({"SPY": str(self.spy), "SLEEP_N": "2", "SLEEP_SECS": "30"})
        proc = subprocess.Popen(
            [sys_executable(), str(HERE / "notify.py"), *self.base("--sender", "command", "--send-cmd", str(self.send_cmd))],
            env=env,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            start_new_session=True,
        )
        deadline = time.time() + 5
        while time.time() < deadline:
            if self.spy.exists() and self.spy.read_text(encoding="utf-8").count("---END---") >= 2:
                break
            time.sleep(0.05)
        os.killpg(proc.pid, signal.SIGKILL)
        proc.wait(timeout=5)
        facts = list((self.state / "vellum" / "0.53.0" / "facts").iterdir())
        states = sorted(path.read_text(encoding="utf-8").splitlines()[0] for path in facts)
        self.assertEqual(states, ["sending", "sent"])
        for path in facts:
            self.assertNotIn("@", path.read_text(encoding="utf-8"))
        code, out = self.run_notify(
            self.base("--sender", "command", "--send-cmd", str(self.send_cmd)),
            {"SPY": str(self.spy)},
        )
        self.assertIn("outcome: uncertain", out)
        self.assertIn("--settle delivered", out)
        self.assertIn("--settle again", out)
        self.assertEqual(self.spy.read_text(encoding="utf-8").count("---END---"), 2)
        code, settled = self.run_notify(self.base("--settle", "again"))
        self.assertIn("outcome: settled", settled)
        self.assertIn("pending: 1", settled)
        code, retry = self.run_notify(
            self.base("--sender", "command", "--send-cmd", str(self.send_cmd)),
            {"SPY": str(self.spy)},
        )
        self.assertIn("outcome: sent", retry)
        text = self.spy.read_text(encoding="utf-8")
        self.assertEqual(text.count("---END---"), 3)
        self.assertEqual(text.count("a@example.com"), 1)
        self.assertEqual(text.count("b@example.com"), 2)

    def test_a_second_run_while_one_holds_the_lock_does_nothing(self) -> None:
        write(self.subs, "a@example.com\n")
        env = os.environ.copy()
        env.update({"SPY": str(self.spy), "SLEEP_N": "1", "SLEEP_SECS": "2"})
        proc = subprocess.Popen(
            [sys_executable(), str(HERE / "notify.py"), *self.base("--sender", "command", "--send-cmd", str(self.send_cmd))],
            env=env,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            start_new_session=True,
        )
        deadline = time.time() + 5
        while time.time() < deadline:
            if self.spy.exists() and "---END---" in self.spy.read_text(encoding="utf-8"):
                break
            time.sleep(0.05)
        code, out = self.run_notify(self.base("--sender", "none"))
        self.assertEqual(code, 0, out)
        self.assertEqual(out.strip(), "outcome: in-progress")
        self.assertNotIn(notify.HANDOVER_BEGIN, out)
        self.assertEqual(self.spy.read_text(encoding="utf-8").count("---END---"), 1)
        proc.wait(timeout=5)

    def test_gws_failure_leaves_the_recipient_pending(self) -> None:
        write(self.subs, "a@example.com\nb@example.com\n")
        log = self.root / "gws.log"
        code, out = self.run_notify(
            self.base("--sender", "gws", "--gws-bin", str(self.gws)),
            {"FAKE_GWS_LOG": str(log), "FAKE_GWS_EXIT": "1"},
        )
        self.assertIn("outcome: partly-sent", out)
        self.assertIn("pending: 2", out)
        self.assert_no_addresses(out, ["a@example.com", "b@example.com"])
        self.assertNotIn("auth", log.read_text(encoding="utf-8"))
        facts = self.state / "vellum" / "0.53.0" / "facts"
        self.assertEqual(list(facts.iterdir()) if facts.exists() else [], [])
        before = log.read_text(encoding="utf-8").count('"send"')
        code, sent = self.run_notify(
            self.base("--sender", "gws", "--gws-bin", str(self.gws)),
            {"FAKE_GWS_LOG": str(log), "FAKE_GWS_EXIT": "0"},
        )
        self.assertIn("outcome: sent", sent)
        after = log.read_text(encoding="utf-8").count('"send"')
        self.assertEqual(after - before, 2)

    def test_gws_envelope_has_one_to(self) -> None:
        write(self.subs, "a@example.com\nb@example.com\n")
        log = self.root / "gws.log"
        code, out = self.run_notify(
            self.base("--sender", "gws", "--gws-bin", str(self.gws)),
            {"FAKE_GWS_LOG": str(log), "FAKE_GWS_EXIT": "0"},
        )
        self.assertEqual(code, 0, out)
        self.assert_no_addresses(out, ["a@example.com", "b@example.com"])
        calls = [json.loads(line) for line in log.read_text(encoding="utf-8").splitlines()]
        sends = [argv for argv in calls if "send" in argv]
        self.assertEqual(len(sends), 2)
        seen = []
        for argv in sends:
            raw = json.loads(argv[argv.index("--json") + 1])["raw"]
            pad = "=" * ((4 - len(raw) % 4) % 4)
            msg = message_from_bytes(base64.urlsafe_b64decode(raw + pad))
            self.assertIsNone(msg["Cc"])
            self.assertIsNone(msg["Bcc"])
            seen.append(msg["To"])
            other = "b@example.com" if msg["To"] == "a@example.com" else "a@example.com"
            self.assertNotIn(other, msg.as_string())
        self.assertEqual(sorted(seen), ["a@example.com", "b@example.com"])

    def test_auto_does_not_probe_gws(self) -> None:
        write(self.subs, "a@example.com\n")
        log = self.root / "gws.log"
        code, out = self.run_notify(self.base("--sender", "auto", "--gws-bin", str(self.gws)), {"FAKE_GWS_LOG": str(log)})
        self.assertIn("outcome: block", out)
        self.assertIn("reason: no sender can start", out)
        self.assertFalse(log.exists())
        self.assert_no_addresses(out, ["a@example.com"])

    def fake_claude(self, mode: str) -> Path:
        path = self.root / f"claude-{mode}.py"
        write(
            path,
            textwrap.dedent(
                """\
                #!/usr/bin/env python3
                import json, os, sys
                mode = %r
                prompt = sys.argv[-1]
                args = json.loads(prompt[prompt.index("{"):])
                if mode == "altered":
                    args["body"] += "extra"
                if mode != "nocall":
                    call = {"type": "assistant", "message": {"content": [
                        {"type": "tool_use", "id": "t1", "name": "mcp__claude_ai_Gmail__send_message", "input": args}]}}
                    print(json.dumps(call))
                    if mode == "refused":
                        res = {"tool_use_id": "t1", "is_error": True, "content": "denied"}
                    else:
                        res = {"tool_use_id": "t1", "content": [{"type": "text", "text": '{"id":"m1","threadId":"m1"}'}]}
                    print(json.dumps({"type": "user", "message": {"content": [dict(res, type="tool_result")]}}))
                with open(os.environ["SPY"], "a") as h:
                    h.write(args["to"][0] + "\\n" + args["subject"] + "\\n")
                """
            ) % mode,
            mode=0o700,
        )
        return path

    def test_auto_sends_through_the_connector_and_records_it(self) -> None:
        write(self.subs, "a@example.com\n")
        spy = self.root / "spy.log"
        claude = self.fake_claude("ok")
        code, out = self.run_notify(self.base("--claude-bin", str(claude)), {"SPY": str(spy)})
        self.assertIn("outcome: sent", out)
        self.assertEqual(spy.read_text().splitlines()[0], "a@example.com")
        self.assert_no_addresses(out, ["a@example.com"])
        code, again = self.run_notify(self.base("--claude-bin", str(claude)), {"SPY": str(spy)})
        self.assertIn("outcome: already-complete", again)
        self.assertEqual(len(spy.read_text().splitlines()), 2)

    def test_connector_refusal_records_nothing(self) -> None:
        write(self.subs, "a@example.com\n")
        claude = self.fake_claude("refused")
        code, out = self.run_notify(self.base("--claude-bin", str(claude)), {"SPY": str(self.root / "s")})
        self.assertIn("outcome: partly-sent", out)
        self.assertIn("reason: the connector refused the message", out)
        code, pending = self.run_notify(self.base("--pending"))
        self.assertEqual(pending.strip(), "1")

    def test_connector_not_called_records_nothing(self) -> None:
        write(self.subs, "a@example.com\n")
        claude = self.fake_claude("nocall")
        code, out = self.run_notify(self.base("--claude-bin", str(claude)), {"SPY": str(self.root / "s")})
        self.assertIn("the connector was not called", out)
        code, pending = self.run_notify(self.base("--pending"))
        self.assertEqual(pending.strip(), "1")

    def test_altered_message_is_uncertain_and_never_resent(self) -> None:
        write(self.subs, "a@example.com\n")
        claude = self.fake_claude("altered")
        spy = self.root / "s"
        code, out = self.run_notify(self.base("--claude-bin", str(claude)), {"SPY": str(spy)})
        self.assertIn("unverified-lines: 1", out)
        self.assertIn("the message differs", out)
        self.assertIn("uncertain: 1", out)
        code, again = self.run_notify(self.base("--claude-bin", str(self.fake_claude("ok"))), {"SPY": str(spy)})
        self.assertIn("outcome: uncertain", again)
        self.assertEqual(len(spy.read_text().splitlines()), 2)

    def test_private_repository_link_is_refused_with_the_reason(self) -> None:
        write(self.subs, "a@example.com\n")
        original = notify.repo_is_public
        notify.repo_is_public = lambda owner, repo, timeout=15: repo != "vellum"
        try:
            code, out = self.run_notify(self.base("--repo-check", "web", "--claude-bin", str(self.fake_claude("ok"))), {"SPY": str(self.root / "s")})
        finally:
            notify.repo_is_public = original
        self.assertIn("outcome: refused", out)
        self.assertIn("reason: the notice links marcelocantos/vellum, which is not public", out)
        self.assertFalse((self.root / "s").exists())

    def test_unknown_visibility_is_refused_not_sent(self) -> None:
        write(self.subs, "a@example.com\n")
        original = notify.repo_is_public
        notify.repo_is_public = lambda owner, repo, timeout=15: None
        try:
            code, out = self.run_notify(self.base("--repo-check", "web", "--claude-bin", str(self.fake_claude("ok"))), {"SPY": str(self.root / "s")})
        finally:
            notify.repo_is_public = original
        self.assertIn("reason: could not confirm that marcelocantos/vellum is public", out)

    def test_invalid_encoding_is_one_line(self) -> None:
        self.subs.write_bytes(b"\xff\xfe")
        code, out = self.run_notify(self.base("--sender", "none"))
        self.assertEqual(code, notify.EXIT_NOBODY, out)
        self.assertIn("outcome: nobody", out)
        self.assertIn("not valid utf-8", out)
        self.assertNotIn("Traceback", out)
        self.assertNotIn("UnicodeDecodeError", out)

    def test_conflicting_options_are_refused(self) -> None:
        write(self.subs, "a@example.com\n")
        code, out = self.run_notify(self.base("--dry-run", "--mark-sent", "--lines", "1"))
        self.assertIn("outcome: refused", out)
        self.assertFalse((self.state / "vellum").exists())
        code, both = self.run_notify(self.base("--pending", "--mark-sent", "--lines", "1"))
        self.assertIn("outcome: refused", both)
        self.assertFalse((self.state / "vellum").exists())

    def test_version_spelling_shares_one_fact(self) -> None:
        write(self.subs, "a@example.com\n")
        self.run_notify(
            self.base("--sender", "command", "--send-cmd", str(self.send_cmd), "--version", "0.53.0"),
            {"SPY": str(self.spy)},
        )
        code, again = self.run_notify(
            self.base("--sender", "command", "--send-cmd", str(self.send_cmd), "--version", "v0.53.0"),
            {"SPY": str(self.spy)},
        )
        self.assertIn("outcome: already-complete", again)
        self.assertEqual(self.spy.read_text(encoding="utf-8").count("---END---"), 1)

    def test_fact_files_are_private_and_paths_cannot_escape(self) -> None:
        write(self.subs, "a@example.com\n")
        code, out = self.run_notify(self.base("--mark-sent", "--lines", "1"))
        self.assertIn("outcome: marked", out)
        fact = next((self.state / "vellum" / "0.53.0" / "facts").iterdir())
        self.assertEqual(stat.S_IMODE(fact.stat().st_mode) & 0o077, 0)
        self.assertNotIn("a@example.com", fact.read_text(encoding="utf-8"))
        outside = self.root / "outside"
        code, escaped = self.run_notify(self.base("--tool", "../outside", "--sender", "none"))
        self.assertIn("outcome: failed", escaped)
        self.assertFalse(outside.exists())

    def test_duplicate_address_is_one_send(self) -> None:
        write(self.subs, "A@example.com\na@example.com\n")
        code, out = self.run_notify(
            self.base("--sender", "command", "--send-cmd", str(self.send_cmd)),
            {"SPY": str(self.spy)},
        )
        self.assertIn("outcome: sent", out)
        self.assertEqual(self.spy.read_text(encoding="utf-8").count("---END---"), 1)
        code, pending = self.run_notify(self.base("--pending"))
        self.assertEqual(pending, "")

    def test_step_10b_shell_is_quoted_and_address_free(self) -> None:
        skill = (HERE / "SKILL.md").read_text(encoding="utf-8")
        self.assertIn('--tool "<project>"', skill)
        self.assertIn('--version "<version>"', skill)
        self.assertIn('--notes-file "<notes-file>"', skill)
        self.assertIn('--release-url "<release-url>"', skill)
        self.assertIn('--upgrade "<upgrade-command>"', skill)
        self.assertIn("----- BODY -----", skill)
        self.assertIn("----- END BODY -----", skill)
        self.assertIn("--pending", skill)
        self.assertIn("--mark-sent --lines", skill)
        write(self.subs, "a@example.com\n")
        notes = self.root / "notes.md"
        notes.write_text("## Changed\n\n- Alpha\n", encoding="utf-8")
        marker = self.root / "marker"
        script = f"""
set -u
project="vellum"
version="v9.9.0"
notes_file="{notes}"
release_url="https://example.test/v9"
upgrade="brew upgrade x; touch {marker}"
log=$(mktemp -t release-notify.XXXXXX)
"{HERE / "notify.py"}" \\
  --tool "$project" \\
  --version "$version" \\
  --notes-file "$notes_file" \\
  --release-url "$release_url" \\
  --upgrade "$upgrade" \\
  --subscribers "{self.subs}" \\
  --state-dir "{self.state}" \\
  --claude-bin "{self.root / 'no-such-claude'}" \\
  --repo-check off \\
  >"$log" 2>&1 || true
cat "$log"
rm -f "$log"
"""
        proc = subprocess.run(["bash", "-c", script], check=False, capture_output=True, text=True)
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertIn("outcome: block", proc.stdout)
        self.assertIn("CHANGED", proc.stdout)
        self.assertIn("  Alpha", proc.stdout)
        self.assertNotIn("a@example.com", proc.stdout)
        self.assertFalse(marker.exists())
        body = proc.stdout.split("----- BODY -----", 1)[1].split("----- END BODY -----", 1)[0]
        self.assertNotIn("Overseer", body)

    def test_rfc822_rejects_a_list(self) -> None:
        with self.assertRaises(notify.UsageError):
            notify.rfc822("a@example.com, b@example.com", "s", "body")


def sys_executable() -> str:
    return os.environ.get("NOTIFY_PYTHON", "") or __import__("sys").executable


if __name__ == "__main__":
    raise SystemExit(unittest.main(verbosity=1))
