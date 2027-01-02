"""Read only enrolled sources. A successful scan acknowledges the complete window."""
from chrome_devices import devices, local_origins, origin_id
import json
import os
import shutil
import re
import sqlite3
import sys
import tempfile
import time
from contextlib import closing
from datetime import UTC, datetime, timedelta
from itertools import batched
from pathlib import Path
from urllib.parse import urlsplit
from uuid import uuid4

import httpx
from database import answer, request
from source_text import wording
from pqm_profile import PROFILE
from pqm_runtime import ROOT, config as collector_config, log_failure, save_private

MAC = sys.platform == 'darwin'
START = datetime.fromisoformat('2026-12-15T00:00:00+13:00')
CHROME = datetime(1601, 1, 1, tzinfo=UTC)
APPLE = datetime(2001, 1, 1, tzinfo=UTC)


def read(path):
    return json.loads(path.read_text(encoding='utf-8-sig'))


def machine_id():
    path = ROOT / 'collector-id'
    if not path.exists():
        with path.open('x') as f:
            f.write(str(uuid4()))
    return path.read_text().strip()


def enrolled(key):
    """The key, if it is for this deployment's own database. A wrong config.json must not send private data elsewhere."""
    url = urlsplit(key)
    if url.scheme == 'https':
        known = url.hostname == PROFILE.get('database_host')
    else:
        known = (url.hostname, url.username, url.path) == (PROFILE.get('neon_host'), 'chat_writer', '/neondb')
    if not known:
        raise ValueError('Unexpected destination')
    return key


def call(client, key, function, args):
    url, headers, body = request(key, function, args)
    response = client.post(url, headers=headers, json=body)
    response.raise_for_status()
    return answer(key, response.content)


class Writer:
    def __init__(self, client):
        config = collector_config()
        self.client = client
        self.machine = machine_id()
        self.computer = config['computer']
        self.key = enrolled(config['key'])

    def send(self, source, label, kind, data):
        return call(self.client, self.key, 'collector.submit',
                    dict(m=self.machine, c=self.computer, s=source, l=label, kind=kind, p=data))

    def scan(self, source, label, kind, rows, start, end):
        count = 0
        error = None
        try:
            for batch in batched(rows, 500):
                self.send(source, label, kind, batch)
                count += len(batch)
        except Exception as exc:
            error = log_failure(source,exc)
            raise
        finally:
            print(label, count, error or 'ok', flush=True)
            self.send(source, label, 'scan', [start.isoformat(), end.isoformat(), count, error])


def snapshot(path, query, args=()):
    with tempfile.TemporaryDirectory() as d:
        copy = Path(d) / 'history'
        for ext in ('', '-wal'):
            src = Path(str(path) + ext)
            if not ext or src.exists():
                shutil.copyfile(src, str(copy) + ext)
        with closing(sqlite3.connect(copy)) as db:
            yield from db.execute(query, args)


def micros(t):
    return (t - CHROME) // timedelta(microseconds=1)


CHAT_PATHS = {
    "chatgpt.com": ("chatgpt", r"/(?:g/g-[a-zA-Z0-9_-]+/)?c/"),
    "claude.ai": ("claude", r"/chat/"),
}


def conversation(url):
    if url.scheme != "https" or url.netloc not in CHAT_PATHS:
        return None
    tool,prefix = CHAT_PATHS[url.netloc]
    match = re.fullmatch(prefix+r"([0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12})/?",url.path)
    if match:
        return [tool,match[1]]
    return None


def check_owner(path, owner):
    info = read(path.parent.parent/'Local State')['profile']['info_cache'][path.parent.name]
    if not owner or info.get('gaia_id') != owner:
        raise PermissionError('profile owner mismatch')


def register_chrome(writer, path, owner, monitor):
    check_owner(path, owner)
    local = local_origins(path.parent)
    clients = devices(path.parent) if monitor else {}
    # A Postgres array literal is the one form both destinations accept for text[].
    call(writer.client, writer.key, 'collector.register_chrome',
         dict(m=writer.machine, s='chrome/'+path.parent.name, local_ids='{'+','.join(local)+'}', devices=clients))


def scan_chrome(writer, path, end, owner, monitor):
    profile = path.parent.name
    checkpoint = ROOT / ('chrome-' + origin_id(profile) + '.json')
    identity = [writer.machine, origin_id(owner or ''), monitor, path.stat().st_ino if path.exists() else None]
    state = read(checkpoint) if checkpoint.exists() else {}
    start = START
    if state.get('identity') == identity:
        last = datetime.fromisoformat(state['until'])
        start = max(START, min(last, end - timedelta(hours=48)))
    else:
        state = dict(identity=identity, last_id=0)
    rows = visits(path, end, owner, monitor_only=monitor, start=start, state=state)
    writer.scan('chrome/'+profile, 'Chrome '+profile, 'screen', rows, start, end)
    state['until'] = end.isoformat()
    save_private(checkpoint, state)


def visits(path, end, owner, *, monitor_only=False, start=START, state=None):
    check_owner(path, owner)
    query = """select v.id, v.visit_time, u.id, u.url, v.visit_duration,
               a.total_foreground_duration, v.originator_cache_guid, v.originator_visit_id, u.title,
               (select json_group_array(distinct term) from keyword_search_terms where url_id=u.id)
               from visits v join urls u on u.id=v.url
               left join context_annotations a on a.visit_id=v.id
               where (v.visit_time>=? and v.visit_time<?)
                  or (v.id>? and v.visit_time>=? and v.visit_time<?)"""
    # A synced visit can arrive today with an original timestamp days earlier.
    last_id = state['last_id'] if state is not None else None
    args = (micros(start), micros(end), last_id, micros(START), micros(start))
    for key, when, uid, url, opened, front, origin, original_id, title, terms in snapshot(path, query, args):
        if state is not None:
            state['last_id'] = max(state['last_id'], key)
        if bool(origin) != monitor_only:
            continue
        if origin:
            device = origin_id(origin)
            key = f"sync:{device}:{original_id or 'unknown-'+str(key)}"
        try:
            u = urlsplit(url)
            host = u.hostname
        except ValueError:
            continue
        if u.scheme not in ('http', 'https') or not host or u.username is not None:
            continue
        # Random subdomains and query strings can be bearer links.
        parts = host.split('.')
        suffix = '.'.join(parts[-2:])
        site = '.'.join(parts[-3:]) if suffix in ('co.nz','org.nz','govt.nz','co.uk','com.au') else suffix
        if len(parts)<2 or any(len(x)>24 or not x.replace('-','').isalnum() for x in site.split('.')):
            continue
        at = CHROME + timedelta(microseconds=when)
        row = [str(key), at.isoformat(), 'chrome:' + str(uid), site, None, opened, front]
        chat = conversation(u)
        row.extend(chat if chat else [None,None])
        content = wording(title)
        searches = [wording(term) for term in json.loads(terms)]
        withheld = content.get("withheld")
        if any("withheld" in term for term in searches):
            withheld = "search_term" if not withheld else "title_and_search_term"
        row.extend([content.get("body"),withheld,[term["body"] for term in searches if "body" in term]])
        yield row


def apps(end):
    db = Path.home() / 'Library/Application Support/Knowledge/knowledgeC.db'
    query = """select zuuid,zstartdate,zenddate,zvaluestring from zobject
               where zstreamname='/app/usage' and zsource is null and zstartdate>=? and zstartdate<?"""
    names = {'com.apple.MobileSMS':'Messages','com.apple.mail':'Mail','com.apple.finder':'Finder',
             'com.hindsightlabs.paprika.mac.v3':'Paprika','com.google.Chrome':'Chrome',
             'org.whispersystems.signal-desktop':'Signal','com.apple.systempreferences':'System Settings'}
    with closing(sqlite3.connect(db.as_uri()+'?mode=ro', uri=True)) as c:
        for key, a, b, bundle in c.execute(query, ((START-APPLE).total_seconds(),(end-APPLE).total_seconds())):
            yield [key, (APPLE+timedelta(seconds=a)).isoformat(), bundle, names.get(bundle,bundle),
                   None if b is None else (APPLE+timedelta(seconds=b)).isoformat()]


def spans(rows):
    current = None
    for at,key,name in rows:
        stamp = datetime.fromisoformat(at)
        if current and (key!=current[2] or stamp-last>=timedelta(seconds=45)
                        or at[:13]!=current[1][:13]):
            yield current
            current = None
        if current is None:
            current = [at,at,key,name,at]
        current[4] = at
        last = stamp
    if current:
        yield current


def foreground_rows(start, end):
    path = ROOT/'foreground.db'
    # Reread the checkpoint hour so a span keeps the same ID across uploads.
    boundary = start.astimezone(UTC).replace(minute=0,second=0,microsecond=0)
    with closing(sqlite3.connect(path.as_uri()+'?mode=ro', uri=True)) as c:
        rows = c.execute('select at,file_id,app from samples where at>=? and at<? order by at',
                         (boundary.isoformat(),end.isoformat()))
        for row in spans(rows):
            if datetime.fromisoformat(row[4])>=start:
                yield row


def read_queue(path):
    # Windows denies access while the sender is renaming or deleting the file.
    for _ in range(20):
        try:
            return path.read_text(encoding='utf8')
        except PermissionError:
            time.sleep(.1)
    return path.read_text(encoding='utf8')


def hook_error(tool, path, end):
    import chatlog
    import shlex

    if not path or not path.is_file():
        return 'MissingHook'
    settings = read(path)
    if settings.get('disableAllHooks'):
        return 'HooksDisabled'
    events = ['UserPromptSubmit']
    if chatlog.config().get('outcomes_since'):
        events.append('Stop')
    for event in events:
        for group in settings.get('hooks', {}).get(event, []):
            for hook in group.get('hooks', []):
                command = hook.get('command', '')
                if 'args' in hook:
                    args = [command, *hook['args']]
                elif 'chatlog.py' in command:
                    args = [s.strip("'\"") for s in shlex.split(command.removeprefix('& '), posix=False)]
                else:
                    continue
                if (len(args) == 4 and args[2:] == ['hook', tool]
                        and Path(args[1]).name == 'chatlog.py'
                        and Path(args[1]).is_file() and shutil.which(args[0])):
                    break
            else:
                continue
            break
        else:
            return 'Missing' + event
    for queue in [chatlog.SPOOL, *chatlog.DATA.glob('sending-*.jsonl')]:
        try:
            lines = read_queue(queue).splitlines()
        except FileNotFoundError:
            continue
        for line in lines:
            row = json.loads(line)
            if row['tool'] == tool and end - datetime.fromisoformat(row['at']) > timedelta(minutes=10):
                return 'UploadOverdue'
    return None


def check_hooks(writer, end):
    import chatlog
    if (chatlog.SPOOL.exists() or any(chatlog.DATA.glob('sending-*.jsonl'))) and chatlog.take_lock():
        try:
            chatlog.flush()
        except Exception as exc:
            log_failure('coding hooks',exc)
        finally:
            chatlog.LOCK.unlink(missing_ok=True)
    paths = {tool: path for tool, path, _ in chatlog.hook_files()}
    failed = False
    for tool, label in [('codex', 'Codex'), ('claude-code', 'Claude Code')]:
        try:
            error = hook_error(tool, paths.get(tool), end)
        except Exception as exc:
            error = log_failure(tool,exc)
        writer.send(tool, label, 'scan', [None, end.isoformat(), None, error])
        failed |= error is not None
    if failed:
        raise RuntimeError('Coding hook check failed')


def chrome_root():
    if MAC:
        return Path.home()/"Library/Application Support/Google/Chrome"
    if sys.platform == "win32":
        return Path(os.environ["LOCALAPPDATA"])/"Google/Chrome/User Data"
    return Path(os.environ.get("XDG_CONFIG_HOME") or Path.home()/".config")/"google-chrome"


def main():
    os.umask(0o077)
    end = datetime.now(UTC)
    prefs = read(ROOT/'collector.json')
    failed = False
    with httpx.Client(timeout=60, trust_env=False) as client:
        w = Writer(client)
        def run(fn, *args):
            nonlocal failed
            try:
                fn(*args)
            except Exception as exc:
                failed = True
                log_failure('collector',exc)

        if prefs.get("check_hooks",sys.platform == 'win32'):
            run(check_hooks, w, end)
        if (ROOT/'strava.zip').exists():
            from workouts import workouts
            run(w.scan, 'strava', 'Strava archive', 'strava', workouts(ROOT/'strava.zip',end), START, end)
        monitor = prefs.get('monitor_only', False)
        if not monitor and (ROOT/'foreground.db').exists():
            checkpoint = ROOT/'foreground.checked'
            start = datetime.fromisoformat(checkpoint.read_text()) if checkpoint.exists() else START.astimezone(UTC)
            def upload():
                w.scan('foreground','Foreground samples','screen',foreground_rows(start,end),start,end)
                checkpoint.write_text((end-timedelta(minutes=5)).isoformat())
            run(upload)
        if prefs.get('home'):
            from recorder import collect
            run(collect, w, prefs['home'], end, run)
        if prefs.get('gmail'):
            import gmail
            run(gmail.collect, w, prefs['gmail'], end)
        root = chrome_root()
        for profile, owner in prefs.get('profiles',{}).items():
            run(register_chrome, w, root/profile/'History', owner, monitor)
            run(scan_chrome, w, root/profile/'History', end, owner, monitor)
        if MAC:
            if not monitor and '--knowledge' in sys.argv:
                run(w.scan, 'knowledge', 'macOS app usage', 'screen', apps(end), START, end)
    return int(failed)


if __name__ == '__main__':
    raise SystemExit(main())
