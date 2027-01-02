#!/usr/bin/env python3
"""Record coding prompts and optional final replies in Neon.

    python chatlog.py install     ask for the key, add the hooks, send what the logs on this machine already hold
    python chatlog.py status      what's set up, what's waiting, and whether Neon answers
    python chatlog.py catch-up    send messages from the last two days that the hooks missed
    python chatlog.py uninstall   take the hooks out again
    python chatlog.py enable-outcomes    also capture final replies from Stop hooks
    python chatlog.py disable-outcomes   remove the Stop hooks
    python chatlog.py preview-outcomes   count replies locally for the preceding 14 days
    python chatlog.py backfill-outcomes  upload the 14 days before activation
    python chatlog.py enable-brief       show unfinished AI jobs in the day's first Claude Code session
    python chatlog.py disable-brief      stop showing them

The hook appends one line to a file and returns at once. The first line starts a background process that
waits WAIT seconds and sends everything collected in one go, so Neon isn't woken for every message. If the
machine is offline the lines stay on disk and go with the next send. A hook must never get in his way: only
the daily brief prints anything, and any failure goes to ~/.chatlog-data/errors.log.

Codex and Claude Code stop a hook that takes over 10 seconds, which happens on a busy machine, and its message
is never written down. So once an hour the sender also reads the last two days of logs. Neon skips what it has.
"""
from __future__ import annotations

import getpass
from source_text import reply_wording, wording
import json
import os
import platform
import re
import shlex
import shutil
import subprocess
import sys
import time
import traceback
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime, timedelta, timezone
from pathlib import Path

WAIT = 60
BATCH = 500
HOME = Path.home()
DATA = Path(os.environ.get("CHATLOG_DATA") or HOME / ".chatlog-data")
SPOOL, CONFIG, LOCK = DATA / "spool.jsonl", DATA / "config.json", DATA / "sender.lock"
ME = Path(__file__).resolve()
MARKER = re.compile(r"\s*(?:<(task-notification|system-reminder|local-command|command|teammate-message)|This session is being continued)")


def config() -> dict:
    return json.loads(CONFIG.read_text(encoding="utf-8")) if CONFIG.exists() else {}


def save_config(c: dict):
    DATA.mkdir(mode=0o700, parents=True, exist_ok=True)
    tmp = CONFIG.with_suffix(".tmp")
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w", encoding="utf-8") as f:
        json.dump(c, f, indent=1)
    os.replace(tmp, CONFIG)


# ---------------------------------------------------------------- the hook

def origin(tool: str, event: dict) -> str:
    """What the tool itself says about where the message came from. Whether that counts as him is the reader's call."""
    if tool == "claude-code":
        out = os.environ.get("CLAUDE_CODE_ENTRYPOINT") or "unknown"
    else:
        try:  # the first line of a Codex log says what started the session
            with open(event["transcript_path"], encoding="utf-8", errors="replace") as f:
                source = json.loads(f.readline())["payload"].get("source")
            out = next(iter(source), "unknown") if isinstance(source, dict) else str(source or "unknown")
        except (KeyError, TypeError, ValueError, OSError):
            out = "unknown"
    marker = MARKER.match(event.get("prompt") or "")
    return f"{out}:{marker[1] or 'continued'}" if marker else out


def outcome(tool, session, at, answer_id, text, source):
    if not isinstance(text, str) or not text.strip():
        return None
    return dict(tool=tool, session=session, at=at, answer_id=answer_id, origin=source, **reply_wording(text))


def hook(tool: str):
    event = json.loads(sys.stdin.buffer.read().decode("utf-8", "replace"))
    if event.get("hook_event_name") == "SessionStart":
        from job_brief import brief
        if out := brief(event):
            print(out)
        return
    if event.get("hook_event_name") == "Stop":
        if event.get("agent_id") or origin(tool, event) == "subagent" or not config().get("outcomes_since"):
            return
        at = datetime.now(timezone.utc).isoformat()
        row = outcome(tool, event["session_id"], at, event.get("turn_id") or at,
                      event.get("last_assistant_message"), "stop")
        if not row:
            return
    else:
        text = event["prompt"]
        fields = wording(text) if config().get("prompt_text", True) else {}
        row = {"tool": tool, "session": event["session_id"], "folder": event.get("cwd") or "",
               "at": datetime.now(timezone.utc).isoformat(timespec="milliseconds"),
               "origin": origin(tool, event), "chars": len(text), **fields}
    DATA.mkdir(mode=0o700, parents=True, exist_ok=True)
    with open(SPOOL, "a", encoding="utf-8") as f:
        f.write(json.dumps(row) + "\n")
    if take_lock():
        start_sender()


# ---------------------------------------------------------------- sending

def take_lock() -> bool:
    """One sender at a time. A lock older than a sender lives was left by a crash or a shutdown."""
    try:
        if time.time() - LOCK.stat().st_mtime > WAIT + 300:
            LOCK.unlink(missing_ok=True)
    except FileNotFoundError:
        pass
    try:
        os.close(os.open(LOCK, os.O_CREAT | os.O_EXCL | os.O_WRONLY))
        return True
    except (FileExistsError, PermissionError):
        return False


def start_sender():
    args = [sys.executable, str(ME), "send-later"]
    quiet = dict(stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, cwd=HOME)
    if sys.platform != "win32":
        subprocess.Popen(args, start_new_session=True, **quiet)
        return
    flags = 0x08000000 | 0x00000200  # no window, own process group
    try:
        subprocess.Popen(args, creationflags=flags | 0x01000000, **quiet)  # outlive the tool that called the hook
    except OSError:
        subprocess.Popen(args, creationflags=flags, **quiet)


def ask(key: str, query: str, params: list, timeout=60) -> dict:
    """One query over Neon's SQL-over-HTTP endpoint, so no database driver is needed. It returns one column, r."""
    host = urllib.parse.urlsplit(key).hostname
    url = os.environ.get("CHATLOG_URL") or f"https://api.{host.split('.', 1)[1]}/sql"
    req = urllib.request.Request(url, json.dumps({"query": query, "params": params}).encode(),
                                 {"Content-Type": "application/json", "Neon-Connection-String": key})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            r = json.load(resp)["rows"][0]["r"]
    except urllib.error.HTTPError as e:
        raise RuntimeError(f"Neon HTTP {e.code}") from None
    return json.loads(r) if isinstance(r, str) else r


def call_neon(key: str, computer: str, rows: list[dict], *, outcomes=False) -> dict:
    function = "record_outcomes" if outcomes else "record"
    return ask(key, f"select ai_chats.{function}($1, $2::jsonb) as r", [computer, json.dumps(rows)])


def send(rows: list[dict]) -> int:
    c, added = config(), 0
    replies = [r for r in rows if "answer_id" in r]
    rows = [r for r in rows if "answer_id" not in r]
    for i in range(0, len(rows), BATCH):
        fields = ("tool","session","folder","at","origin","chars","body","withheld")
        batch = [{k:row[k] for k in fields if k in row} for row in rows[i:i+BATCH]]
        r = call_neon(c["key"], c["computer"], batch)
        added += r["added"]
    for i in range(0, len(replies), 20):
        added += call_neon(c["key"], c["computer"], replies[i:i+20], outcomes=True)["added"]
    return added


def flush() -> int:
    if SPOOL.exists():
        os.replace(SPOOL, DATA / f"sending-{time.time_ns()}.jsonl")
        time.sleep(0.5)  # a hook that had the file open finishes its line
    added = 0
    for p in sorted(DATA.glob("sending-*.jsonl")):  # includes any left by a failed send
        rows = []
        for line in p.read_text(encoding="utf-8").splitlines():
            try:
                rows.append(json.loads(line))
            except ValueError:
                pass  # cut short by a power loss
        added += send(rows)
        p.unlink(missing_ok=True)
    return added


def send_later():
    try:
        time.sleep(WAIT)
    finally:
        LOCK.unlink(missing_ok=True)  # before the flush, so a message sent meanwhile starts its own sender
    flush()
    done = DATA / "caught-up"
    if not done.exists() or time.time() - done.stat().st_mtime > 3600:
        catch_up()
        done.touch()


def catch_up() -> int:
    now = datetime.now(timezone.utc)
    since = max(now - timedelta(days=2), datetime.fromisoformat(config()["installed"]))
    # The hook's own copy of a newer message may still be waiting to go.
    if added := send(logged(since, now - timedelta(minutes=10))):
        note(f"{added} messages the hooks missed were recovered from the logs\n")
    return added


def note(text):
    log = DATA / "errors.log"
    old = log.read_text(encoding="utf-8")[-20000:] if log.exists() else ""
    log.write_text(f"{old}{datetime.now():%F %T}\n{text}", encoding="utf-8")


# ---------------------------------------------------------------- set-up

def codex_command(python: str, script: str, windows: bool) -> str:
    """Codex takes one command line, which Windows runs in PowerShell. There a quoted path on its own is just
    a string, so it needs `&` in front. Without spaces, no quotes: that works in any shell."""
    if windows:
        if " " not in python + script:
            return f"{python} {script} hook codex"
        q = lambda p: "'" + p.replace("'", "''") + "'"
        return f"& {q(python)} {q(script)} hook codex"
    return f"{shlex.quote(python)} {shlex.quote(script)} hook codex"


def hook_files() -> list[tuple[str, Path, dict]]:
    out = []
    claude = Path(os.environ.get("CLAUDE_CONFIG_DIR") or HOME / ".claude")
    codex = Path(os.environ.get("CODEX_HOME") or HOME / ".codex")
    if claude.exists():
        out.append(("claude-code", claude / "settings.json",
                    {"type": "command", "command": sys.executable, "args": [str(ME), "hook", "claude-code"], "timeout": 10}))
    if codex.exists():
        cmd = codex_command(sys.executable, str(ME), sys.platform == "win32")
        out.append(("codex", codex / "hooks.json", {"type": "command", "command": cmd, "timeout": 10}))
    return out


def set_hooks(add: bool, event="UserPromptSubmit"):
    for tool, path, entry in hook_files():
        if event == "SessionStart" and tool != "claude-code":
            continue
        s = json.loads(path.read_text(encoding="utf-8") or "{}") if path.exists() else {}
        before = json.dumps(s)
        if not add and event not in s.get("hooks", {}):
            continue
        groups = s.setdefault("hooks", {}).setdefault(event, [])
        for g in groups:
            g["hooks"] = [h for h in g.get("hooks", []) if "chatlog.py" not in json.dumps(h)]
        groups[:] = [g for g in groups if g["hooks"]] + ([{"hooks": [entry]}] if add else [])
        if not groups:
            del s["hooks"][event]
        if json.dumps(s) != before:
            if path.exists():
                shutil.copy2(path, path.with_name(path.name + ".before-chatlog"))
            path.write_text(json.dumps(s, indent=2) + "\n", encoding="utf-8")
        print(f"{tool}: {event} {'in' if add else 'removed from'} {path}")


def set_outcomes(enable):
    c = config()
    if enable:
        if not c.get("installed"):
            sys.exit("Install prompt logging first.")
        call_neon(c["key"], c["computer"], [], outcomes=True)
        c.setdefault("outcomes_since", datetime.now(timezone.utc).isoformat())
    else:
        c.pop("outcomes_since", None)
    if c:
        save_config(c)
    set_hooks(enable, "Stop")


def set_brief(enable):
    c = config()
    if enable:
        if not c.get("installed"):
            sys.exit("Install prompt logging first.")
        ask(c["key"], "select has_function_privilege('ai_chats.job_brief(text)', 'execute') as r", [])
    set_hooks(enable, "SessionStart")


def uninstall():
    set_brief(False)
    set_outcomes(False)
    set_hooks(False)


def computer_name() -> str:
    name = platform.node().split(".")[0].lower() or "unknown"
    return name + "-wsl" if "microsoft" in platform.release().lower() else name


def logged(since: datetime, before: datetime) -> list[dict]:
    from ai_time import collect
    include_text = config().get("prompt_text", True)
    return [{"tool": tool, "session": s, "folder": folder, "at": t.isoformat(), "origin": "log", "chars": len(text),
             **(wording(text) if include_text else {})}
            for t, tool, s, folder, text in collect([HOME], since) if t < before]


def backfill(before: datetime) -> int:
    return send(logged(datetime.fromisoformat("2026-12-15T00:00:00+13:00"), before))


def reply_history(before):
    from ai_time import final_replies
    since = before - timedelta(days=14)
    codex = Path(os.environ.get("CODEX_HOME") or HOME / ".codex")
    claude = Path(os.environ.get("CLAUDE_CONFIG_DIR") or HOME / ".claude")
    for tool, root in (("codex", codex/"sessions"), ("codex", codex/"archived_sessions"),
                       ("claude-code", claude/"projects")):
        for path in root.rglob("*.jsonl*"):
            if "subagents" in path.parts or path.stat().st_mtime < since.timestamp():
                continue
            for at, session, key, text in final_replies(path, tool):
                if since <= at < before:
                    yield outcome(tool, session, at.isoformat(), key, text, "log")


def backfill_outcomes(upload=False):
    from collections import Counter
    from itertools import islice
    cutoff = config().get("outcomes_since")
    if upload and not cutoff:
        sys.exit("Enable outcome logging before uploading history.")
    before = datetime.fromisoformat(cutoff) if cutoff else datetime.now(timezone.utc)
    rows = reply_history(before)
    counts = Counter()
    added = 0
    while batch := list(islice(rows, 100)):
        for row in batch:
            status = row.get("withheld", "readable")
            if "[possible credential omitted]" in row.get("body", ""):
                status = "filtered"
            counts[row["tool"], status] += 1
        if upload:
            added += send(batch)
    print("14 days ending", before.isoformat(), "added" if upload else "preview", added)
    for (tool, disposition), n in sorted(counts.items()):
        print(tool, disposition, n)


def install():
    c = config()
    if not c.get("key"):
        c["key"] = (os.environ.get("CHATLOG_KEY") or getpass.getpass("Paste the key (it won't show): ")).strip()
    if not c["key"].startswith("postgres"):
        sys.exit("That isn't the key: it starts with postgresql://")
    c.setdefault("computer", computer_name())
    call_neon(c["key"], c["computer"], [])  # stop here if the key or the network is wrong
    c.setdefault("installed", datetime.now(timezone.utc).isoformat())
    save_config(c)
    print(f"Neon answers. This machine is {c['computer']!r}.")
    if not hook_files():
        sys.exit("Neither ~/.claude nor ~/.codex exists for this user, so there is nothing to hook.")
    set_hooks(True)
    print("Reading old sessions, which can take a few minutes...")
    print(f"{backfill(datetime.fromisoformat(c['installed']))} earlier messages added.")
    if any(tool == "codex" for tool, *_ in hook_files()):
        print("\nLast step: start codex, type /hooks and trust the new hook. Codex ignores it until you do.")


def status():
    c = config()
    if not c:
        sys.exit("Not installed for this user.")
    for tool, path, _ in hook_files():
        hooks = json.loads(path.read_text(encoding="utf-8")).get("hooks", {}) if path.exists() else {}
        for name in ("UserPromptSubmit", "Stop", "SessionStart"):
            configured = "chatlog.py" in json.dumps(hooks.get(name, []))
            print(f"{tool} {name}: {'configured' if configured else 'absent'}")
    waiting = sum(len(p.read_text(encoding="utf-8").splitlines()) for p in [*DATA.glob("sending-*.jsonl"), *DATA.glob("spool.jsonl")])
    print(f"{waiting} waiting to be sent, {flush()} added to Neon just now as {c['computer']!r}")
    log = DATA / "errors.log"
    if log.exists():
        print("Last errors:\n" + log.read_text(encoding="utf-8")[-800:])


def main():
    cmd = sys.argv[1] if len(sys.argv) > 1 else ""
    if cmd in ("hook", "send-later"):
        try:
            hook(sys.argv[2]) if cmd == "hook" else send_later()
        except Exception:
            try:
                note(traceback.format_exc())
            except OSError:
                pass
        return
    commands = {"install": install, "status": status, "uninstall": uninstall,
                "catch-up": lambda: print(f"{catch_up()} missed messages added."),
                "preview-outcomes": backfill_outcomes, "backfill-outcomes": lambda: backfill_outcomes(True),
                "enable-outcomes": lambda: set_outcomes(True), "disable-outcomes": lambda: set_outcomes(False),
                "enable-brief": lambda: set_brief(True), "disable-brief": lambda: set_brief(False)}
    if cmd not in commands:
        sys.exit(__doc__)
    commands[cmd]()


if __name__ == "__main__":
    main()
