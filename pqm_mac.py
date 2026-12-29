"""One login item owns all collection on the MacBook."""
import os
import subprocess
import sys
import time
from datetime import UTC, datetime
from pathlib import Path

from collector import ROOT


def window(name, now):
    local = now.astimezone()
    if name == "strava":
        return int((now.timestamp() - 5*60 + local.utcoffset().total_seconds() - 5*3600)//43200)
    minutes, offset = {"activity":(10,5),"imports":(30,5),"collector":(60,25)}[name]
    return int((now.timestamp()/60-offset)//minutes)


def retry_delay(name, now):
    if name == "facebook":
        return 30
    if name in ("imports","strava","claude"):
        return 300 if now.astimezone().hour == 5 else None
    return 300


def keep_display_awake(proc):
    if proc and proc.poll() is not None:
        proc = None
    try:
        ac = (ROOT/'keep-display-awake-on-ac').is_file() and b"'AC Power'" in subprocess.check_output(
            ['/usr/bin/pmset', '-g', 'batt'], timeout=3)
        if ac and not proc:
            return subprocess.Popen(['/usr/bin/caffeinate', '-d', '-w', str(os.getpid())])
        if not ac and proc:
            proc.terminate()
    except (OSError, subprocess.SubprocessError) as exc:
        print('display sleep', type(exc).__name__, flush=True)
    return proc


def serve():
    from claude_web import due_day
    import fcntl
    from activity_watch import due, snapshot
    lock = (ROOT/"service.lock").open("a")
    try:
        fcntl.flock(lock,fcntl.LOCK_EX | fcntl.LOCK_NB)
    except BlockingIOError:
        return
    children = {}
    last = {}
    retry = {}
    awake = None
    while True:
        awake = keep_display_awake(awake)
        now = datetime.now(UTC)
        for name in ("display","foreground","facebook","activity","imports","collector","strava","claude"):
            proc = children.get(name)
            if proc and proc.poll() is None:
                if name in ("activity","imports","collector","strava","claude") and time.monotonic()-proc.started > 900:
                    proc.kill()
                continue
            if proc:
                del children[name]
                print(now.isoformat(),name,"exit",proc.returncode,flush=True)
                delay = retry_delay(name,now)
                if proc.returncode and delay is not None:
                    retry[name] = time.monotonic()+delay
                    last.pop(name,None)
            if time.monotonic() < retry.get(name,0):
                continue
            if name == "display":
                # A second virtual display can interrupt RustDesk capture.
                if subprocess.run(["pgrep","-x","pqm-display"],stdout=subprocess.DEVNULL).returncode == 0:
                    continue
                command = [str(Path(sys._MEIPASS)/"pqm-display")]
            else:
                command = [sys.executable,"--job",name]
            if name not in ("display","foreground","facebook"):
                slot = due_day(now) if name=="claude" else window(name,now)
                if slot is None:
                    continue
                if last.get(name)==slot:
                    continue
                last[name] = slot
                if name=="activity" and not due(snapshot(),now) and name not in retry:
                    continue
            retry.pop(name,None)
            with (ROOT/(name+".log")).open("ab") as log:
                child = subprocess.Popen(command,stdout=log,stderr=log,cwd=ROOT)
                child.started = time.monotonic()
                children[name] = child
        time.sleep(15)


def main():
    os.umask(0o077)
    args = sys.argv[1:]
    if len(args)==2 and args[0] in ('--claude-gmail-check','--claude-gmail-setup'):
        from claude_export import gmail_check
        return gmail_check(args[1], setup=args[0]=='--claude-gmail-setup')
    if args == ['--claude-export-login']:
        from claude_export import login
        return login(ROOT)
    if args == ['--draft-check']:
        from claude_web import run
        return run(datetime.now(UTC).date().isoformat(), check_only=True)
    if len(args)==2 and args[0]=='--claude-review':
        from claude_web import collect
        return collect(args[1])
    if not args or args==["--serve"]:
        return serve()
    if args[0].startswith("chrome-extension://"):
        import strava_native
        return strava_native.main()
    if args[0] == "--permissions":
        import wechat
        wechat.check(prompt=True)
        sys.argv = [sys.argv[0],"--authorize","--only","signal","--send"]
        import mac_activity
        return mac_activity.run()
    if args == ["--strava-login"]:
        import strava_feed
        sys.argv = [sys.argv[0],"--login"]
        return strava_feed.main()
    if args[0] == "--facebook-login":
        from facebook_session import session
        session(True)
        return
    if args[0] in ('--send','--authorize','--backfill','--only'):
        import mac_activity
        return mac_activity.run()
    if len(args)!=2 or args[0]!='--job':
        raise SystemExit(2)
    name = args[1]
    sys.argv = [sys.argv[0]]
    if name == "claude":
        from claude_web import collect, due_day
        day = due_day(datetime.now(UTC))
        return collect(day) if day else 0
    if name == "activity":
        import mac_activity
        from activity_watch import report
        sys.argv.append("--send")
        try:
            mac_activity.run()
        finally:
            report()
            import mac_contacts, httpx
            from collector import Writer
            from pqm_runtime import config
            with httpx.Client(timeout=30,trust_env=False) as client:
                at = datetime.now(UTC).isoformat()
                try:
                    count = mac_contacts.upload(client,config())
                except Exception as exc:
                    Writer(client).send("contacts","Contacts","scan",[None,at,0,type(exc).__name__])
                    raise
                Writer(client).send("contacts","Contacts","scan",[None,at,count,None])
    elif name == "foreground":
        from foreground import sample
        return sample()
    elif name == "collector":
        import collector
        return collector.main()
    elif name == "facebook":
        import facebook_feed
        return facebook_feed.main()
    elif name == "imports":
        import local_imports
        result = local_imports.main()
        import wechat, httpx
        from collector import Writer
        try:
            error = wechat.check()
        except Exception as exc:
            error = type(exc).__name__
        with httpx.Client(timeout=30,trust_env=False) as client:
            Writer(client).send("wechat","WeChat","scan",[None,datetime.now(UTC).isoformat(),0,error])
        return result
    elif name == "strava":
        import strava_feed
        try:
            return strava_feed.main()
        except Exception as exc:
            print(type(exc).__name__,flush=True)
            return 1
    elif name == "check":
        import mac_activity, foreground, local_imports, recorder, facebook_feed, strava_feed
        import ApplicationServices, AppKit, Security, sigexport.data, strava_sync.browser
        from fbchat_v2._messaging._listening_e2ee import listeningE2EEEvent
        from playwright.sync_api import sync_playwright
        with sync_playwright():
            print("PQM Collector ready")
    else:
        raise ValueError(name)


if __name__ == "__main__":
    raise SystemExit(main())
