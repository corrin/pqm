#!/usr/bin/env python3
"""How long Corrin spent with each AI coding tool, from the logs they keep on his computer.

    python ai_time.py --out ai-time [--days 14]

Reads Codex (~/.codex/sessions) and Claude Code (~/.claude/projects), on Windows and inside WSL.
Writes one file per day and computer, ai-time/YYYY-MM-DD.<computer>.csv: day,tool,session,folder,first,last,messages,minutes,topic
Safe to run again: each day's file is rewritten from the logs, so a day the laptop slept through is
picked up next time.

Only messages he typed count, never the hours an agent works alone. All tools are put on one timeline.
From one message to the next is time on the first one's session, if the gap is at most GAP minutes; a
longer gap means he walked away, and that message gets TAIL minutes. So two agents running side by side
never count twice, and the day's total can't be more than the clock.

Nothing he wrote leaves the computer except `topic`: the first few words of a session, with anything that
looks like a key, address or path removed. It is there for sessions whose folder doesn't name the project.
"""
from __future__ import annotations

import argparse
import csv
import io
import json
import platform
import re
import subprocess
import sys
from collections import defaultdict
from datetime import datetime, timedelta, timezone
from pathlib import Path

GAP, TAIL = 15, 5
COLS = ["day", "tool", "session", "folder", "first", "last", "messages", "minutes", "topic"]


def when(s: str) -> datetime:
    return datetime.fromisoformat(s.replace("Z", "+00:00"))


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
        if not isinstance(c, str) or re.match(r"\s*<(task-notification|system-reminder|local-command|command-)|This session is being continued", c):
            continue
        yield when(o["timestamp"]), o.get("sessionId") or p.stem, o.get("cwd") or "", c


def homes() -> list[Path]:
    out = [Path.home()]
    if sys.platform == "win32":
        try:
            raw = subprocess.run(["wsl.exe", "-l", "-q"], capture_output=True, timeout=60).stdout
            for distro in raw.decode("utf-16-le", "ignore").split():
                base = Path(rf"\\wsl.localhost\{distro}")
                out += [x for x in [base / "root", *(base / "home").glob("*")] if x.exists()]
        except (OSError, subprocess.SubprocessError) as e:
            print(f"couldn't look inside WSL: {e}", file=sys.stderr)
    return out


def topic(text: str) -> str:
    words = [w for w in text.split()[:40] if len(w) <= 20 and not re.search(r"[@\\/=:{}]|\d{4}", w)]
    return " ".join(words[:10])


def timesheet(messages, tz=None):
    """messages: (time, tool, session, folder, text). Returns rows, one per session per day."""
    seen, msgs = set(), []
    for m in sorted(messages, key=lambda m: m[0]):
        if (m[0], m[4]) not in seen:  # a resumed session repeats its earlier lines
            seen.add((m[0], m[4]))
            msgs.append(m)
    got = defaultdict(lambda: [0.0, []])
    for m, nxt in zip(msgs, msgs[1:] + [None]):
        gap = (nxt[0] - m[0]).total_seconds() / 60 if nxt else GAP + 1
        k = (m[0].astimezone(tz).date(), m[1], m[2], m[3])
        got[k][0] += gap if gap <= GAP else TAIL
        got[k][1].append(m)
    rows = []
    for (day, tool, session, folder), (minutes, ms) in sorted(got.items(), key=lambda x: x[1][1][0][0]):
        rows.append(dict(zip(COLS, [day.isoformat(), tool, session, folder, *(f"{x[0].astimezone(tz):%H:%M}" for x in (ms[0], ms[-1])),
                                    len(ms), max(1, round(minutes)), topic(ms[0][4])])))
    return rows


def collect(roots, since: datetime):
    for h in roots:
        for tool, sub, read in (("codex", ".codex/sessions", codex), ("claude-code", ".claude/projects", claude_code)):
            for p in (h / sub).rglob("*.jsonl*"):
                try:
                    if datetime.fromtimestamp(p.stat().st_mtime, timezone.utc) >= since:
                        yield from ((t, tool, s, f, x) for t, s, f, x in read(p) if t >= since)
                except OSError as e:
                    print(f"skipped {p}: {e}", file=sys.stderr)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", required=True)
    ap.add_argument("--days", type=int, default=14)
    ap.add_argument("--computer", help="name for this computer in the file names; its own name by default")
    ap.add_argument("--home", action="append", help="look here instead of the usual home folders")
    a = ap.parse_args()
    start = datetime.now().astimezone().replace(hour=0, minute=0, second=0, microsecond=0) - timedelta(days=a.days)
    by_day = defaultdict(list)
    for r in timesheet(collect([Path(h) for h in a.home] if a.home else homes(), start)):
        by_day[r["day"]].append(r)
    host = re.sub(r"[^a-z0-9-]+", "-", (a.computer or platform.node()).lower()).strip("-") or "unknown"
    out = Path(a.out)
    out.mkdir(parents=True, exist_ok=True)
    for day, rows in sorted(by_day.items()):
        with open(out / f"{day}.{host}.csv", "w", newline="", encoding="utf-8") as f:
            w = csv.DictWriter(f, COLS, lineterminator="\n")
            w.writeheader()
            w.writerows(rows)
        print(day, f"{sum(r['minutes'] for r in rows)} min in {len(rows)} sessions")


if __name__ == "__main__":
    main()
