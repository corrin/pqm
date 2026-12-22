"""Read only enrolled sources. A successful scan acknowledges the complete window."""
import json
import os
import shutil
import sqlite3
import sys
import tempfile
from contextlib import closing
from datetime import UTC, datetime, timedelta
from pathlib import Path
from urllib.parse import urlsplit
from uuid import uuid4

import httpx

MAC = sys.platform == 'darwin'
ROOT = Path.home() / ('.pqm-activity' if MAC else '.chatlog-data')
START = datetime.fromisoformat('2026-12-15T00:00:00+13:00')
CHROME = datetime(1601, 1, 1, tzinfo=UTC)
APPLE = datetime(2001, 1, 1, tzinfo=UTC)
HOST = 'ep-crimson-bar-bfidxwry.c-5.us-west-2.aws.neon.tech'


def read(path):
    return json.loads(path.read_text(encoding='utf-8-sig'))


def machine_id():
    path = ROOT / 'collector-id'
    if not path.exists():
        with path.open('x') as f:
            f.write(str(uuid4()))
    return path.read_text().strip()


class Writer:
    def __init__(self, client):
        config = read(ROOT / 'config.json')
        self.client = client
        self.machine = machine_id()
        self.computer = config['computer']
        self.key = config['key']
        url = urlsplit(self.key)
        if (url.hostname, url.username, url.path) != (HOST, 'chat_writer', '/neondb'):
            raise ValueError('unexpected writer')

    def send(self, source, label, kind, data):
        params = [self.machine, self.computer, source, label, kind, json.dumps(data, allow_nan=False)]
        r = self.client.post('https://api.' + HOST.split('.', 1)[1] + '/sql',
                             headers={'Neon-Connection-String': self.key},
                             json={'query': 'select collector.submit($1,$2,$3,$4,$5,$6)', 'params': params})
        r.raise_for_status()
        return r.json()['rows'][0]['submit']

    def scan(self, source, label, kind, rows, start, end):
        count = 0
        batch = []
        error = None
        try:
            for row in rows:
                batch.append(row)
                if len(batch) == 500:
                    self.send(source, label, kind, batch)
                    count += len(batch)
                    batch = []
            if batch:
                self.send(source, label, kind, batch)
                count += len(batch)
        except Exception as exc:
            error = type(exc).__name__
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


def visits(path, end, owner):
    info = read(path.parent.parent/'Local State')['profile']['info_cache'][path.parent.name]
    if not owner or info.get('gaia_id') != owner:
        raise PermissionError('profile owner mismatch')
    query = """select v.id, v.visit_time, u.id, u.url, v.visit_duration,
               a.total_foreground_duration, v.originator_cache_guid
               from visits v join urls u on u.id=v.url
               left join context_annotations a on a.visit_id=v.id
               where v.visit_time>=? and v.visit_time<?"""
    for key, when, uid, url, opened, front, origin in snapshot(path, query, (micros(START), micros(end))):
        if origin:
            continue
        try:
            u = urlsplit(url)
            host = u.hostname
        except ValueError:
            continue
        if u.scheme not in ('http', 'https') or not host or u.username is not None:
            continue
        # Random subdomains can be bearer links. Never upload a path, title or query.
        parts = host.split('.')
        suffix = '.'.join(parts[-2:])
        site = '.'.join(parts[-3:]) if suffix in ('co.nz','org.nz','govt.nz','co.uk','com.au') else suffix
        if len(parts)<2 or any(len(x)>24 or not x.replace('-','').isalnum() for x in site.split('.')):
            continue
        at = CHROME + timedelta(microseconds=when)
        yield [str(key), at.isoformat(), 'chrome:' + str(uid), site, None, opened, front]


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


def foreground_rows(start, end):
    path = ROOT/'foreground.db'
    with closing(sqlite3.connect(path.as_uri()+'?mode=ro', uri=True)) as c:
        for at, key, name in c.execute('select * from samples where at>=? and at<?',
                                       (start.isoformat(),end.isoformat())):
            yield [at,at,key,name]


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
                print(type(exc).__name__, flush=True)

        if (ROOT/'strava.zip').exists():
            from workouts import workouts
            run(w.scan, 'strava', 'Strava archive', 'strava', workouts(ROOT/'strava.zip',end), START, end)
        if (ROOT/'foreground.db').exists():
            checkpoint = ROOT/'foreground.checked'
            start = datetime.fromisoformat(checkpoint.read_text()) if checkpoint.exists() else START.astimezone(UTC)
            def upload():
                w.scan('foreground','Foreground samples','screen',foreground_rows(start,end),start,end)
                checkpoint.write_text((end-timedelta(minutes=5)).isoformat())
            run(upload)
        if prefs.get('home'):
            from recorder import collect
            run(collect, w, prefs['home'], end, run)
        root = (Path.home()/'Library/Application Support/Google/Chrome' if MAC else
                Path(os.environ['LOCALAPPDATA'])/'Google/Chrome/User Data')
        for profile, owner in prefs['profiles'].items():
            run(w.scan, 'chrome/'+profile, 'Chrome '+profile, 'screen',
                visits(root/profile/'History', end, owner), START, end)
        if MAC:
            if '--knowledge' in sys.argv:
                run(w.scan, 'knowledge', 'macOS app usage', 'screen', apps(end), START, end)
            for src, state in read(ROOT/'activity-state.json').items():
                if src in ('apple','signal','calls') and state.get('checked'):
                    run(w.send, src, {'apple':'Messages','signal':'Signal','calls':'Calls'}[src],
                        'scan', [None,state['checked'],None,None])
    return int(failed)


if __name__ == '__main__':
    raise SystemExit(main())
