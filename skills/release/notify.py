#!/usr/bin/env python3
"""Tell each release subscriber, once, that a tool version shipped.

The record is one fact per release and recipient, written only after
that recipient's message was accepted. "Already sent" means every
current recipient for this release has a sent fact. A directory is
not that fact.

Facts live under the state directory, one file per recipient, named
by a hash of the lowercased address. The file holds a state (`sending`
or `sent`) and a time. It never holds the address. No fact means
pending. A `sending` fact left by a run that died is uncertain: it is
counted, not resent, and two commands settle it.

A run that sends or hands off holds an exclusive lock on that release
for its whole length. A second run says another run is in progress
and does nothing else.

Sender "auto" sends by itself. It uses gws when asked for, otherwise
the owner's Gmail connector through one `claude -p` call (no new
credential: the connector is already the owner's). The send is checked
afterwards: the connector call must show exactly the address, subject
and body this script built, and return a message id. A call that sent
but cannot be verified leaves a `sending` fact (uncertain, never
resent) and says so.

Only when no sender can start (no `claude` on the PATH, sender none)
does the run print one block for the Jevons Overseer and record that a
handoff was issued; the block says why. It does not record a sent
fact. A later run, while that handoff is outstanding, does not print a
second block, and a signed-in sender does not start.

Guards about correctness, not approval: the notice and its links may
name only public repositories (an unknown visibility refuses, with the
reason), and a version already sent is never sent again.

A list that could not reach anyone is not a quiet success. When it is
missing, unreadable, empty, all malformed or all opted out, `outcome:
nobody` adds an `alert:` line and exits 3. When subscribers' own `tools=`
lists exclude the tool, that is `outcome: filtered (intended)`, exit 0.

Nothing the script prints or stores contains an address. Dry-run
writes nothing.
"""

from __future__ import annotations

import argparse
import base64
import fcntl
import hashlib
import json
import os
import re
import shutil
import stat
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.request
from email.message import EmailMessage

DEFAULT_SUBSCRIBERS = os.path.expanduser("~/.config/release/subscribers")
DEFAULT_STATE = os.path.expanduser("~/.local/state/release-notify")
SCRIPT = os.path.abspath(__file__)

_COMPONENT = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._+-]{0,80}$")
_EMAIL = re.compile(r"^[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}$")
_HEADING = re.compile(r"^#{1,6}\s+(.*?)\s*#*\s*$")
_ULIST = re.compile(r"^[-*+]\s+(.*)$")
_OLIST = re.compile(r"^(\d+)[.)]\s+(.*)$")
_RULE = re.compile(r"^([-*_])\1{2,}\s*$")
_NOTIFIED = re.compile(r"(?m)^notified:")

DEFAULT_OPTOUT_NAME = "optout"


def unsubscribe_text(tool: str) -> str:
    return f'To stop getting {tool} announcements, reply "unsubscribe". Other tools are unaffected.'
HANDOVER_BEGIN = "===== RELEASE NOTIFY ====="
HANDOVER_END = "===== END RELEASE NOTIFY ====="
HANDOVER_INSTRUCTION = "Report this block to the Jevons Overseer, who sends it."
EXIT_NOBODY = 3
NOBODY_ALERT = (
    "alert: NOTICE NOT SENT, nobody was told about this release. Report it. "
    "Do not edit the subscriber or opt-out list to change this."
)
BODY_BEGIN = "----- BODY -----"
BODY_END = "----- END BODY -----"


class UsageError(Exception):
    pass


class SendError(Exception):
    pass


class SentUnverified(SendError):
    """The connector reported a send, but what it sent cannot be confirmed.

    The message may have gone out, so the caller keeps the `sending` fact.
    """


GMAIL_SEND_TOOL = "mcp__claude_ai_Gmail__send_message"
CLAUDE_MIN_TIMEOUT = 120.0
_REPO_URL = re.compile(r"https?://github\.com/([A-Za-z0-9._-]+)/([A-Za-z0-9._-]+)")


class ListError(Exception):
    def __init__(self, reason: str) -> None:
        super().__init__(reason)
        self.reason = reason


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


def now() -> str:
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())


def digest(email: str) -> str:
    return hashlib.sha256(email.lower().encode("utf-8")).hexdigest()


def strip_inline(text: str) -> str:
    text = re.sub(r"!\[([^\]]*)\]\([^)]*\)", r"\1", text)
    text = re.sub(r"\[([^\]]+)\]\(([^)]+)\)", r"\1 (\2)", text)
    text = text.replace("**", "").replace("__", "")
    text = text.replace("`", "")
    text = re.sub(r"(?<!\w)\*([^*\n]+)\*(?!\w)", r"\1", text)
    text = re.sub(r"(?<!\w)_([^_\n]+)_(?!\w)", r"\1", text)
    return text


def plain_notes(notes: str) -> str:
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
    return re.sub(r"\n{3,}", "\n\n", "\n".join(out)).strip()


def message_body(notes: str, url: str, upgrade: str, tool: str) -> str:
    parts = []
    cleaned = plain_notes(notes)
    if cleaned:
        parts.append(cleaned)
    parts.append(url.strip())
    parts.append("Upgrade:\n" + upgrade.strip())
    parts.append(unsubscribe_text(tool))
    return "\n\n".join(parts) + "\n"


def subject_for(tool: str, version: str) -> str:
    return f"{tool} v{version} released"


def rfc822(to: str, subject: str, body: str) -> bytes:
    if not _EMAIL.match(to):
        raise UsageError(f"refusing to address {to!r}")
    msg = EmailMessage()
    msg["To"] = to
    msg["Subject"] = subject
    msg.set_content(body)
    return msg.as_bytes()


class SubscriberLine:
    def __init__(self, number: int, kind: str, email: str | None, tools: frozenset[str]) -> None:
        self.number = number
        self.kind = kind  # recipient, filtered, malformed
        self.email = email
        self.tools = tools
        self.digest = digest(email) if email else ""


def parse_subscribers(text: str, tool: str) -> list[SubscriberLine]:
    found: list[SubscriberLine] = []
    for number, line in enumerate(text.splitlines(), 1):
        raw = line.split("#", 1)[0].strip()
        if not raw:
            continue
        parts = raw.split()
        email = parts[0]
        if not _EMAIL.match(email):
            found.append(SubscriberLine(number, "malformed", None, frozenset()))
            continue
        if len(parts) == 1:
            found.append(SubscriberLine(number, "recipient", email, frozenset()))
            continue
        if len(parts) == 2 and parts[1].startswith("tools="):
            names = [name for name in parts[1][len("tools=") :].split(",") if name]
            if names and all(_COMPONENT.match(name) for name in names):
                tools = frozenset(name.lower() for name in names)
                kind = "recipient" if tool in tools else "filtered"
                found.append(SubscriberLine(number, kind, email, tools))
                continue
        found.append(SubscriberLine(number, "malformed", None, frozenset()))
    return found


def optout_path_for(subscribers: str) -> str:
    return os.path.join(os.path.dirname(os.path.abspath(subscribers)), DEFAULT_OPTOUT_NAME)


def read_optouts(path: str, tool: str) -> set[str]:
    """Digests of addresses that opted out of this tool. A line is
    `<address> <tool>[,<tool>...]`; `*` opts out of every tool. A missing
    file means nobody has opted out; an unreadable one refuses the send."""
    if not os.path.exists(path):
        return set()
    try:
        with open(path, "rb") as handle:
            text = handle.read().decode("utf-8")
    except (OSError, UnicodeDecodeError) as exc:
        raise ListError("opt-out list unreadable") from exc
    gone: set[str] = set()
    for line in text.splitlines():
        parts = line.split("#", 1)[0].split()
        if len(parts) != 2 or not _EMAIL.match(parts[0]):
            continue
        names = {name.lower() for name in parts[1].split(",") if name}
        if "*" in names or tool in names:
            gone.add(digest(parts[0]))
    return gone


def add_optout(path: str, email: str, tool: str) -> None:
    if not _EMAIL.match(email):
        raise UsageError("not an email address")
    tool = "*" if tool == "*" else normal_tool(tool)
    os.makedirs(os.path.dirname(path), exist_ok=True)
    fd = os.open(path, os.O_WRONLY | os.O_APPEND | os.O_CREAT, 0o600)
    with os.fdopen(fd, "a", encoding="utf-8") as handle:
        handle.write(f"{email} {tool}  # {time.strftime('%Y-%m-%d')}\n")


def read_subscribers(path: str, tool: str) -> tuple[list[SubscriberLine], str | None]:
    """Return (lines, mode warning). Never changes the file mode."""
    if not os.path.exists(path):
        raise ListError("subscriber list missing")
    if not os.path.isfile(path):
        raise ListError("subscriber list is not a file")
    mode = stat.S_IMODE(os.stat(path).st_mode)
    warning = None
    if mode & 0o077:
        warning = "warning: subscriber list mode is looser than 600"
    try:
        with open(path, "rb") as handle:
            data = handle.read()
        text = data.decode("utf-8")
    except UnicodeDecodeError as exc:
        raise ListError("subscriber list is not valid utf-8") from exc
    except OSError as exc:
        raise ListError("subscriber list unreadable") from exc
    lines = parse_subscribers(text, tool)
    gone = read_optouts(optout_path_for(path), tool)
    for line in lines:
        if line.kind == "recipient" and line.digest in gone:
            line.kind = "optedout"
    return lines, warning


def release_dir(state_dir: str, tool: str, version: str) -> str:
    root = os.path.realpath(state_dir)
    leaf = os.path.realpath(os.path.join(root, tool, version))
    try:
        if os.path.commonpath([root, leaf]) != root:
            raise UsageError("refusing to write a state path outside the state dir")
    except ValueError as exc:
        raise UsageError("refusing to write a state path outside the state dir") from exc
    return leaf


def fact_dir(directory: str) -> str:
    return os.path.join(directory, "facts")


def read_facts(directory: str) -> dict[str, str]:
    folder = fact_dir(directory)
    facts: dict[str, str] = {}
    if not os.path.isdir(folder):
        return facts
    for name in os.listdir(folder):
        path = os.path.join(folder, name)
        if not os.path.isfile(path):
            continue
        try:
            with open(path, encoding="utf-8") as handle:
                state = handle.readline().strip()
        except (OSError, UnicodeDecodeError):
            continue
        if state in ("sent", "sending"):
            facts[name] = state
    return facts


def write_fact(directory: str, email_digest: str, state: str) -> None:
    folder = fact_dir(directory)
    os.makedirs(folder, mode=0o700, exist_ok=True)
    os.chmod(folder, 0o700)
    path = os.path.join(folder, email_digest)
    fd, tmp = tempfile.mkstemp(dir=folder, prefix=".fact.")
    try:
        os.chmod(tmp, 0o600)
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            handle.write(f"{state}\n{now()}\n")
        os.chmod(tmp, 0o600)
        os.replace(tmp, path)
    except Exception:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise
    os.chmod(path, 0o600)


def remove_fact(directory: str, email_digest: str) -> None:
    try:
        os.remove(os.path.join(fact_dir(directory), email_digest))
    except OSError:
        pass


def handoff_path(directory: str) -> str:
    return os.path.join(directory, "handoff")


def read_handoff(directory: str) -> str | None:
    try:
        with open(handoff_path(directory), encoding="utf-8") as handle:
            text = handle.read().strip()
    except (OSError, UnicodeDecodeError):
        return None
    return text or None


def write_handoff(directory: str, when: str) -> None:
    path = handoff_path(directory)
    fd, tmp = tempfile.mkstemp(dir=directory, prefix=".handoff.")
    try:
        os.chmod(tmp, 0o600)
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            handle.write(when + "\n")
        os.replace(tmp, path)
    except Exception:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise
    os.chmod(path, 0o600)


class ReleaseLock:
    def __init__(self, directory: str) -> None:
        os.makedirs(directory, mode=0o700, exist_ok=True)
        os.chmod(directory, 0o700)
        self.fd = os.open(os.path.join(directory, "lock"), os.O_CREAT | os.O_RDWR, 0o600)
        try:
            fcntl.flock(self.fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
            self.held = True
        except BlockingIOError:
            self.held = False

    def release(self) -> None:
        if self.fd is None:
            return
        try:
            fcntl.flock(self.fd, fcntl.LOCK_UN)
        except OSError:
            pass
        os.close(self.fd)
        self.fd = None


def bucket(lines: list[SubscriberLine], facts: dict[str, str]) -> tuple[list, list, list]:
    pending: list[SubscriberLine] = []
    sent: list[SubscriberLine] = []
    uncertain: list[SubscriberLine] = []
    for line in lines:
        if line.kind != "recipient":
            continue
        state = facts.get(line.digest)
        if state == "sent":
            sent.append(line)
        elif state == "sending":
            uncertain.append(line)
        else:
            pending.append(line)
    return pending, sent, uncertain


def numbers(lines: list[SubscriberLine]) -> str:
    return ",".join(str(line.number) for line in lines)


def unique_pending(pending: list[SubscriberLine]) -> list[SubscriberLine]:
    seen: set[str] = set()
    chosen: list[SubscriberLine] = []
    for line in pending:
        if line.digest in seen:
            continue
        seen.add(line.digest)
        chosen.append(line)
    return chosen


def malformed(lines: list[SubscriberLine]) -> list[SubscriberLine]:
    return [line for line in lines if line.kind == "malformed"]


def filtered(lines: list[SubscriberLine]) -> list[SubscriberLine]:
    return [line for line in lines if line.kind == "filtered"]


def known_addresses(lines: list[SubscriberLine]) -> list[str]:
    found = []
    for line in lines:
        if line.email:
            found.append(line.email)
    return found


def contains_address(text: str, addresses: list[str]) -> bool:
    lowered = text.lower()
    return any(address.lower() in lowered for address in addresses)


def emit(lines: list[str]) -> int:
    """Print the outcome and return the exit status: 3 when nobody is told."""
    nobody = bool(lines) and lines[0] == "outcome: nobody"
    if nobody:
        lines = [*lines, NOBODY_ALERT]
    sys.stdout.write("\n".join(lines) + ("\n" if lines else ""))
    return EXIT_NOBODY if nobody else 0


def fail(reason: str) -> int:
    return emit(["outcome: failed", f"reason: {reason}"])


def warn(warning: str | None) -> None:
    if warning:
        print(warning, file=sys.stderr)


def list_summary(lines: list[SubscriberLine]) -> list[str]:
    bad = malformed(lines)
    skipped = filtered(lines)
    out = [f"malformed: {len(bad)}", f"filtered: {len(skipped)}"]
    opted = [line for line in lines if line.kind == "optedout"]
    if opted:
        out.append(f"opted-out: {len(opted)}")
        out.append(f"opted-out-lines: {numbers(opted)}")
    if bad:
        out.append(f"malformed-lines: {numbers(bad)}")
    if skipped:
        out.append(f"filtered-lines: {numbers(skipped)}")
    return out


def nobody_reason(lines: list[SubscriberLine]) -> str | None:
    recipients = [line for line in lines if line.kind == "recipient"]
    if recipients:
        return None
    if malformed(lines):
        return "every subscriber line is malformed" if len(malformed(lines)) == len(lines) else "no recipient for this release"
    if any(line.kind == "optedout" for line in lines):
        return "every subscriber has opted out"
    return "no valid subscribers"


def settle_lines(tool: str, version: str) -> list[str]:
    delivered = f"{SCRIPT} --settle delivered --tool {tool} --version {version}"
    again = f"{SCRIPT} --settle again --tool {tool} --version {version}"
    return [f"settle-delivered: {delivered}", f"settle-again: {again}"]


def format_block(count: int, subject: str, body: str, why: str = "") -> str:
    return (
        f"{HANDOVER_BEGIN}\n"
        "Subscribers have NOT been notified.\n"
        + (f"why: {why}\n" if why else "")
        + f"subscribers: {count}\n"
        f"subject: {subject}\n"
        f"{BODY_BEGIN}\n"
        f"{body.rstrip()}\n"
        f"{BODY_END}\n"
        f"{HANDOVER_INSTRUCTION}\n"
        f"{HANDOVER_END}\n"
    )


def report_means_sent(text: str) -> bool:
    if "status: in progress" in text:
        return False
    if "marked-sent:" in text:
        return True
    return _NOTIFIED.search(text) is not None


def first_recipient(lines: list[SubscriberLine]) -> SubscriberLine | None:
    for line in lines:
        if line.kind == "recipient":
            return line
    return None


def migrate(state_dir: str, subscribers: str) -> None:
    """Convert old per-release reports once. Counts only, never an address."""
    if not os.path.isdir(state_dir):
        return
    migrated = 0
    removed_addresses = 0
    removed_old = 0
    for tool in sorted(os.listdir(state_dir)):
        tool_dir = os.path.join(state_dir, tool)
        if not os.path.isdir(tool_dir) or not _COMPONENT.match(tool):
            continue
        for version in sorted(os.listdir(tool_dir)):
            version_dir = os.path.join(tool_dir, version)
            report = os.path.join(version_dir, "report")
            if not os.path.isfile(report) or not _COMPONENT.match(version):
                continue
            try:
                with open(report, "rb") as handle:
                    raw = handle.read()
            except OSError:
                continue
            if b"@" in raw:
                removed_addresses += 1
            text = raw.decode("utf-8", "replace")
            if report_means_sent(text):
                try:
                    lines, _warning = read_subscribers(subscribers, tool)
                except ListError:
                    lines = []
                recipient = first_recipient(lines)
                facts = read_facts(version_dir)
                if recipient and facts.get(recipient.digest) != "sent":
                    write_fact(version_dir, recipient.digest, "sent")
                    migrated += 1
            try:
                os.remove(report)
                removed_old += 1
            except OSError:
                pass
    if migrated or removed_addresses or removed_old:
        print(f"migrated-sent: {migrated}", file=sys.stderr)
        print(f"removed-address-records: {removed_addresses}", file=sys.stderr)
        print(f"removed-old-records: {removed_old}", file=sys.stderr)


def gws_send(binary: str, to: str, subject: str, body: str, timeout: float) -> None:
    raw = base64.urlsafe_b64encode(rfc822(to, subject, body)).decode("ascii")
    try:
        proc = subprocess.run(
            [
                binary,
                "gmail",
                "users",
                "messages",
                "send",
                "--params",
                json.dumps({"userId": "me"}),
                "--json",
                json.dumps({"raw": raw}),
            ],
            check=False,
            capture_output=True,
            text=True,
            timeout=timeout,
        )
    except subprocess.TimeoutExpired as exc:
        raise SendError("sender timed out") from exc
    except OSError as exc:
        raise SendError("sender could not start") from exc
    if proc.returncode != 0:
        raise SendError(f"sender exited {proc.returncode}")


def command_send(program: str, to: str, subject: str, body: str, timeout: float) -> None:
    env = os.environ.copy()
    env["NOTIFY_TO"] = to
    env["NOTIFY_SUBJECT"] = subject
    try:
        proc = subprocess.run(
            [program],
            check=False,
            input=body.encode("utf-8"),
            capture_output=True,
            timeout=timeout,
            env=env,
        )
    except subprocess.TimeoutExpired as exc:
        raise SendError("sender timed out") from exc
    except OSError as exc:
        raise SendError("sender could not start") from exc
    if proc.returncode != 0:
        raise SendError(f"sender exited {proc.returncode}")


def claude_send(binary: str, to: str, subject: str, body: str, timeout: float) -> None:
    """Send through the owner's Gmail connector with one `claude -p` call.

    The model is only the hands: it is given the exact arguments. The
    stream is then checked, so a changed address, subject or body is
    caught, and a send with no message id is not counted as sent.
    """
    if not _EMAIL.match(to):
        raise UsageError(f"refusing to address {to!r}")
    args = {"to": [to], "subject": subject, "body": body}
    prompt = (
        f"Call the tool {GMAIL_SEND_TOOL} exactly once, with exactly these JSON arguments "
        "and no changes of any character, then stop. Do not call any other tool and do "
        "not retry. Arguments:\n" + json.dumps(args, ensure_ascii=False)
    )
    cmd = [
        binary, "-p", "--model", "haiku", "--output-format", "stream-json", "--verbose",
        "--allowedTools", GMAIL_SEND_TOOL, "--no-session-persistence", prompt,
    ]
    try:
        proc = subprocess.run(
            cmd, check=False, capture_output=True, text=True, timeout=max(timeout, CLAUDE_MIN_TIMEOUT),
            stdin=subprocess.DEVNULL,
        )
    except subprocess.TimeoutExpired as exc:
        raise SentUnverified("sender timed out; the message may have gone out") from exc
    except OSError as exc:
        raise SendError("sender could not start") from exc
    calls: list[dict] = []
    results: dict[str, tuple[bool, str]] = {}
    for raw in proc.stdout.splitlines():
        try:
            event = json.loads(raw)
        except ValueError:
            continue
        content = (event.get("message") or {}).get("content")
        if not isinstance(content, list):
            continue
        for item in content:
            if not isinstance(item, dict):
                continue
            if item.get("type") == "tool_use" and item.get("name") == GMAIL_SEND_TOOL:
                calls.append(item)
            elif item.get("type") == "tool_result":
                text = item.get("content")
                if isinstance(text, list):
                    text = " ".join(part.get("text", "") for part in text if isinstance(part, dict))
                results[item.get("tool_use_id", "")] = (bool(item.get("is_error")), str(text))
    if not calls:
        raise SendError(f"the connector was not called (exit {proc.returncode})")
    accepted = [
        call for call in calls
        if call.get("id") in results and not results[call["id"]][0] and '"id"' in results[call["id"]][1]
    ]
    if not accepted:
        raise SendError("the connector refused the message")
    if len(calls) != 1 or calls[0].get("input") != args:
        raise SentUnverified("the connector sent, but the message differs from what was built")


def repo_is_public(owner: str, repo: str, timeout: float = 15) -> bool | None:
    """True for public, False for private or missing, None when unknown.

    Anonymous, so a private repository answers 404.
    """
    request = urllib.request.Request(f"https://github.com/{owner}/{repo}", method="HEAD")
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            return response.status == 200
    except urllib.error.HTTPError as exc:
        return False if exc.code in (403, 404, 410) else None
    except (urllib.error.URLError, OSError, TimeoutError):
        return None


def private_link_problem(text: str, mode: str) -> str | None:
    """A reason when the notice links a repository that is not public."""
    if mode == "off":
        return None
    seen: set[tuple[str, str]] = set()
    for owner, repo in _REPO_URL.findall(text):
        repo = repo.removesuffix(".git").rstrip(".")
        key = (owner.lower(), repo.lower())
        if key in seen or not repo:
            continue
        seen.add(key)
        verdict = repo_is_public(owner, repo)
        if verdict is False:
            return f"the notice links {owner}/{repo}, which is not public"
        if verdict is None:
            return f"could not confirm that {owner}/{repo} is public"
    return None


def deliver(kind: str, send_cmd: str | None, gws_bin: str, to: str, subject: str, body: str, timeout: float, claude_bin: str = "claude") -> None:
    if kind == "claude":
        claude_send(claude_bin, to, subject, body, timeout)
        return
    if kind == "command":
        if not send_cmd:
            raise SendError("sender could not start")
        command_send(send_cmd, to, subject, body, timeout)
        return
    if kind == "gws":
        gws_send(gws_bin, to, subject, body, timeout)
        return
    raise SendError("sender could not start")


def require_message(cfg: argparse.Namespace) -> tuple[str, str, str] | None:
    if bool(cfg.notes) == bool(cfg.notes_file):
        which = "both" if cfg.notes else "neither"
        fail(f"pass exactly one of --notes and --notes-file ({which})")
        return None
    if cfg.notes_file:
        try:
            with open(cfg.notes_file, "rb") as handle:
                notes = handle.read().decode("utf-8")
        except UnicodeDecodeError:
            fail("notes file is not valid utf-8")
            return None
        except OSError:
            fail("notes file unreadable")
            return None
    else:
        notes = cfg.notes
    if not cfg.release_url.strip() or not cfg.upgrade.strip():
        fail("--release-url and --upgrade must not be empty")
        return None
    return notes, cfg.release_url, cfg.upgrade


def load(cfg: argparse.Namespace, tool: str, version: str) -> tuple[list[SubscriberLine], str] | int:
    """The list and state directory, or the exit status once a bad list is reported."""
    try:
        lines, warning = read_subscribers(cfg.subscribers, tool)
    except ListError as exc:
        return emit(["outcome: nobody", f"reason: {exc.reason}"])
    warn(warning)
    return lines, release_dir(cfg.state_dir, tool, version)


def handoff_waiting(directory: str, pending: list[SubscriberLine]) -> list[str] | None:
    when = read_handoff(directory) if os.path.isdir(directory) else None
    if when and pending:
        return [
            "outcome: handoff-waiting",
            "reason: a handoff is already waiting on the Overseer",
            f"handoff-time: {when}",
            f"pending: {len(unique_pending(pending))}",
        ]
    return None


def outcome_for_quiet(lines: list[SubscriberLine], pending, sent, uncertain) -> list[str] | None:
    reason = nobody_reason(lines)
    if reason is not None:
        # A line its own tools= list filtered could receive notices: intended.
        if filtered(lines):
            return ["outcome: filtered (intended)", *list_summary(lines)]
        return ["outcome: nobody", f"reason: {reason}", *list_summary(lines)]
    if pending:
        return None
    if uncertain:
        return [
            "outcome: uncertain",
            f"uncertain: {len(unique_pending(uncertain))}",
            f"sent: {len(unique_pending(sent))}",
            "pending: 0",
        ]
    return [
        "outcome: already-complete",
        f"sent: {len(unique_pending(sent))}",
        "pending: 0",
        *list_summary(lines),
    ]


def cmd_dry_run(cfg: argparse.Namespace, tool: str, version: str) -> int:
    built = require_message(cfg)
    if built is None:
        return 0
    notes, url, upgrade = built
    loaded = load(cfg, tool, version)
    if isinstance(loaded, int):
        return loaded
    lines, directory = loaded
    facts = read_facts(directory) if os.path.isdir(directory) else {}
    pending, _sent, _uncertain = bucket(lines, facts)
    to_send = unique_pending(pending)
    subject = subject_for(tool, version)
    body = message_body(notes, url, upgrade, tool)
    if to_send and contains_address(body, known_addresses(lines)):
        return emit(["outcome: refused", "reason: the notice contains a subscriber address"])
    private = private_link_problem(body, cfg.repo_check)
    if private:
        return emit(["outcome: refused", f"reason: {private}"])
    reason = nobody_reason(lines)
    out = [
        "outcome: dry-run",
        "sender: " + ("claude" if cfg.sender in ("auto", "claude") and shutil.which(cfg.claude_bin) else "none (handoff block)")
        if cfg.sender != "gws" and cfg.sender != "command" else f"sender: {cfg.sender}",
        f"would-send: {len(to_send)}",
        f"lines: {numbers(to_send)}" if to_send else "lines:",
        *list_summary(lines),
    ]
    if reason:
        out.insert(1, "reason: filtered (intended)" if filtered(lines) else f"reason: {reason}")
    if to_send:
        out.extend(["subject: " + subject, BODY_BEGIN, body.rstrip("\n"), BODY_END])
    return emit(out)


def cmd_pending(cfg: argparse.Namespace, tool: str, version: str) -> int:
    loaded = load(cfg, tool, version)
    if isinstance(loaded, int):
        return loaded
    lines, directory = loaded
    facts = read_facts(directory) if os.path.isdir(directory) else {}
    pending, _sent, _uncertain = bucket(lines, facts)
    if pending:
        sys.stdout.write("".join(f"{line.number}\n" for line in pending))
    return 0


def cmd_mark_sent(cfg: argparse.Namespace, tool: str, version: str) -> int:
    raw = [part.strip() for part in cfg.lines.split(",") if part.strip()]
    if not raw:
        return emit(["outcome: refused", "reason: --mark-sent requires --lines"])
    try:
        wanted = [int(part) for part in raw]
    except ValueError:
        return emit(["outcome: refused", "reason: --lines must be line numbers"])
    loaded = load(cfg, tool, version)
    if isinstance(loaded, int):
        return loaded
    lines, directory = loaded
    by_number = {line.number: line for line in lines}
    facts = read_facts(directory) if os.path.isdir(directory) else {}
    pending, _sent, _uncertain = bucket(lines, facts)
    pending_numbers = {line.number for line in pending}
    problems = []
    chosen: list[SubscriberLine] = []
    for number in wanted:
        line = by_number.get(number)
        if line is None:
            problems.append(f"line {number} is not a recipient")
        elif line.kind == "malformed":
            problems.append(f"line {number} is malformed")
        elif line.kind == "filtered":
            problems.append(f"line {number} is filtered out")
        elif number not in pending_numbers:
            problems.append(f"line {number} is not pending")
        else:
            chosen.append(line)
    if problems:
        return emit(["outcome: refused", *[f"reason: {problem}" for problem in problems]])
    lock = ReleaseLock(directory)
    try:
        if not lock.held:
            return emit(["outcome: in-progress"])
        facts = read_facts(directory)
        pending, _sent, _uncertain = bucket(lines, facts)
        pending_numbers = {line.number for line in pending}
        if any(line.number not in pending_numbers for line in chosen):
            return emit(["outcome: refused", "reason: a line is not pending"])
        for line in unique_pending(chosen):
            write_fact(directory, line.digest, "sent")
        return emit(["outcome: marked", f"lines: {numbers(chosen)}"])
    finally:
        lock.release()


def cmd_settle(cfg: argparse.Namespace, tool: str, version: str) -> int:
    loaded = load(cfg, tool, version)
    if isinstance(loaded, int):
        return loaded
    lines, directory = loaded
    if not os.path.isdir(directory):
        return emit(["outcome: settled", "uncertain: 0"])
    lock = ReleaseLock(directory)
    try:
        if not lock.held:
            return emit(["outcome: in-progress"])
        facts = read_facts(directory)
        pending, sent, uncertain = bucket(lines, facts)
        uncertain_digests = {line.digest for line in uncertain}
        if cfg.settle == "delivered":
            for email_digest in uncertain_digests:
                write_fact(directory, email_digest, "sent")
        else:
            for email_digest in uncertain_digests:
                remove_fact(directory, email_digest)
        facts = read_facts(directory)
        pending, sent, uncertain = bucket(lines, facts)
        return emit(
            [
                "outcome: settled",
                f"uncertain: {len(unique_pending(uncertain))}",
                f"sent: {len(unique_pending(sent))}",
                f"pending: {len(unique_pending(pending))}",
            ]
        )
    finally:
        lock.release()


def cmd_send(cfg: argparse.Namespace, tool: str, version: str, sender: str) -> int:
    built = require_message(cfg)
    if built is None:
        return 0
    notes, url, upgrade = built
    loaded = load(cfg, tool, version)
    if isinstance(loaded, int):
        return loaded
    lines, directory = loaded
    subject = subject_for(tool, version)
    body = message_body(notes, url, upgrade, tool)
    if contains_address(body, known_addresses(lines)):
        return emit(["outcome: refused", "reason: the notice contains a subscriber address"])
    private = private_link_problem(body, cfg.repo_check)
    if private:
        return emit(["outcome: refused", f"reason: {private}"])
    if nobody_reason(lines):
        facts = read_facts(directory) if os.path.isdir(directory) else {}
        pending, sent, uncertain = bucket(lines, facts)
        quiet = outcome_for_quiet(lines, pending, sent, uncertain)
        return emit(quiet or ["outcome: nobody", "reason: no valid subscribers"])
    lock = ReleaseLock(directory)
    try:
        if not lock.held:
            return emit(["outcome: in-progress"])
        facts = read_facts(directory)
        pending, sent, uncertain = bucket(lines, facts)
        waiting = handoff_waiting(directory, pending)
        if waiting is not None:
            return emit([*waiting, *list_summary(lines)])
        quiet = outcome_for_quiet(lines, pending, sent, uncertain)
        if quiet is not None and not pending:
            if uncertain:
                quiet.extend(settle_lines(tool, version))
            return emit(quiet)
        failed: list[SubscriberLine] = []
        unverified: list[SubscriberLine] = []
        reason = ""
        for line in unique_pending(pending):
            write_fact(directory, line.digest, "sending")
            try:
                deliver(sender, cfg.send_cmd, cfg.gws_bin, line.email or "", subject, body, cfg.timeout, cfg.claude_bin)
            except SentUnverified as exc:
                # It may have gone out: keep the `sending` fact so it is never resent.
                unverified.append(line)
                reason = str(exc)
            except SendError as exc:
                remove_fact(directory, line.digest)
                failed.append(line)
                reason = str(exc)
            else:
                write_fact(directory, line.digest, "sent")
        facts = read_facts(directory)
        pending, sent, uncertain = bucket(lines, facts)
        if failed:
            outcome = "partly-sent"
        elif pending or uncertain:
            outcome = "partly-sent"
        else:
            outcome = "sent"
        out = [
            f"outcome: {outcome}",
            f"sent: {len(unique_pending(sent))}",
            f"pending: {len(unique_pending(pending))}",
            f"failed: {len(unique_pending(failed))}",
            f"uncertain: {len(unique_pending(uncertain))}",
            *list_summary(lines),
        ]
        if failed:
            out.append(f"failed-lines: {numbers(failed)}")
            out.append(f"reason: {reason}")
        if unverified:
            out.append(f"unverified-lines: {numbers(unverified)}")
            out.append(f"reason: {reason}")
        if uncertain:
            out.extend(settle_lines(tool, version))
        return emit(out)
    finally:
        lock.release()


def cmd_handoff(cfg: argparse.Namespace, tool: str, version: str, why: str) -> int:
    built = require_message(cfg)
    if built is None:
        return 0
    notes, url, upgrade = built
    loaded = load(cfg, tool, version)
    if isinstance(loaded, int):
        return loaded
    lines, directory = loaded
    subject = subject_for(tool, version)
    body = message_body(notes, url, upgrade, tool)
    private = private_link_problem(body, cfg.repo_check)
    if private:
        return emit(["outcome: refused", f"reason: {private}"])
    if nobody_reason(lines):
        return emit(outcome_for_quiet(lines, [], [], []) or ["outcome: nobody", "reason: no valid subscribers"])
    lock = ReleaseLock(directory)
    try:
        if not lock.held:
            return emit(["outcome: in-progress"])
        facts = read_facts(directory)
        pending, sent, uncertain = bucket(lines, facts)
        quiet = outcome_for_quiet(lines, pending, sent, uncertain)
        if quiet is not None and not pending:
            if uncertain:
                quiet.extend(settle_lines(tool, version))
            return emit(quiet)
        waiting = handoff_waiting(directory, pending)
        if waiting is not None:
            return emit([*waiting, *list_summary(lines)])
        to_hand = unique_pending(pending)
        block = format_block(len(to_hand), subject, body, why)
        if contains_address(block, known_addresses(lines)):
            return emit(["outcome: refused", "reason: the notice contains a subscriber address"])
        write_handoff(directory, now())
        return emit(
            [
                "outcome: block",
                f"reason: {why}",
                f"pending: {len(to_hand)}",
                f"lines: {numbers(to_hand)}",
                *list_summary(lines),
                block.rstrip("\n"),
            ]
        )
    finally:
        lock.release()


def conflicting(cfg: argparse.Namespace) -> str | None:
    actions = [name for name in ("mark_sent", "pending", "settle") if getattr(cfg, name)]
    if cfg.dry_run and (cfg.mark_sent or cfg.settle or cfg.pending):
        return "--dry-run cannot be combined with --mark-sent, --pending, or --settle"
    if len(actions) > 1:
        return "pass only one of --mark-sent, --pending, and --settle"
    if cfg.mark_sent and not cfg.lines.strip():
        return "--mark-sent requires --lines"
    if cfg.sender == "command" and not cfg.send_cmd and not cfg.dry_run and not actions:
        return "--sender command requires --send-cmd"
    return None


def run(cfg: argparse.Namespace) -> int:
    problem = conflicting(cfg)
    if problem:
        return emit(["outcome: refused", f"reason: {problem}"])
    try:
        tool = normal_tool(cfg.tool)
        version = normal_version(cfg.version)
    except UsageError as exc:
        return fail(str(exc))
    if not cfg.dry_run:
        migrate(cfg.state_dir, cfg.subscribers)
    if cfg.dry_run:
        return cmd_dry_run(cfg, tool, version)
    if cfg.pending:
        return cmd_pending(cfg, tool, version)
    if cfg.mark_sent:
        return cmd_mark_sent(cfg, tool, version)
    if cfg.settle:
        return cmd_settle(cfg, tool, version)
    sender = cfg.sender
    if sender == "auto":
        if shutil.which(cfg.claude_bin):
            sender = "claude"
        else:
            return cmd_handoff(cfg, tool, version, f"no sender can start: {cfg.claude_bin} is not on the PATH")
    if sender in ("command", "gws", "claude"):
        return cmd_send(cfg, tool, version, sender)
    return cmd_handoff(cfg, tool, version, "sender none was asked for")


def parse_args(argv: list[str]) -> argparse.Namespace:
    parser = argparse.ArgumentParser(prog="notify.py", exit_on_error=False)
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
    parser.add_argument("--lines", default="")
    parser.add_argument("--pending", action="store_true")
    parser.add_argument("--settle", choices=("delivered", "again"))
    parser.add_argument("--sender", choices=("auto", "claude", "gws", "command", "none"), default="auto")
    parser.add_argument("--claude-bin", default="claude")
    parser.add_argument("--repo-check", choices=("web", "off"), default="web")
    parser.add_argument("--send-cmd")
    parser.add_argument("--gws-bin", default="gws")
    parser.add_argument("--timeout", type=float, default=15)
    try:
        return parser.parse_args(argv)
    except argparse.ArgumentError as exc:
        raise UsageError(str(exc)) from exc


def add_optout_command(argv: list[str]) -> int:
    """`--add-optout ADDRESS TOOL|* [--subscribers PATH]`: record an unsubscribe."""
    path = DEFAULT_SUBSCRIBERS
    if len(argv) == 4 and argv[2] == "--subscribers":
        path, argv = argv[3], argv[:2]
    if len(argv) != 2:
        return fail("usage: --add-optout ADDRESS TOOL|*")
    try:
        add_optout(optout_path_for(path), argv[0], argv[1])
    except UsageError as exc:
        return fail(str(exc))
    return emit(["outcome: opted-out", f"tool: {argv[1]}"])


def main(argv: list[str] | None = None) -> int:
    if argv is None:
        argv = sys.argv[1:]
    if argv and argv[0] == "--add-optout":
        return add_optout_command(argv[1:])
    try:
        cfg = parse_args(argv)
    except UsageError as exc:
        return fail(str(exc))
    return run(cfg)


if __name__ == "__main__":
    sys.exit(main())
