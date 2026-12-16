#!/usr/bin/env python3
"""Tell each release subscriber, once, that a tool version shipped.

The subscriber file is the only list of recipients. The body is built
once and contains no address. Each send has exactly one To and no Cc
or Bcc. A directory created with mkdir, one per tool and version, is
the record that a real send was attempted; if it exists, this run
sends nothing.

A failure to send is printed and does not change the exit status, so a
release is not failed or held by this step. A dry-run prints the
messages and writes nothing.

When no sender is signed in, the default is a hand-over: send nothing,
write no claim, and print one block a releasing agent pastes to the
Jevons Overseer. The block carries a count, never an address. After
the Overseer has sent, `--mark-sent` writes the claim a real send
would have written, so a later sender sends nothing.

The gws path stays behind `--sender gws`, and behind `--sender auto`
once gws is signed in.

Already sent: ~/.local/state/release-notify/<tool>/<version>/
"""

from __future__ import annotations

import argparse
import base64
import json
import os
import re
import subprocess
import sys
import tempfile
from email.message import EmailMessage

DEFAULT_SUBSCRIBERS = os.path.expanduser("~/.config/release/subscribers")
DEFAULT_STATE = os.path.expanduser("~/.local/state/release-notify")

_COMPONENT = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._+-]{0,80}$")
_EMAIL = re.compile(r"^[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}$")
_SECRET = re.compile(r"(ya29\.[0-9A-Za-z._-]+|Bearer\s+)\S*")

UNSUBSCRIBE = "To stop receiving these, ask Marcelo."
HANDOVER_BEGIN = "===== RELEASE NOTIFY ====="
HANDOVER_END = "===== END RELEASE NOTIFY ====="
HANDOVER_INSTRUCTION = "Report this block to the Jevons Overseer, who sends it."

_HEADING = re.compile(r"^#{1,6}\s+(.*?)\s*#*\s*$")
_ULIST = re.compile(r"^[-*+]\s+(.*)$")
_OLIST = re.compile(r"^(\d+)[.)]\s+(.*)$")
_RULE = re.compile(r"^([-*_])\1{2,}\s*$")


class UsageError(Exception):
    pass


class SendError(Exception):
    pass


def redact(text: str) -> str:
    text = _SECRET.sub(r"\1[redacted]", text)
    return " ".join(text.split())[:400]


def normal_version(raw: str) -> str:
    version = raw.strip()
    if len(version) > 1 and version[0] in "vV":
        version = version[1:]
    if not _COMPONENT.match(version):
        raise UsageError(f"version {raw!r} is not a single version token")
    return version


def normal_tool(raw: str) -> str:
    tool = raw.strip().lower()
    if not _COMPONENT.match(tool):
        raise UsageError(f"tool {raw!r} is not a single tool name")
    return tool


def strip_inline(text: str) -> str:
    """Drop Markdown that a plain-text mailer would show as punctuation."""
    text = re.sub(r"!\[([^\]]*)\]\([^)]*\)", r"\1", text)
    text = re.sub(r"\[([^\]]+)\]\(([^)]+)\)", r"\1 (\2)", text)
    text = text.replace("**", "").replace("__", "")
    text = text.replace("`", "")
    text = re.sub(r"(?<!\w)\*([^*\n]+)\*(?!\w)", r"\1", text)
    text = re.sub(r"(?<!\w)_([^_\n]+)_(?!\w)", r"\1", text)
    return text


def plain_notes(notes: str) -> str:
    """Headings become capitalised lines. Lists stay indented text."""
    out: list[str] = []
    for line in notes.splitlines():
        stripped = line.strip()
        if not stripped:
            out.append("")
            continue
        if _RULE.match(stripped):
            continue
        heading = _HEADING.match(stripped)
        if heading:
            title = strip_inline(heading.group(1)).strip().upper()
            if out and out[-1] != "":
                out.append("")
            out.append(title)
            continue
        item = _ULIST.match(stripped)
        if item:
            out.append("  " + strip_inline(item.group(1)).strip())
            continue
        numbered = _OLIST.match(stripped)
        if numbered:
            body = strip_inline(numbered.group(2)).strip()
            out.append(f"  {numbered.group(1)}. {body}")
            continue
        out.append(strip_inline(line).rstrip())
    text = re.sub(r"\n{3,}", "\n\n", "\n".join(out)).strip()
    return text


def message_body(notes: str, url: str, upgrade: str) -> str:
    """Plain text the recipient reads. No address is an input."""
    parts = []
    cleaned = plain_notes(notes)
    if cleaned:
        parts.append(cleaned)
    parts.append(url.strip())
    parts.append("Upgrade:\n" + upgrade.strip())
    parts.append(UNSUBSCRIBE)
    return "\n\n".join(parts) + "\n"


def format_handover(count: int, subject: str, body: str, note: str | None = None) -> str:
    """One block, with a count and no address, for the Overseer to send."""
    lines = [
        HANDOVER_BEGIN,
        "Subscribers have NOT been notified.",
        f"subscribers: {count}",
    ]
    if note:
        lines.append(f"note: {note}")
    lines.append(f"subject: {subject}")
    lines.append("")
    lines.append(body.rstrip("\n"))
    lines.append("")
    lines.append(HANDOVER_INSTRUCTION)
    lines.append(HANDOVER_END)
    return "\n".join(lines) + "\n"


def subject_for(tool: str, version: str) -> str:
    return f"{tool} v{version} released"


def rfc822(to: str, subject: str, body: str) -> bytes:
    """One recipient. There is no Cc, Bcc, or address list to attach."""
    if not _EMAIL.match(to):
        raise UsageError(f"refusing to address {to!r}")
    msg = EmailMessage()
    msg["To"] = to
    msg["Subject"] = subject
    msg.set_content(body)
    return msg.as_bytes()


def parse_subscribers(text: str) -> tuple[list[tuple[str, frozenset[str]]], list[str]]:
    """Return (subscribers, skipped lines).

    One address per line. Further words are tool names. No words means
    every tool. Duplicate addresses collapse to one recipient.
    """
    merged: dict[str, tuple[str, frozenset[str]]] = {}
    order: list[str] = []
    skipped: list[str] = []
    for lineno, line in enumerate(text.splitlines(), 1):
        raw = line.split("#", 1)[0].strip()
        if not raw:
            continue
        parts = raw.split()
        email = parts[0]
        if not _EMAIL.match(email):
            skipped.append(f"line {lineno}: not an address")
            continue
        tools = frozenset(part.lower() for part in parts[1:])
        bad = [name for name in tools if not _COMPONENT.match(name)]
        if bad:
            skipped.append(f"line {lineno}: bad tool name")
            continue
        key = email.lower()
        if key not in merged:
            merged[key] = (email, tools)
            order.append(key)
            continue
        prev_email, prev_tools = merged[key]
        if not prev_tools or not tools:
            combined: frozenset[str] = frozenset()
        else:
            combined = prev_tools | tools
        merged[key] = (prev_email, combined)
    return [merged[key] for key in order], skipped


def load_subscribers(path: str) -> tuple[list[tuple[str, frozenset[str]]], list[str], str | None]:
    """Return (subscribers, skipped, problem). problem is set when the file cannot be read."""
    if not os.path.exists(path):
        return [], [], f"subscribers file missing: {path}"
    if not os.path.isfile(path):
        return [], [], f"subscribers path is not a file: {path}"
    try:
        os.chmod(path, 0o600)
    except OSError:
        pass
    try:
        with open(path, encoding="utf-8") as handle:
            text = handle.read()
    except OSError as exc:
        return [], [], f"subscribers file unreadable: {exc}"
    subscribers, skipped = parse_subscribers(text)
    return subscribers, skipped, None


def select(
    subscribers: list[tuple[str, frozenset[str]]], tool: str
) -> tuple[list[str], list[str]]:
    wanted: list[str] = []
    filtered: list[str] = []
    for email, tools in subscribers:
        if not tools or tool in tools:
            wanted.append(email)
        else:
            filtered.append(email)
    return wanted, filtered


def inside(root: str, path: str) -> bool:
    root_real = os.path.realpath(root)
    path_real = os.path.realpath(path)
    try:
        return os.path.commonpath([root_real, path_real]) == root_real
    except ValueError:
        return False


def existing_report(state_dir: str, tool: str, version: str) -> str | None:
    """The claim for this tool and version, if a previous run recorded one."""
    leaf = os.path.join(state_dir, tool, version)
    if os.path.islink(leaf) or not os.path.isdir(leaf):
        return None
    return read_report(leaf)


def claim(state_dir: str, tool: str, version: str) -> tuple[str, str | None]:
    """Atomically take the one slot for this tool and version.

    Returns (leaf, prior_report). prior_report is None when this call
    won the claim. A lost claim returns the recorded report (or a
    stand-in when the winner has not written one yet) and sends nothing.
    """
    if not inside(state_dir, state_dir):
        raise UsageError(f"state dir {state_dir!r} is not a usable path")
    os.makedirs(state_dir, mode=0o700, exist_ok=True)
    os.chmod(state_dir, 0o700)
    parent = os.path.join(state_dir, tool)
    if not inside(state_dir, parent):
        raise UsageError("refusing to write a state path outside the state dir")
    if os.path.islink(parent):
        raise UsageError(f"state path for {tool} is a symlink")
    os.makedirs(parent, mode=0o700, exist_ok=True)
    os.chmod(parent, 0o700)
    leaf = os.path.join(parent, version)
    if not inside(state_dir, leaf):
        raise UsageError("refusing to write a state path outside the state dir")
    try:
        os.mkdir(leaf, 0o700)
    except FileExistsError:
        return leaf, read_report(leaf)
    write_report(leaf, "status: in progress\n")
    return leaf, None


def report_path(leaf: str) -> str:
    return os.path.join(leaf, "report")


def read_report(leaf: str) -> str:
    path = report_path(leaf)
    try:
        with open(path, encoding="utf-8") as handle:
            return handle.read()
    except OSError:
        return "status: in progress\n"


def write_report(leaf: str, text: str) -> None:
    fd, tmp = tempfile.mkstemp(dir=leaf, prefix=".report.")
    try:
        os.chmod(tmp, 0o600)
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            handle.write(text)
            handle.flush()
            os.fsync(handle.fileno())
        os.chmod(tmp, 0o600)
        os.replace(tmp, report_path(leaf))
    except Exception:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise
    os.chmod(report_path(leaf), 0o600)


def gws_signed_in(binary: str, timeout: float) -> tuple[bool, str]:
    try:
        proc = subprocess.run(
            [binary, "auth", "status"],
            check=False,
            capture_output=True,
            text=True,
            timeout=timeout,
        )
    except (OSError, subprocess.TimeoutExpired) as exc:
        return False, redact(str(exc))
    if proc.returncode != 0:
        detail = proc.stderr.strip() or proc.stdout.strip() or f"exit {proc.returncode}"
        return False, redact(detail)
    try:
        data = json.loads(proc.stdout)
    except json.JSONDecodeError:
        return False, "gws auth status was not json"
    signed_in = bool(
        data.get("plain_credentials_exists")
        or data.get("encrypted_credentials_exists")
        or (data.get("auth_method") not in (None, "", "none"))
    )
    if signed_in:
        return True, ""
    return False, "gws is installed but not signed in"


def gws_send(binary: str, to: str, subject: str, body: str, timeout: float) -> None:
    raw = base64.urlsafe_b64encode(rfc822(to, subject, body)).decode("ascii")
    payload = json.dumps({"raw": raw})
    params = json.dumps({"userId": "me"})
    try:
        proc = subprocess.run(
            [
                binary,
                "gmail",
                "users",
                "messages",
                "send",
                "--params",
                params,
                "--json",
                payload,
            ],
            check=False,
            capture_output=True,
            text=True,
            timeout=timeout,
        )
    except (OSError, subprocess.TimeoutExpired) as exc:
        raise SendError(redact(str(exc))) from exc
    if proc.returncode != 0:
        detail = proc.stderr.strip() or proc.stdout.strip() or f"exit {proc.returncode}"
        raise SendError(redact(detail))


def command_send(program: str, to: str, subject: str, body: str, timeout: float) -> None:
    env = os.environ.copy()
    env["NOTIFY_TO"] = to
    env["NOTIFY_SUBJECT"] = subject
    env.pop("NOTIFY_ALL", None)
    try:
        proc = subprocess.run(
            [program],
            check=False,
            input=body.encode("utf-8"),
            capture_output=True,
            timeout=timeout,
            env=env,
        )
    except (OSError, subprocess.TimeoutExpired) as exc:
        raise SendError(redact(str(exc))) from exc
    if proc.returncode != 0:
        detail = proc.stderr.decode("utf-8", "replace").strip() or f"exit {proc.returncode}"
        raise SendError(redact(detail))


def format_outcomes(
    tool: str,
    version: str,
    notified: list[str],
    failed: list[tuple[str, str]],
    filtered: list[str],
    skipped: list[str],
    retry_path: str | None = None,
) -> str:
    lines = [f"notify: {tool} v{version}"]
    for email in notified:
        lines.append(f"notified: {email}")
    for email, reason in failed:
        lines.append(f"not-notified: {email}: {reason}")
    for email in filtered:
        lines.append(f"filtered: {email}")
    for item in skipped:
        lines.append(f"skipped: {item}")
    if not notified and not failed and not filtered and not skipped:
        lines.append("subscribers: none")
    if failed and retry_path:
        lines.append(f"retry: remove {retry_path}")
    return "\n".join(lines) + "\n"


def format_dry_run(
    tool: str,
    version: str,
    recipients: list[str],
    subject: str,
    body: str,
    filtered: list[str],
    skipped: list[str],
) -> str:
    lines = [
        f"dry-run: {tool} v{version}",
        f"would-send: {len(recipients)}",
    ]
    for email in filtered:
        lines.append(f"filtered: {email}")
    for item in skipped:
        lines.append(f"skipped: {item}")
    blocks = []
    for email in recipients:
        blocks.append(f"to: {email}\nsubject: {subject}\n\n{body}".rstrip("\n"))
    text = "\n".join(lines)
    if blocks:
        text += "\n\n" + "\n\n---\n\n".join(blocks)
    return text + "\n"


def sender_status(kind: str, send_cmd: str | None, gws_bin: str, timeout: float) -> tuple[bool, str]:
    if kind == "none":
        return False, "no sender configured"
    if kind == "command":
        if not send_cmd:
            raise UsageError("--sender command requires --send-cmd")
        return True, ""
    if kind == "gws":
        return True, ""
    if kind == "auto":
        return gws_signed_in(gws_bin, timeout)
    raise UsageError(f"unknown sender {kind}")


def deliver(kind: str, send_cmd: str | None, gws_bin: str, to: str, subject: str, body: str, timeout: float) -> None:
    if kind == "command":
        if not send_cmd:
            raise SendError("no send command")
        command_send(send_cmd, to, subject, body, timeout)
        return
    if kind in ("gws", "auto"):
        gws_send(gws_bin, to, subject, body, timeout)
        return
    raise SendError("no sender configured")


def run(cfg: argparse.Namespace) -> int:
    try:
        tool = normal_tool(cfg.tool)
        version = normal_version(cfg.version)
    except UsageError as exc:
        print(f"notify: not-run: {exc}")
        return 0

    if bool(cfg.notes) == bool(cfg.notes_file):
        which = "both" if cfg.notes else "neither"
        print(f"notify: not-run: pass exactly one of --notes and --notes-file ({which})")
        return 0
    if cfg.notes_file:
        try:
            with open(cfg.notes_file, encoding="utf-8") as handle:
                notes = handle.read()
        except OSError as exc:
            print(f"notify: not-run: notes file unreadable: {exc}")
            return 0
    else:
        notes = cfg.notes

    if not cfg.release_url.strip() or not cfg.upgrade.strip():
        print("notify: not-run: --release-url and --upgrade must not be empty")
        return 0

    subscribers, skipped, problem = load_subscribers(cfg.subscribers)
    subject = subject_for(tool, version)
    body = message_body(notes, cfg.release_url, cfg.upgrade)
    recipients, filtered = select(subscribers, tool) if not problem else ([], [])

    if cfg.dry_run:
        if problem:
            print(f"dry-run: {tool} v{version}\nwould-send: 0\nnote: subscriber list missing\n")
            return 0
        print(format_dry_run(tool, version, recipients, subject, body, filtered, skipped), end="")
        return 0

    try:
        available, why = sender_status(cfg.sender, cfg.send_cmd, cfg.gws_bin, cfg.timeout)
    except UsageError as exc:
        print(f"notify: not-run: {exc}")
        return 0

    # No signed-in sender: hand the notice to the Overseer. Send
    # nothing and write no claim. An existing claim (from a real send
    # or --mark-sent) still means this release was already told.
    if not available:
        prior = existing_report(cfg.state_dir, tool, version)
        if prior is not None:
            print(f"notify: {tool} v{version}\nalready-sent: yes\nsent-nothing\n{prior}", end="")
            return 0
        if problem:
            note = "subscriber list missing" if "missing" in problem else "subscriber list unreadable"
            print(format_handover(0, subject, body, note=note), end="")
            return 0
        print(format_handover(len(recipients), subject, body), end="")
        return 0

    if problem:
        print(f"notify: {tool} v{version}\nnot-run: subscriber list unreadable")
        return 0

    try:
        leaf, prior = claim(cfg.state_dir, tool, version)
    except (UsageError, OSError) as exc:
        print(f"notify: {tool} v{version}\nnot-notified: (none): could not record the send: {exc}")
        return 0
    if prior is not None:
        print(f"notify: {tool} v{version}\nalready-sent: yes\nsent-nothing\n{prior}", end="")
        return 0

    notified: list[str] = []
    failed: list[tuple[str, str]] = []
    for email in recipients:
        try:
            deliver(cfg.sender, cfg.send_cmd, cfg.gws_bin, email, subject, body, cfg.timeout)
        except SendError as exc:
            failed.append((email, str(exc)))
        else:
            notified.append(email)
    text = format_outcomes(
        tool, version, notified, failed, filtered, skipped, retry_path=leaf
    )
    try:
        write_report(leaf, "\n".join(text.splitlines()[1:]) + "\n")
    except OSError as exc:
        text += f"record: failed: {exc}\n"
    print(text, end="")
    return 0


def mark_sent(cfg: argparse.Namespace) -> int:
    """Record that this tool and version was already sent. Sends nothing."""
    try:
        tool = normal_tool(cfg.tool)
        version = normal_version(cfg.version)
    except UsageError as exc:
        print(f"notify: not-run: {exc}")
        return 0
    subscribers, _skipped, problem = load_subscribers(cfg.subscribers)
    if problem:
        print(f"notify: {tool} v{version}\nnot-run: subscriber list unreadable")
        return 0
    recipients, _filtered = select(subscribers, tool)
    report = f"marked-sent: yes\nsubscribers: {len(recipients)}\n"
    try:
        leaf, prior = claim(cfg.state_dir, tool, version)
    except (UsageError, OSError) as exc:
        print(f"notify: {tool} v{version}\nnot-run: could not record the send: {exc}")
        return 0
    if prior is not None:
        print(f"notify: {tool} v{version}\nalready-sent: yes\nsent-nothing\n{prior}", end="")
        return 0
    try:
        write_report(leaf, report)
    except OSError as exc:
        print(f"notify: {tool} v{version}\nrecord: failed: {exc}")
        return 0
    print(f"notify: {tool} v{version}\n{report}", end="")
    return 0


def parse_args(argv: list[str]) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        prog="notify.py",
        description="Email each release subscriber once for a tool version.",
        exit_on_error=False,
    )
    parser.add_argument("--tool", required=True)
    parser.add_argument("--version", required=True)
    parser.add_argument("--notes")
    parser.add_argument("--notes-file")
    parser.add_argument("--release-url", default="")
    parser.add_argument("--upgrade", default="")
    parser.add_argument("--subscribers", default=DEFAULT_SUBSCRIBERS)
    parser.add_argument("--state-dir", default=DEFAULT_STATE)
    parser.add_argument("--dry-run", action="store_true")
    parser.add_argument("--mark-sent", action="store_true")
    parser.add_argument("--sender", choices=("auto", "gws", "command", "none"), default="auto")
    parser.add_argument("--send-cmd")
    parser.add_argument("--gws-bin", default="gws")
    parser.add_argument("--timeout", type=float, default=15)
    try:
        return parser.parse_args(argv)
    except argparse.ArgumentError as exc:
        raise UsageError(str(exc)) from exc


def main(argv: list[str] | None = None) -> int:
    if argv is None:
        argv = sys.argv[1:]
    try:
        cfg = parse_args(argv)
    except UsageError as exc:
        print(f"notify: not-run: {exc}")
        return 0
    if cfg.mark_sent:
        return mark_sent(cfg)
    return run(cfg)


if __name__ == "__main__":
    sys.exit(main())
