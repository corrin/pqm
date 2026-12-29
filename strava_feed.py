"""Run with the strava-sync virtualenv. Only --login opens an interactive browser."""
import os
import subprocess
import sys
import time
from urllib.parse import urlsplit
from datetime import UTC, datetime, timedelta

import httpx

from collector import ROOT, START, Writer

SYNC = ROOT/'strava-sync'


def dashboard_open(app, attr):
    for window in attr(app, 'AXWindows') or []:
        stack = [window]
        for _ in range(1500):
            if not stack:
                break
            node = stack.pop()
            if attr(node, 'AXRole') == 'AXWebArea':
                url = urlsplit(str(attr(node, 'AXURL') or ''))
                if url.scheme == 'https' and url.netloc == 'www.strava.com' and url.path.rstrip('/') == '/dashboard':
                    return True
                continue
            stack.extend(attr(node, 'AXChildren') or [])
    return False


def sign_in(browser, profile):
    from strava_sync.browser import LOGIN_URL

    if os.path.lexists(profile/'SingletonLock'):
        raise RuntimeError('ProfileInUse')
    if sys.platform != "darwin":
        subprocess.run([str(browser.executable), '--user-data-dir='+str(profile),
                        '--no-first-run','--no-default-browser-check', LOGIN_URL],check=True)
        return
    from AppKit import NSRunningApplication
    from ApplicationServices import AXUIElementCreateApplication, AXUIElementSetAttributeValue
    from wechat import attr
    proc = subprocess.Popen([str(browser.executable), '--user-data-dir='+str(profile),
                             '--no-first-run', '--no-default-browser-check', LOGIN_URL])
    app = AXUIElementCreateApplication(proc.pid)
    deadline = time.monotonic() + 1800
    while proc.poll() is None and time.monotonic() < deadline:
        time.sleep(3)
        AXUIElementSetAttributeValue(app, 'AXEnhancedUserInterface', True)
        if dashboard_open(app, attr):
            # Only the dedicated login process may release this profile for background sync.
            time.sleep(5)
            instance = NSRunningApplication.runningApplicationWithProcessIdentifier_(proc.pid)
            if proc.poll() is None and instance and instance.executableURL().path() == str(browser.executable):
                instance.terminate()
                proc.wait(timeout=30)
                return
    if proc.poll() is None:
        raise TimeoutError('StravaLoginTimeout')


def activities(end, login):
    if not getattr(sys, "frozen", False):
        sys.path.insert(0, str(SYNC))
    from strava_sync.activity import start_time_utc
    from strava_sync.browser import WebSession, find_browser
    from strava_sync.client import StravaWebClient
    from strava_sync.config import load_or_create_config
    from strava_sync.storage import ActivityStore

    cfg, _ = load_or_create_config(SYNC/'config.json')
    browser = find_browser(cfg.browser)
    profile = cfg.browser.profile_dir
    owner = ROOT/'strava-athlete'
    if login:
        sign_in(browser, profile)
    elif not owner.exists():
        raise PermissionError('login required')
    with WebSession(browser, profile) as session:
        client = StravaWebClient(session, request_delay=cfg.sync.request_delay_seconds)
        athlete = str(client.current_athlete_id())
        if login and not owner.exists():
            owner.write_text(athlete)
        if owner.read_text() != athlete:
            raise PermissionError('athlete mismatch')
        with ActivityStore(cfg.storage.database) as db:
            for page in client.iter_activity_pages(stop_before=START):
                facts = []
                for item in page:
                    at = start_time_utc(item)
                    if at is None:
                        raise ValueError('missing time')
                    if START <= at < end:
                        facts.append({k:item.get(k) for k in
                                      ('id','start_time','sport_type','display_type','elapsed_time_raw')})
                db.upsert_many(facts)
                for row in facts:
                    yield workout(row, start_time_utc(row))


def workout(row, at):
    seconds = row['elapsed_time_raw']
    sport = row['sport_type']
    if not sport or not isinstance(seconds, int) or seconds <= 0 or not isinstance(row['id'], int):
        raise ValueError('invalid workout')
    return [str(row['id']), at.isoformat(), (at+timedelta(seconds=seconds)).isoformat(), sport]


def main():
    import fcntl
    os.umask(0o077)
    with (ROOT/'strava.lock').open('a') as lock, httpx.Client(timeout=60, trust_env=False) as client:
        login = '--login' in sys.argv
        end = datetime.now(UTC)
        writer = Writer(client)
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            writer.send('strava','Strava','scan',[START.isoformat(),end.isoformat(),0,'StravaBusy'])
            raise
        writer.scan('strava','Strava','strava',activities(end,login),START,end)


if __name__ == '__main__':
    try:
        main()
    except Exception as exc:
        print(type(exc).__name__)
        raise SystemExit(1)
