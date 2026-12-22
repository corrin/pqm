"""Read source text in memory on its originating computer. Never upload these values."""
from collections import defaultdict
from datetime import datetime, UTC
from hashlib import sha256
import json
import os
from pathlib import Path

import collector
from ai_time import claude_code, codex, when


def pages(events):
    machine = (collector.ROOT / "collector-id").read_text().strip()
    root = (Path.home() / "Library/Application Support/Google/Chrome" if collector.MAC else
            Path(os.environ["LOCALAPPDATA"]) / "Google/Chrome/User Data")
    for profile, owner in collector.read(collector.ROOT / "collector.json")["profiles"].items():
        source = "chrome/" + profile
        wanted = {(e["id"][3],when(e["at"]),e["page_id"][-1]): e for e in events
                  if e["event"] == "visit" and e["id"][1:3] == [machine,source]}
        if not wanted:
            continue
        for row, title in collector.visits(root/profile/"History", datetime.now(UTC), owner, local_review=True):
            key = row[0],when(row[1]),row[2]
            if key in wanted and title:
                yield wanted[key],title


def prompts(events, home, computer, index):
    wanted = defaultdict(dict)
    for e in events:
        if e["event"] == "prompt" and e.get("computer") == computer:
            tool, host, session = e["conversation_id"]
            if host != computer or tool != e["app"]:
                raise ValueError("Inconsistent conversation identity")
            wanted[tool,session][when(e["at"])] = e
    digests = {}
    if index.exists():
        for line in index.read_text(encoding="utf8").splitlines():
            tool,session,stamp,digest = json.loads(line)
            digests[tool,session,when(stamp)] = digest
    for (tool,session), requests in wanted.items():
        reader, roots = {"codex":(codex, [".codex/sessions",".codex/archived_sessions"]),
                         "claude-code":(claude_code, [".claude/projects"])}[tool]
        content = {}
        for root in roots:
            for path in (home/root).rglob("*.jsonl*"):
                if path.name.split(".")[0][-36:] != session:
                    continue
                for stamp,sid,_,text in reader(path):
                    if sid == session:
                        content[sha256(text.encode()).hexdigest()] = text
                        if stamp in requests and requests[stamp]["origin"] == "log":
                            yield requests[stamp],text
        for stamp,e in requests.items():
            key = digests.get((tool,session,stamp))
            if e["origin"] != "log" and key in content:
                yield e,content[key]
