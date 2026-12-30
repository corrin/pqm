"""Inspect a private ChatGPT JSON export locally. Print only counts."""
import argparse
from collections import Counter
from datetime import date, datetime, timezone
import json
from pathlib import Path
import re
from zipfile import ZipFile, is_zipfile
from zoneinfo import ZoneInfo

NZ = ZoneInfo("Pacific/Auckland")


def conversations(path):
    def unpack(data):
        for item in data if isinstance(data,list) else [data]:
            yield item.get("raw",item)

    if not is_zipfile(path):
        yield from unpack(json.loads(path.read_bytes()))
        return
    with ZipFile(path) as archive:
        files = [f for f in archive.infolist() if re.fullmatch(
            r"conversations(?:-\d+)?\.json",Path(f.filename).name)]
        if not files:
            raise ValueError("Missing conversation JSON")
        for entry in files:
            with archive.open(entry) as stream:
                yield from unpack(json.load(stream))


def branch(chat):
    nodes = chat["mapping"]
    cursor = chat["current_node"]
    if not cursor:
        raise ValueError("No selected branch")
    seen = set()
    messages = []
    while cursor is not None:
        if cursor in seen:
            raise ValueError("Cycle")
        seen.add(cursor)
        node = nodes[cursor]
        message = node.get("message")
        if message and message["author"]["role"] in ("user","assistant"):
            if not (message.get("metadata") or {}).get("is_visually_hidden_from_conversation"):
                if message.get("recipient","all") == "all":
                    messages.append(message)
        cursor = node["parent"]
    return list(reversed(messages))


def measure(chats, day):
    counts = Counter()
    seen = set()
    for chat in chats:
        counts["chats"] += 1
        try:
            cid = chat.get("conversation_id") or chat["id"]
            if not cid:
                raise ValueError("No conversation ID")
            messages = branch(chat)
        except (KeyError,TypeError,ValueError,AttributeError):
            counts["invalid_chats"] += 1
            continue
        pending = False
        for msg in messages:
            role = msg["author"]["role"]
            if role == "user":
                pending = False
            try:
                key = cid,msg["id"]
                if not key[1]:
                    raise ValueError("Missing message ID")
                at = datetime.fromtimestamp(msg["create_time"],timezone.utc)
                parts = msg["content"]["parts"]
                if not isinstance(parts,list) or not any(isinstance(p,str) and p.strip() for p in parts):
                    raise ValueError("No text")
            except (KeyError,TypeError,ValueError,OverflowError,OSError):
                counts["unusable_messages"] += 1
                continue
            if key in seen:
                counts["duplicates"] += 1
                continue
            seen.add(key)
            if role == "user":
                pending = at.astimezone(NZ).date() == day
                if pending:
                    counts["candidate_turns"] += 1
            elif pending:
                counts["with_visible_reply"] += 1
                pending = False
    return dict(counts)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("archive",type=Path)
    parser.add_argument("day",type=date.fromisoformat)
    args = parser.parse_args()
    print(json.dumps(measure(conversations(args.archive),args.day)))
