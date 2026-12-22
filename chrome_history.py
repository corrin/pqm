"""Local filtering and snapshot reads of Chrome profile history."""
import re
import shutil
import sqlite3
import tempfile
from contextlib import closing
from datetime import UTC, datetime, timedelta
from pathlib import Path
from urllib.parse import urlsplit

EPOCH = datetime(1601, 1, 1, tzinfo=UTC)
SKIP = frozenset("""
anz.co.nz asb.co.nz bnz.co.nz kiwibank.co.nz westpac.co.nz tsb.co.nz rabobank.co.nz
heartland.co.nz co-operativebank.co.nz sbsbank.co.nz wise.com paypal.com revolut.com
health.nz health.govt.nz tewhatuora.govt.nz healthpoint.co.nz managemyhealth.co.nz
health365.co.nz myindici.co.nz well.co.nz myhealthaccount.health.nz mypractice.co.nz
1password.com 1password.eu 1password.ca bitwarden.com bitwarden.eu lastpass.com
dashlane.com keepersecurity.com passwords.google.com pass.proton.me nordpass.com
""".split())
LINK = re.compile(r"(?i)(?:[a-z][a-z0-9+.-]*://|www\.|\b[\w.-]+\.[a-z]{2,}/)\S+")


def profiles(root):
    return sorted((p / "History" for p in root.iterdir() if p.is_dir() and
                   not p.is_symlink() and (p/"History").is_file()), key=str)


def site_of(url, skip):
    try:
        u = urlsplit(url)
        if u.scheme not in ("http", "https") or not u.hostname:
            return None
        name = u.hostname.rstrip(".").encode("idna").decode("ascii").lower()
    except (UnicodeError, ValueError):
        return None
    if not re.fullmatch(r"[a-z0-9.-]{1,253}", name):
        return None
    return None if any(name == d or name.endswith("."+d) for d in skip) else name


def seconds(value):
    # Chromium uses negative TimeDelta sentinels for unavailable measurements.
    return None if value is None or value < 0 else value // 1_000_000


def visits(history, start, end, extra=()):
    if not isinstance(extra, (list, tuple)) or not all(isinstance(x, str) and
            re.fullmatch(r"[a-zA-Z0-9.-]+", x) for x in extra):
        raise ValueError("skip_sites must contain bare domains")
    skip = SKIP.union(x.lower().strip(".") for x in extra)
    bounds = [(t-EPOCH)//timedelta(microseconds=1) for t in (start,end)]
    with tempfile.TemporaryDirectory() as tmp:
        copy = Path(tmp)/"History"
        shutil.copyfile(history, copy)
        wal = history.with_name("History-wal")
        if wal.exists():
            shutil.copyfile(wal, copy.with_name("History-wal"))
        with closing(sqlite3.connect(copy.as_uri()+"?mode=ro", uri=True)) as db:
            cols = {r[1] for r in db.execute("pragma table_info(visits)")}
            notes = {r[1] for r in db.execute("pragma table_info(context_annotations)")}
            duration = "nullif(v.visit_duration,0)" if "visit_duration" in cols else "null"
            origin = "v.originator_cache_guid" if "originator_cache_guid" in cols else "null"
            front, join = "null", ""
            if {"visit_id","total_foreground_duration"} <= notes:
                front = "a.total_foreground_duration"
                join = "left join context_annotations a on a.visit_id=v.id"
            query = f"""select v.visit_time,u.url,u.title,{duration},{front},{origin}
                        from visits v join urls u on u.id=v.url {join}
                        where v.visit_time>=? and v.visit_time<? order by v.visit_time"""
            for when,url,title,opened,foreground,guid in db.execute(query,bounds):
                site = site_of(url, skip)
                if site:
                    yield dict(profile=history.parent.name, site=site,
                               at=(EPOCH+timedelta(microseconds=when)).isoformat(),
                               title=LINK.sub("[link]", title) if title else None,
                               seconds_open=seconds(opened), seconds_in_front=seconds(foreground),
                               from_device=guid or None)
