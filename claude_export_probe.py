"""Count candidate human turns in one Claude export without printing chat content."""
import argparse
from datetime import date, datetime
import json
import re
from pathlib import Path
from zipfile import ZipFile, is_zipfile
from zoneinfo import ZoneInfo

from source_text import wording

NZ = ZoneInfo("Pacific/Auckland")


def read_chats(path):
    if not is_zipfile(path):
        return json.loads(path.read_bytes())
    with ZipFile(path) as archive:
        entries = [entry for entry in archive.infolist()
                   if Path(entry.filename).name == "conversations.json"]
        if len(entries) != 1 or entries[0].file_size > 256 * 1024**2:
            raise ValueError("Expected one conversations.json up to 256 MiB")
        with archive.open(entries[0]) as source:
            return json.load(source)


def scan_day(chats, day, expected=(), account=None):
    if not isinstance(chats, list) or not chats:
        raise ValueError("Expected a nonempty Claude conversation list")
    seen, active, turns = {}, set(), []
    issues = duplicates = candidates = 0
    for chat in chats:
        if account is not None:
            owner = chat.get("account") if isinstance(chat, dict) else None
            if not account or not isinstance(owner, dict) or owner.get("uuid") != account:
                raise PermissionError("Unverified Claude account")
        if not isinstance(chat, dict) or not isinstance(chat.get("chat_messages"), list):
            issues += 1
            continue
        thread = chat.get("uuid")
        if not isinstance(thread, str) or not re.fullmatch(r"[A-Za-z0-9_-]{1,128}", thread):
            issues += 1
            continue
        for message in chat["chat_messages"]:
            if not isinstance(message, dict):
                issues += 1
                continue
            if message.get("sender") == "assistant":
                continue
            mid = message.get("uuid")
            if (message.get("sender") != "human" or not isinstance(mid, str)
                    or not re.fullmatch(r"[A-Za-z0-9_-]{1,128}", mid)):
                issues += 1
                continue
            try:
                at = datetime.fromisoformat(message.get("created_at"))
                if at.tzinfo is None:
                    raise ValueError
            except (ValueError, TypeError):
                issues += 1
                continue
            key = thread, mid
            if key in seen:
                duplicates += 1
                if message != seen[key]:
                    issues += 1
                continue
            seen[key] = message
            if at.astimezone(NZ).date() == day:
                active.add(thread)
                candidates += 1
                turns.append((at, thread, mid, chat.get("name"), message))
                if message.get("truncated"):
                    issues += 1
    summary = dict(day=day.isoformat(), conversations_scanned=len(chats),
                active_chats=len(active), candidate_turns=candidates,
                expected_chats_without_turns=len(set(expected) - active),
                archive_duplicates=duplicates, archive_issues=issues,
                coverage="unverified")
    return summary, sorted(turns)


def inspect_day(chats, day, expected=()):
    return scan_day(chats, day, expected)[0]


def review_items(chats, day, account):
    if not account:
        raise PermissionError("Missing Claude account")
    summary, turns = scan_day(chats, day, account=account)
    items = []
    for at, thread, mid, name, message in turns:
        title = wording(name).get("body", "").strip() if isinstance(name, str) else ""
        blocks = message.get("content")
        text = message.get("text")
        if isinstance(blocks, list):
            parts = [b["text"] for b in blocks if isinstance(b, dict)
                     and b.get("type") == "text" and isinstance(b.get("text"), str)]
            if parts:
                text = "\n".join(parts)
        if not isinstance(text, str) or not text.strip() or len(text) > 1000000:
            summary["archive_issues"] += 1
            continue
        checked = wording(text)
        if "withheld" in checked:
            checked = {"withheld": "possible_credential"}
            summary["archive_issues"] += 1
        items.append(dict(topic=title[:240] or "Claude", source_id=thread, message_id=mid,
                          sent_at=at.isoformat(), basis="excerpt" if message.get("truncated")
                          else "conversation", **checked))
    return summary, items


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("archive", type=Path)
    parser.add_argument("day", type=date.fromisoformat)
    parser.add_argument("--expect", action="append", default=[], help="Known active chat UUID")
    args = parser.parse_args()
    result = inspect_day(read_chats(args.archive), args.day, args.expect)
    print(json.dumps(result))
    raise SystemExit(int(bool(result["archive_issues"] or result["expected_chats_without_turns"])))
