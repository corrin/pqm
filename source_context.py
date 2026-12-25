"""Recover text for existing Neon prompt IDs from an origin computer's transcript."""
from collections import defaultdict
from datetime import datetime, UTC
from zoneinfo import ZoneInfo

from ai_time import claude_code, codex
from source_text import wording


def recover(manifest, home, computer):
    nz = ZoneInfo("Pacific/Auckland")
    by_session = defaultdict(list)
    for group in manifest:
        if group["computer"] != computer:
            raise ValueError("Wrong computer")
        by_session[group["tool"],group["session"]].append(group)
    for (tool,sid),groups in by_session.items():
        reader, roots = {"codex":(codex, [".codex/sessions",".codex/archived_sessions"]),
                         "claude-code":(claude_code, [".claude/projects"])}[tool]
        files = [p for root in roots for p in (home/root).rglob("*.jsonl*") if p.name.split(".")[0][-36:]==sid]
        if len(files)!=1:
            continue
        turns = defaultdict(list)
        for stamp,session,folder,text in reader(files[0]):
            if session==sid:
                turns[stamp.astimezone(nz).date()].append((stamp,text))
        for group in groups:
            events = [(datetime.fromtimestamp(epoch,UTC),size,origin) for epoch,size,origin in group["events"]]
            native = turns[events[0][0].astimezone(nz).date()]
            # Within a native session both directions must identify a unique
            # turn. Imports carry the transcript timestamp, hooks their own clock.
            candidates = [[i for i,(stamp,text) in enumerate(native)
                           if size==len(text) and (stamp==at if origin=="log" else abs((stamp-at).total_seconds())<1)]
                          for at,size,origin in events]
            used = [i for group_matches in candidates for i in group_matches]
            for matches,(at,size,origin) in zip(candidates,events,strict=True):
                if len(matches)!=1 or used.count(matches[0])!=1:
                    continue
                _,text = native[matches[0]]
                yield dict(tool=tool,session=sid,folder=group["folder"],at=at.isoformat(),
                           chars=size,origin=origin,**wording(text))
