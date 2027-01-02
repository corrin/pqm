"""Chrome native messaging host for the Mac's signed-in Strava profile."""
import io
import json
import os
import shlex
import struct
import sys
from contextlib import redirect_stdout
from datetime import UTC, datetime
from pathlib import Path

import httpx

from collector import ROOT, START, Writer
from pqm_runtime import chrome_log, log_chrome_failure, log_failure
from strava_feed import workout

EXTENSION = 'jeiegpbajlchcdegcbbdohiblpkfojme'
ORIGIN = 'chrome-extension://' + EXTENSION + '/'
HOST = 'nz.pqm.strava'
OWNER = ROOT/'strava-athlete'
SOURCE = 'strava-chrome'


def install():
    target = Path.home()/'Library/Application Support/Google/Chrome/NativeMessagingHosts'
    target.mkdir(exist_ok=True, parents=True)
    if getattr(sys,"frozen",False):
        entry = Path(sys.executable)
    else:
        entry = ROOT/"strava-native-host"
        command = shlex.join([sys.executable,str(Path(__file__).resolve())])
        entry.write_text(f'#!/bin/sh\nexec {command} "$@"\n',encoding="utf8")
        entry.chmod(0o700)
    (target/(HOST+'.json')).write_text(json.dumps(dict(name=HOST, description='PQM Strava importer',
        path=str(entry), type='stdio', allowed_origins=[ORIGIN])))


def rows(items, until):
    for item in items:
        at = datetime.fromisoformat(item['start_time'])
        sport = item['sport_type']
        if not isinstance(sport,str) or not sport.replace(' ','').replace('_','').isalnum() or len(sport)>64:
            raise ValueError('sport')
        if not START <= at < until:
            raise ValueError('time')
        yield workout(item, at)


def handle(msg, writer, owner=OWNER):
    kind = msg['kind']
    if kind != 'error':
        athlete = msg['athlete']
        if not athlete.isdecimal() or len(athlete)>20:
            raise ValueError('id')
        if kind=='check' and not owner.exists() and msg.get('enrol') is True:
            with owner.open('x') as f:
                f.write(athlete)
        if not owner.exists() or owner.read_text().strip() != athlete:
            return dict(ok=False, reason='WrongAccount')
        if kind=='check':
            return dict(ok=True)
    end = datetime.fromisoformat(msg['until'])
    if end < START or end > datetime.now(UTC):
        raise ValueError('end')
    if kind=='error':
        reason = msg['reason']
        log_chrome_failure('strava',msg)
        if reason not in ('SignIn','WrongAccount','InvalidData','Incomplete','RequestFailed'):
            raise ValueError('reason')
        writer.send(SOURCE,'Strava in Chrome','scan',[START.isoformat(),end.isoformat(),0,reason])
        return dict(ok=False,reason=reason)
    if kind!='batch':
        raise ValueError('kind')
    writer.scan(SOURCE,'Strava in Chrome','strava',rows(msg['rows'],end),START,end)
    return dict(ok=True,count=len(msg['rows']))


def main():
    os.umask(0o077)
    if sys.argv[1:]==['--install']:
        install()
        return
    if sys.argv[1:] != [ORIGIN]:
        raise SystemExit(1)
    chrome_log()
    try:
        size, = struct.unpack('=I',sys.stdin.buffer.read(4))
        if size>8_000_000:
            raise ValueError('message size')
        msg = json.loads(sys.stdin.buffer.read(size))
        with redirect_stdout(io.StringIO()), httpx.Client(timeout=60,trust_env=False) as client:
            result = handle(msg,Writer(client))
    except Exception as exc:
        result = dict(ok=False,reason=log_failure('strava',exc))
    data = json.dumps(result).encode()
    sys.stdout.buffer.write(struct.pack('=I',len(data))+data)


if __name__=='__main__':
    main()
