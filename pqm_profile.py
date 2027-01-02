"""Read the local deployment profile and prepare private SQL and scheduled prompts."""
import json
import os
from pathlib import Path
import re
import sys
from pqm_runtime import ROOT as DATA

ROOT = Path(__file__).resolve().parent
PRIVATE = ROOT / "private"
if __name__ != "__main__" and (getattr(sys, "frozen", False) or os.environ.get("PQM_DATA_DIR")
                               or (DATA/"profile.json").is_file()):
    PRIVATE = DATA
PATH = PRIVATE / "profile.json"


def load(path):
    try:
        profile = json.loads(path.read_text(encoding="utf-8-sig"))
    except FileNotFoundError:
        return {}
    host = profile.get("neon_host", "")
    if host and not re.fullmatch(r"ep-[a-z0-9-]+(?:\.[a-z0-9-]+)+\.neon\.tech", host):
        raise ValueError("Invalid neon_host in profile.json")
    if not re.fullmatch(r"(?:[a-z0-9-]+(?:\.[a-z0-9-]+)+)?", profile.get("database_host", "")):
        raise ValueError("Invalid database_host in profile.json")
    hosts = profile.get("recorder_hosts", [])
    if not isinstance(hosts, list) or not all(isinstance(h, str) and h for h in hosts):
        raise ValueError("recorder_hosts must be a list of hostnames")
    return profile


PROFILE = load(PATH)


def render(profile):
    values = {"neon_host": profile["neon_host"]}
    for key in ("friends", "exercise", "day_job"):
        values[key] = profile["todoist"][key]
    if not values["neon_host"] or any(not re.fullmatch(r"[a-zA-Z0-9_-]+", values[k])
                                      for k in ("friends", "exercise", "day_job")):
        raise ValueError("Check neon_host and Todoist IDs")
    files = {}
    for name in ("chatlog.sql", "live.sql", "reconcile.sql"):
        template = (ROOT / name).read_text(encoding="utf8")
        files[name] = re.sub(r"{{(\w+)}}", lambda m: "'" + values[m[1]] + "'", template)
    for name in ("morning.md", "chat.md", "chat_review.md", "mail_collection.md"):
        template = (ROOT / name).read_text(encoding="utf8")
        files[name] = re.sub(r"@@(\w+)@@", lambda m: profile[m[1]], template)
    return files


if __name__ == "__main__":
    if not PATH.exists():
        sys.exit("Copy profile.example.json to private/profile.json and edit it first.")
    output = PRIVATE / "generated"
    output.mkdir(exist_ok=True)
    for name, text in render(PROFILE).items():
        (output / name).write_text(text, encoding="utf8")
