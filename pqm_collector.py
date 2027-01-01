"""Supervise the enrolled PQM sources on a single host."""
import os
import signal
import subprocess
import sys
import time
from datetime import UTC, datetime
from pathlib import Path
from zoneinfo import ZoneInfo

import mac_apps
from collector import MAC, ROOT, machine_id, read
from pqm_runtime import private_dir


NZ = ZoneInfo("Pacific/Auckland")
JOBS = ("display","foreground","activity","imports","collector","claude")
MAC_ONLY = {"display","activity"}


def jobs():
    path = ROOT/"collector.json"
    settings = read(path) if path.exists() else {}
    selected = settings.get("jobs")
    available = tuple(j for j in JOBS if j != "foreground" or not settings.get("monitor_only"))
    if selected is None:
        if MAC:
            return tuple(job for job in available if
                         (job != "display" or getattr(sys,"frozen",False) or (ROOT/"pqm-display").exists()))
        selected = ["collector"]
        for name, marker in (("claude","claude-export.json"),
                             ("imports","discord.zip"),):
            if (ROOT/marker).is_file():
                selected.append(name)
    if not isinstance(selected,list) or not selected or any(name not in JOBS for name in selected):
        raise ValueError("Expected a nonempty list of known collector jobs")
    if not MAC and MAC_ONLY.intersection(selected):
        raise ValueError("Display and Apple activity require macOS")
    if not MAC and "claude" in selected and not (ROOT/"claude-export.json").is_file():
        raise ValueError("Claude requires claude-export.json on this platform")
    return tuple(name for name in available if name in selected)


def child_command(name):
    if name == "display":
        return [str(Path(getattr(sys,"_MEIPASS",ROOT))/"pqm-display")]
    command = [sys.executable]
    if not getattr(sys,"frozen",False):
        command.append(str(Path(__file__).resolve()))
    return [*command, "--job", name]


def window(name, now):
    minutes, offset = {"activity":(10,5),"imports":(30,5),"collector":(60,25)}[name]
    return int((now.timestamp()/60-offset)//minutes)


def retry_delay(name, now):
    if name == "claude":
        return 300 if now.astimezone(NZ).hour == 5 else 900
    if name == "imports":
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
        machine_id()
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
    apps_due = 0
    while True:
        if MAC:
            awake = keep_display_awake(children.pop("awake",None))
            if awake:
                children["awake"] = awake
            if time.monotonic() >= apps_due:
                apps_due = time.monotonic()+300
                try:
                    mac_apps.keep_open()
                except (OSError, subprocess.SubprocessError) as exc:
                    print("apps", type(exc).__name__, flush=True)
        now = datetime.now(UTC)
        for name in enabled:
            proc = children.get(name)
            if proc and proc.poll() is None:
                if name in ("activity","imports","collector","claude") and time.monotonic()-proc.started > 900:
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
            if name not in ("display","foreground"):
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
    if args in (['--contacts-authorize'], ['--contacts-preview'], ['--contacts-sync']):
        from mac_contacts import google_contacts
        return google_contacts(args[0])
    if not MAC and args and args[0] in ("--draft-check","--permissions","--send","--backfill","--only"):
        raise SystemExit("This source requires macOS")
    if not MAC and args[:1] == ["--claude-review"] and not (ROOT/"claude-export.json").is_file():
        raise SystemExit("Claude requires claude-export.json on this platform")
    if len(args)==2 and args[0]=='--claude-gmail-check':
        from claude_export import gmail_check
        return gmail_check(args[1])
    if args == ['--draft-check']:
        from claude_web import run
        return run(datetime.now(UTC).date().isoformat(), check_only=True)
    if len(args)==2 and args[0]=='--claude-review':
        from datetime import date
        day = date.fromisoformat(args[1]).isoformat()
        if MAC and (ROOT/"claude-export.json").is_file():
            folder = ROOT/"claude-exports"
            private_dir(folder)
            (folder/(day+".requested")).touch()
            print("Chrome will collect",day,"within five minutes")
            return 0
        from claude_web import collect
        return collect(day)
    if not args or args==["--serve"]:
        return serve()
    if args[0].startswith("chrome-extension://"):
        import chatgpt_native
        if args[0] == chatgpt_native.ORIGIN:
            return chatgpt_native.main()
        import strava_native
        return strava_native.main()
    if args[0] == "--permissions":
        import wechat
        return wechat.check(prompt=True)
    if args[0] in ('--send','--backfill','--only'):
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
        # On the Mac the Chrome extension runs the export, so it works with the screen locked.
        if not day or (MAC and (ROOT/"claude-export.json").is_file()):
            return 0
        return collect(day)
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
            Writer(client).send("wechat","WeChat","scan",[None,datetime.now(UTC).isoformat(),None,error])
        return result or int(bool(error))
    elif name == "check":
        enabled = jobs()
        if "foreground" in enabled:
            from foreground import check_desktop
            check_desktop()
        if "activity" in enabled:
            import mac_activity, ApplicationServices, AppKit
        print("PQM Collector dependencies loaded", *enabled)
    else:
        raise ValueError(name)


if __name__ == "__main__":
    raise SystemExit(main())
