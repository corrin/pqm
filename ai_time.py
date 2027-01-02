"""Read the messages the user typed from the logs Codex (~/.codex/sessions) and Claude Code (~/.claude/projects)
keep on a computer. `chatlog.py` uses it for what happened before the hooks and for what they missed."""
from __future__ import annotations

import io
import json
import re
import sys
from datetime import datetime, timezone
from pathlib import Path


def when(s: str) -> datetime:
    return datetime.fromisoformat(s.replace("Z", "+00:00"))


def last_entry(p: Path) -> datetime:
    """When a log last gained an entry. Windows can show a day-old modified date on a log Codex still has open, so
    this reads the end of the file. A compressed log is finished, and its own date is right."""
    if p.suffix != ".zst":
        with open(p, "rb") as f:
            f.seek(max(0, p.stat().st_size - 1_000_000))
            found = re.findall(rb'[{,]\s*"timestamp":\s*"([^"\\]+)"', f.read())
        if found:
            return max(when(s.decode()) for s in found)
        if p.stat().st_size > 1_000_000:
            return datetime.now(timezone.utc)  # one huge last entry: read the file to find out
    return datetime.fromtimestamp(p.stat().st_mtime, timezone.utc)


def lines(p: Path):
    if p.suffix == ".zst":
        try:
            from compression import zstd  # Python 3.14
            text = zstd.decompress(p.read_bytes()).decode("utf-8", "replace")
        except ImportError:
            try:
                import zstandard
                text = zstandard.ZstdDecompressor().stream_reader(io.BytesIO(p.read_bytes())).read().decode("utf-8", "replace")
            except ImportError:
                print(f"skipped (needs Python 3.14 or `pip install zstandard`): {p}", file=sys.stderr)
                return
        yield from text.splitlines()
    else:
        with open(p, encoding="utf-8", errors="replace") as f:
            yield from f


def records(p: Path):
    for line in lines(p):
        try:
            o = json.loads(line)
        except ValueError:
            continue  # half-written last line of a live session
        if isinstance(o, dict):
            yield o


def codex(p: Path):
    """(time, session, folder, text) for each message typed into a Codex session."""
    folder = ""
    for o in records(p):
        d = o.get("payload")
        if not isinstance(d, dict):
            continue
        if o.get("type") == "session_meta":
            if isinstance(d.get("source"), dict):
                return  # a sub-agent: its "user" is another agent
            folder = folder or d.get("cwd") or ""
        item = d.get("item") or {}
        # imported or forked history has no client_id: it was typed somewhere else, at another time
        if d.get("type") == "item_completed" and item.get("type") == "UserMessage" and item.get("client_id"):
            text = " ".join(c.get("text", "") for c in item.get("content") or [] if isinstance(c, dict))
            yield when(o["timestamp"]), p.name.split(".")[0][-36:], folder, text


def claude_code(p: Path):
    for o in records(p):
        if o.get("type") != "user" or o.get("isSidechain") or o.get("isMeta") or not o.get("timestamp"):
            continue
        c = (o.get("message") or {}).get("content")
        if isinstance(c, list):
            if any(isinstance(x, dict) and x.get("type") == "tool_result" for x in c):
                continue
            c = " ".join(x.get("text", "") for x in c if isinstance(x, dict))
        if not isinstance(c, str) or re.match(r"\s*<(task-notification|system-reminder|local-command|command-|bash-)|This session is being continued|\[Request interrupted by user", c):
            continue
        yield when(o["timestamp"]), o.get("sessionId") or p.stem, o.get("cwd") or "", c


def final_replies(path: Path, tool: str):
    """Yield native turn identities, UTC-aware timestamps and text without tool payloads."""
    session = path.name.split(".")[0][-36:]
    local_turn = False
    for row in records(path):
        if tool == "codex":
            payload = row.get("payload")
            if not isinstance(payload, dict):
                continue
            if row.get("type") == "session_meta":
                if isinstance(payload.get("source"), dict):
                    return
                session = payload.get("id") or session
            if row.get("type") != "event_msg":
                continue
            item = payload.get("item") or {}
            if payload.get("type") == "item_completed" and item.get("type") == "UserMessage":
                local_turn = bool(item.get("client_id"))
            if payload.get("type") != "task_complete" or not local_turn:
                continue
            local_turn = False
            key, text = payload.get("turn_id"), payload.get("last_agent_message")
        else:
            if row.get("type") != "assistant" or row.get("isSidechain") or row.get("isMeta"):
                continue
            msg = row.get("message") or {}
            if msg.get("stop_reason") != "end_turn":
                continue
            session = row.get("sessionId") or path.stem
            key = row.get("uuid") or msg.get("id")
            text = "\n".join(x["text"] for x in msg.get("content") or []
                             if isinstance(x, dict) and x.get("type") == "text" and x.get("text"))
        if key and isinstance(text, str) and text.strip() and row.get("timestamp"):
            yield when(row["timestamp"]), session, key, text


def collect(roots, since: datetime):
    for h in roots:
        for tool, sub, read in (("codex", ".codex/sessions", codex), ("claude-code", ".claude/projects", claude_code)):
            for p in (h / sub).rglob("*.jsonl*"):
                try:
                    if last_entry(p) >= since:
                        yield from ((t, tool, s, f, x) for t, s, f, x in read(p) if t >= since)
                except OSError as e:
                    print(f"skipped {p}: {e}", file=sys.stderr)
