"""Count candidate human turns in one Claude export without printing chat content."""
import argparse
from datetime import date, datetime
import json
from pathlib import Path
from zipfile import ZipFile, is_zipfile
from zoneinfo import ZoneInfo


NZ = ZoneInfo("Pacific/Auckland")


def read_chats(path):
    if not is_zipfile(path):
        return json.loads(path.read_bytes())
    with ZipFile(path) as archive:
        entries = [entry for entry in archive.infolist()
                   if Path(entry.filename).name == "conversations.json"]
        if len(entries) != 1:
            raise ValueError("Expected one conversations.json per archive")
        with archive.open(entries[0]) as source:
            return json.load(source)


def inspect_day(chats, day, expected=()):
    if not isinstance(chats, list) or not chats:
        raise ValueError("Expected a nonempty Claude conversation list")
    seen, active = {}, set()
    issues = duplicates = candidates = 0
    for chat in chats:
        if not isinstance(chat, dict) or not isinstance(chat.get("chat_messages"), list):
            issues += 1
            continue
        thread = chat.get("uuid")
        if not isinstance(thread, str) or not thread.strip():
            issues += 1
            continue
        for message in chat["chat_messages"]:
            if not isinstance(message, dict):
                issues += 1
                continue
            if message.get("sender") == "assistant":
                continue
            mid = message.get("uuid")
            if message.get("sender") != "human" or not isinstance(mid, str) or not mid.strip():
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
                if message.get("truncated"):
                    issues += 1
    return dict(day=day.isoformat(), conversations_scanned=len(chats),
                active_chats=len(active), candidate_turns=candidates,
                expected_chats_without_turns=len(set(expected) - active),
                archive_duplicates=duplicates, archive_issues=issues,
                coverage="unverified")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("archive", type=Path)
    parser.add_argument("day", type=date.fromisoformat)
    parser.add_argument("--expect", action="append", default=[], help="Known active chat UUID")
    args = parser.parse_args()
    result = inspect_day(read_chats(args.archive), args.day, args.expect)
    print(json.dumps(result))
    raise SystemExit(int(bool(result["archive_issues"] or result["expected_chats_without_turns"])))
