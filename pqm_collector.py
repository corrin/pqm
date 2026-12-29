"""Supervise the enrolled PQM sources on a single host."""
import os
import signal
import subprocess
import sys
import time
from datetime import UTC, datetime
from pathlib import Path
from zoneinfo import ZoneInfo

from collector import MAC, ROOT, read
from pqm_runtime import private_dir


NZ = ZoneInfo("Pacific/Auckland")
JOBS = ("display","foreground","facebook","activity","imports","collector","strava","claude")
MAC_ONLY = {"display","activity"}


def jobs():
    path = ROOT/"collector.json"
    settings = read(path) if path.exists() else {}
    selected = settings.get("jobs")
    if selected is None:
        if MAC:
            return JOBS if getattr(sys,"frozen",False) or (ROOT/"pqm-display").exists() else JOBS[1:]
        selected = ["collector"]
        for name, marker in (("claude","claude-export.json"),("facebook","facebook-owner"),
                             ("imports","discord.zip"),("strava","strava-sync/config.json")):
            if (ROOT/marker).is_file():
                selected.append(name)
    if not isinstance(selected,list) or not selected or any(name not in JOBS for name in selected):
        raise ValueError("Expected a nonempty list of known collector jobs")
    if not MAC and MAC_ONLY.intersection(selected):
        raise ValueError("Display and Apple activity require macOS")
    if not MAC and "claude" in selected and not (ROOT/"claude-export.json").is_file():
        raise ValueError("Claude requires claude-export.json on this platform")
    return tuple(name for name in JOBS if name in selected)


def child_command(name):
    if name == "display":
        return [str(Path(getattr(sys,"_MEIPASS",ROOT))/"pqm-display")]
    command = [sys.executable]
    if not getattr(sys,"frozen",False):
        command.append(str(Path(__file__).resolve()))
    return [*command, "--job", name]


def window(name, now):
    local = now.astimezone(NZ)
    if name == "strava":
        return int((now.timestamp() - 5*60 + local.utcoffset().total_seconds() - 5*3600)//43200)
    minutes, offset = {"activity":(10,5),"imports":(30,5),"collector":(60,25)}[name]
    return int((now.timestamp()/60-offset)//minutes)


def retry_delay(name, now):
    if name == "facebook":
        return 30
    if name in ("imports","strava","claude"):
        return 300 if now.astimezone(NZ).hour == 5 else None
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
    import fcntl
    with (ROOT/"service.lock").open("a") as lock:
        try:
            fcntl.flock(lock,fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            return
        children = {}
        def stop(*args):
            raise SystemExit(0)
        previous = signal.signal(signal.SIGTERM, stop)
        try:
            supervise(jobs(),children)
        finally:
            signal.signal(signal.SIGTERM, previous)
            for proc in children.values():
                if proc.poll() is None:
                    proc.terminate()
            for proc in children.values():
                try:
                    proc.wait(timeout=5)
                except subprocess.TimeoutExpired:
                    proc.kill()
                    proc.wait()


def supervise(enabled,children):
    from claude_web import due_day
    from activity_watch import due, snapshot
    last = {}
    retry = {}
    while True:
        if MAC:
            awake = keep_display_awake(children.pop("awake",None))
            if awake:
                children["awake"] = awake
        now = datetime.now(UTC)
        for name in enabled:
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
            command = child_command(name)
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
    private_dir(ROOT)
    args = sys.argv[1:]
    if not MAC and args and args[0] in ("--draft-check","--permissions","--send","--authorize","--backfill","--only"):
        raise SystemExit("This source requires macOS")
    if not MAC and args[:1] == ["--claude-review"] and not (ROOT/"claude-export.json").is_file():
        raise SystemExit("Claude requires claude-export.json on this platform")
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
    if not MAC and name in MAC_ONLY:
        raise SystemExit("This source requires macOS")
    if not MAC and name=="claude" and not (ROOT/"claude-export.json").is_file():
        raise SystemExit("Claude requires claude-export.json on this platform")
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
        if not MAC:
            return result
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
        enabled = jobs()
        if "foreground" in enabled:
            from foreground import check_desktop
            check_desktop()
        if "activity" in enabled:
            import mac_activity, ApplicationServices, AppKit, Security, sigexport.data
        if "strava" in enabled:
            if not getattr(sys,"frozen",False):
                sys.path.insert(0,str(ROOT/"strava-sync"))
            import strava_sync.browser
        if "facebook" in enabled:
            from fbchat_v2._messaging._listening_e2ee import listeningE2EEEvent
        if {"facebook","claude"}.intersection(enabled):
            from playwright.sync_api import sync_playwright
            with sync_playwright():
                pass
        print("PQM Collector dependencies loaded", *enabled)
    else:
        raise ValueError(name)


if __name__ == "__main__":
    raise SystemExit(main())
