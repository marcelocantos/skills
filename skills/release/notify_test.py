#!/usr/bin/env python3
"""Faults this file plants: a second address in a message, a second send, a stranger."""

from __future__ import annotations

import base64
import importlib.util
import json
import os
import stat
import tempfile
import textwrap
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


def write(path: Path, text: str, mode: int = 0o700) -> None:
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
                import os, sys
                body = sys.stdin.read()
                with open(os.environ["SPY"], "a", encoding="utf-8") as handle:
                    handle.write(os.environ["NOTIFY_TO"] + "\\n")
                    handle.write(os.environ.get("NOTIFY_SUBJECT", "") + "\\n")
                    handle.write(body)
                    handle.write("\\n---END---\\n")
                sys.exit(int(os.environ.get("SEND_EXIT", "0")))
                """
            ),
        )
        self.gws = self.root / "gws.py"
        write(
            self.gws,
            textwrap.dedent(
                """\
                #!/usr/bin/env python3
                import json, os, sys
                with open(os.environ["FAKE_GWS_LOG"], "a", encoding="utf-8") as handle:
                    handle.write(json.dumps(sys.argv[1:]) + "\\n")
                if sys.argv[1:3] == ["auth", "status"]:
                    signed_in = os.environ.get("FAKE_GWS_AUTH") == "ok"
                    print(json.dumps({
                        "auth_method": "oauth" if signed_in else "none",
                        "plain_credentials_exists": signed_in,
                        "encrypted_credentials_exists": False,
                    }))
                    sys.exit(0)
                sys.exit(int(os.environ.get("FAKE_GWS_EXIT", "0")))
                """
            ),
        )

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
            *extra,
        ]

    def run_notify(self, argv: list[str], env: dict[str, str] | None = None) -> tuple[int, str]:
        saved = os.environ.copy()
        os.environ.pop("SPY", None)
        os.environ.pop("SEND_EXIT", None)
        os.environ.pop("FAKE_GWS_LOG", None)
        os.environ.pop("FAKE_GWS_AUTH", None)
        os.environ.pop("FAKE_GWS_EXIT", None)
        if env:
            os.environ.update(env)
        try:
            from io import StringIO
            from contextlib import redirect_stdout

            buf = StringIO()
            with redirect_stdout(buf):
                code = notify.main(argv)
            return code, buf.getvalue()
        finally:
            os.environ.clear()
            os.environ.update(saved)

    def test_body_has_no_address_argument(self) -> None:
        body = notify.message_body("notes", "https://example.test/v", "brew upgrade x")
        self.assertNotIn("@", body)
        self.assertIn("notes", body)
        self.assertIn("https://example.test/v", body)
        self.assertIn("brew upgrade x", body)
        self.assertIn(notify.UNSUBSCRIBE, body)
        self.assertEqual(notify.subject_for("vellum", "0.53.0"), "vellum v0.53.0 released")

    def test_upgrade_command_is_not_executed(self) -> None:
        marker = self.root / "should-not-exist"
        write(self.subs, "a@example.com\n")
        code, out = self.run_notify(
            self.base(
                "--dry-run",
                "--upgrade",
                f"brew upgrade x; touch {marker}",
            )
        )
        self.assertEqual(code, 0)
        self.assertIn(f"touch {marker}", out)
        self.assertFalse(marker.exists())

    def test_dry_run_prints_one_message_each_and_does_not_claim(self) -> None:
        write(self.subs, "a@example.com\nb@example.com\n# comment\n\n")
        code, out = self.run_notify(self.base("--dry-run"))
        self.assertEqual(code, 0)
        self.assertIn("would-send: 2", out)
        self.assertEqual(out.count("to: "), 2)
        a, b = out.split("\n\n---\n\n")
        self.assertIn("to: a@example.com", a)
        self.assertNotIn("b@example.com", a)
        self.assertIn("to: b@example.com", b)
        self.assertNotIn("a@example.com", b.split("to: ", 1)[1].split("\n", 1)[1])
        self.assertFalse(any(self.state.rglob("report")))
        self.assertFalse(self.spy.exists())

    def test_tool_filter_and_bad_line(self) -> None:
        write(
            self.subs,
            "a@example.com\nb@example.com vellum\nc@example.com cv\nnot-an-email\n",
        )
        code, out = self.run_notify(self.base("--dry-run"))
        self.assertEqual(code, 0)
        self.assertIn("would-send: 2", out)
        self.assertIn("to: a@example.com", out)
        self.assertIn("to: b@example.com", out)
        self.assertNotIn("to: c@example.com", out)
        self.assertIn("filtered: c@example.com", out)
        self.assertIn("skipped: line 4: not an address", out)

    def test_stranger_in_the_notes_is_not_a_recipient(self) -> None:
        write(self.subs, "a@example.com\n")
        code, out = self.run_notify(
            self.base("--dry-run", "--notes", "Ask stranger@example.com nothing.")
        )
        self.assertEqual(code, 0)
        self.assertEqual(out.count("to: "), 1)
        self.assertIn("to: a@example.com", out)
        self.assertNotIn("to: stranger@example.com", out)
        self.assertIn("stranger@example.com", out)

    def test_real_send_is_once_per_address_and_the_second_run_sends_nothing(self) -> None:
        write(self.subs, "b@example.com\na@example.com\n")
        env = {"SPY": str(self.spy), "SEND_EXIT": "0"}
        argv = self.base("--sender", "command", "--send-cmd", str(self.send_cmd))
        code, out = self.run_notify(argv, env)
        self.assertEqual(code, 0, out)
        self.assertIn("notified: b@example.com", out)
        self.assertIn("notified: a@example.com", out)
        sent = self.spy.read_text(encoding="utf-8")
        self.assertEqual(sent.count("---END---"), 2)
        self.assertEqual(sent.count("a@example.com"), 1)
        self.assertEqual(sent.count("b@example.com"), 1)
        first, second = sent.split("---END---")[:2]
        self.assertNotIn("a@example.com", first)
        self.assertNotIn("b@example.com", second)
        self.spy.write_text("", encoding="utf-8")
        code, again = self.run_notify(argv, env)
        self.assertEqual(code, 0, again)
        self.assertIn("already-sent: yes", again)
        self.assertIn("sent-nothing", again)
        self.assertEqual(self.spy.read_text(encoding="utf-8"), "")

    def test_version_spelling_shares_one_claim(self) -> None:
        write(self.subs, "a@example.com\n")
        env = {"SPY": str(self.spy)}
        argv = self.base("--sender", "command", "--send-cmd", str(self.send_cmd), "--version", "0.53.0")
        code, _out = self.run_notify(argv, env)
        self.assertEqual(code, 0)
        self.assertEqual(self.spy.read_text(encoding="utf-8").count("---END---"), 1)
        code, again = self.run_notify(
            self.base("--sender", "command", "--send-cmd", str(self.send_cmd), "--version", "v0.53.0"),
            env,
        )
        self.assertEqual(code, 0)
        self.assertIn("sent-nothing", again)
        self.assertEqual(self.spy.read_text(encoding="utf-8").count("---END---"), 1)

    def test_failed_send_exits_zero_and_is_not_retried(self) -> None:
        write(self.subs, "a@example.com\n")
        env = {"SPY": str(self.spy), "SEND_EXIT": "1"}
        argv = self.base("--sender", "command", "--send-cmd", str(self.send_cmd))
        code, out = self.run_notify(argv, env)
        self.assertEqual(code, 0, out)
        self.assertIn("not-notified: a@example.com:", out)
        self.assertIn("retry: remove ", out)
        code, again = self.run_notify(argv, {"SPY": str(self.spy), "SEND_EXIT": "0"})
        self.assertIn("sent-nothing", again)
        self.assertEqual(self.spy.read_text(encoding="utf-8").count("---END---"), 1)

    def test_no_sender_prints_a_block_with_no_address_and_no_claim(self) -> None:
        write(self.subs, "a@example.com\nb@example.com\n")
        code, out = self.run_notify(self.base("--sender", "none"))
        self.assertEqual(code, 0, out)
        self.assertIn(notify.HANDOVER_BEGIN, out)
        self.assertIn(notify.HANDOVER_END, out)
        self.assertIn("Subscribers have NOT been notified.", out)
        self.assertIn(notify.HANDOVER_INSTRUCTION, out)
        self.assertIn("subscribers: 2", out)
        self.assertIn("subject: vellum v0.53.0 released", out)
        self.assertNotIn("a@example.com", out)
        self.assertNotIn("b@example.com", out)
        self.assertNotIn("@", out)
        self.assertFalse(any(self.state.rglob("report")))
        code, sent = self.run_notify(
            self.base("--sender", "command", "--send-cmd", str(self.send_cmd)),
            {"SPY": str(self.spy)},
        )
        self.assertEqual(code, 0, sent)
        self.assertIn("notified: a@example.com", sent)
        self.assertEqual(self.spy.read_text(encoding="utf-8").count("---END---"), 2)

    def test_markdown_notes_become_plain_text_in_the_block(self) -> None:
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
        self.assertNotIn("a@example.com", out)
        for line in out.splitlines():
            self.assertFalse(line.startswith("- "))
            self.assertFalse(line.startswith("* "))

    def test_mark_sent_then_a_real_sender_sends_nothing(self) -> None:
        write(self.subs, "a@example.com\n")
        code, out = self.run_notify(
            [
                "--mark-sent",
                "--tool",
                "Vellum",
                "--version",
                "v0.54.0",
                "--subscribers",
                str(self.subs),
                "--state-dir",
                str(self.state),
            ]
        )
        self.assertEqual(code, 0, out)
        self.assertIn("marked-sent: yes", out)
        self.assertIn("subscribers: 1", out)
        self.assertNotIn("a@example.com", out)
        self.assertTrue((self.state / "vellum" / "0.54.0" / "report").is_file())
        code, again = self.run_notify(
            self.base(
                "--sender",
                "command",
                "--send-cmd",
                str(self.send_cmd),
                "--version",
                "0.54.0",
            ),
            {"SPY": str(self.spy)},
        )
        self.assertEqual(code, 0, again)
        self.assertIn("already-sent: yes", again)
        self.assertIn("sent-nothing", again)
        self.assertFalse(self.spy.exists())
        code, handover = self.run_notify(self.base("--sender", "none", "--version", "V0.54.0"))
        self.assertIn("sent-nothing", handover)
        self.assertNotIn("NOT been notified", handover)
        self.assertNotIn("@", handover)

    def test_empty_handover_does_not_claim(self) -> None:
        write(self.subs, "# nobody yet\n")
        code, out = self.run_notify(self.base("--sender", "none"))
        self.assertEqual(code, 0, out)
        self.assertIn("subscribers: 0", out)
        self.assertIn("NOT been notified", out)
        self.assertFalse(any(self.state.rglob("report")))
        write(self.subs, "a@example.com\n")
        code, sent = self.run_notify(
            self.base("--sender", "command", "--send-cmd", str(self.send_cmd)),
            {"SPY": str(self.spy)},
        )
        self.assertEqual(code, 0, sent)
        self.assertIn("notified: a@example.com", sent)
        self.assertEqual(self.spy.read_text(encoding="utf-8").count("---END---"), 1)

    def test_missing_file_is_visible_and_does_not_claim(self) -> None:
        code, out = self.run_notify(self.base("--sender", "none"))
        self.assertEqual(code, 0, out)
        self.assertIn("subscriber list missing", out)
        self.assertIn(notify.HANDOVER_BEGIN, out)
        self.assertNotIn(str(self.subs), out)
        self.assertFalse(any(self.state.rglob("*")))

    def test_duplicate_address_is_one_message(self) -> None:
        write(self.subs, "A@example.com cv\na@example.com vellum\n")
        code, out = self.run_notify(self.base("--dry-run"))
        self.assertEqual(code, 0, out)
        self.assertEqual(out.count("to: "), 1)
        self.assertIn("to: A@example.com", out)

    def test_gws_envelope_has_one_to_and_no_other_address(self) -> None:
        write(self.subs, "a@example.com\nb@example.com\n")
        log = self.root / "gws.log"
        env = {"FAKE_GWS_LOG": str(log), "FAKE_GWS_AUTH": "ok", "FAKE_GWS_EXIT": "0"}
        code, out = self.run_notify(
            self.base("--sender", "gws", "--gws-bin", str(self.gws)),
            env,
        )
        self.assertEqual(code, 0, out)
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
            text = msg.as_string()
            other = "b@example.com" if msg["To"] == "a@example.com" else "a@example.com"
            self.assertNotIn(other, text)
            payload = msg.get_payload(decode=True)
            self.assertIsNotNone(payload)
            decoded = payload.decode()
            self.assertIn("Ships the file watch fix.", decoded)
            self.assertIn(notify.UNSUBSCRIBE, decoded)
        self.assertEqual(sorted(seen), ["a@example.com", "b@example.com"])

    def test_auto_without_sign_in_sends_nothing(self) -> None:
        write(self.subs, "a@example.com\n")
        log = self.root / "gws.log"
        env = {"FAKE_GWS_LOG": str(log), "FAKE_GWS_AUTH": "none"}
        code, out = self.run_notify(self.base("--sender", "auto", "--gws-bin", str(self.gws)), env)
        self.assertEqual(code, 0, out)
        self.assertIn(notify.HANDOVER_BEGIN, out)
        self.assertIn("subscribers: 1", out)
        self.assertNotIn("a@example.com", out)
        self.assertNotIn("@", out)
        self.assertNotIn("gmail", log.read_text(encoding="utf-8"))
        self.assertFalse(any(self.state.rglob("report")))

    def test_preclaimed_slot_sends_nothing(self) -> None:
        write(self.subs, "a@example.com\n")
        leaf = self.state / "vellum" / "0.53.0"
        leaf.mkdir(parents=True)
        (leaf / "report").write_text("notified: a@example.com\n", encoding="utf-8")
        code, out = self.run_notify(
            self.base("--sender", "command", "--send-cmd", str(self.send_cmd)),
            {"SPY": str(self.spy)},
        )
        self.assertEqual(code, 0, out)
        self.assertIn("sent-nothing", out)
        self.assertIn("notified: a@example.com", out)
        self.assertFalse(self.spy.exists())

    def test_tool_path_cannot_escape_the_state_dir(self) -> None:
        write(self.subs, "a@example.com\n")
        outside = self.root / "outside"
        code, out = self.run_notify(
            self.base("--tool", "../outside", "--sender", "command", "--send-cmd", str(self.send_cmd)),
            {"SPY": str(self.spy)},
        )
        self.assertEqual(code, 0, out)
        self.assertIn("not-run", out)
        self.assertFalse(outside.exists())
        self.assertFalse(self.spy.exists())

    def test_state_files_are_not_world_readable(self) -> None:
        write(self.subs, "a@example.com\n")
        code, out = self.run_notify(
            self.base("--sender", "command", "--send-cmd", str(self.send_cmd)),
            {"SPY": str(self.spy)},
        )
        self.assertEqual(code, 0, out)
        report = next(self.state.rglob("report"))
        mode = stat.S_IMODE(report.stat().st_mode)
        self.assertEqual(mode & 0o077, 0)

    def test_usage_error_is_visible_and_exits_zero(self) -> None:
        code, out = self.run_notify([])
        self.assertEqual(code, 0)
        self.assertIn("not-run", out)

    def test_dry_run_does_not_call_gws(self) -> None:
        write(self.subs, "a@example.com\n")
        log = self.root / "gws.log"
        code, out = self.run_notify(
            self.base("--dry-run", "--sender", "auto", "--gws-bin", str(self.gws)),
            {"FAKE_GWS_LOG": str(log), "FAKE_GWS_AUTH": "ok"},
        )
        self.assertEqual(code, 0, out)
        self.assertIn("to: a@example.com", out)
        self.assertFalse(log.exists())


class ModuleTest(unittest.TestCase):
    def test_rfc822_rejects_a_list(self) -> None:
        with self.assertRaises(notify.UsageError):
            notify.rfc822("a@example.com, b@example.com", "s", "b")


if __name__ == "__main__":
    raise SystemExit(unittest.main(verbosity=1))
