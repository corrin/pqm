"""Supervise the enrolled PQM sources on a single host."""
import os
import signal
import subprocess
import sys
import threading
import time
from datetime import UTC, datetime
from pathlib import Path
from zoneinfo import ZoneInfo

import mac_apps
from collector import MAC, ROOT, machine_id, read
from pqm_runtime import log_failure, private_dir


NZ = ZoneInfo("Pacific/Auckland")
JOBS = ("display","foreground","activity","imports","collector")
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
        if (ROOT/"discord.zip").is_file():
            selected.append("imports")
    if not isinstance(selected,list) or not selected or any(name not in JOBS for name in selected):
        raise ValueError("Expected a nonempty list of known collector jobs")
    if not MAC and MAC_ONLY.intersection(selected):
        raise ValueError("Display and Apple activity require macOS")
    return tuple(name for name in available if name in selected)


def child_command(name):
    if name == "display":
        return [str(Path(getattr(sys,"_MEIPASS",ROOT))/"pqm-display")]
    command = [sys.executable]
    if not getattr(sys,"frozen",False):
        command.append(str(Path(__file__).resolve()))
    return [*command, "--job", name]


def window(name, now):
    # Neon's free plan allows about 400 awake hours a month and stays awake five minutes after each
    # write. Jobs share their minutes so that an hour needs two wakes.
    minutes, offset = {"activity":(30,5),"imports":(30,5),"collector":(60,5)}[name]
    return int((now.timestamp()/60-offset)//minutes)


def retry_delay(name, now):
    if now.astimezone(NZ).hour == 5 or name in ("display","foreground"):
        return 300
    return 1800 if name == "collector" else None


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
        log_failure('display sleep',exc)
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
        signal.signal(signal.SIGUSR1, lambda *args: run_now.set())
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


# SIGUSR1 runs every source at once through its scheduled path, so a check never waits for the hour.
run_now = threading.Event()


def supervise(enabled,children):
    last = {}
    retry = {}
    apps_due = 0
    unlocked = None
    locked = False
    while True:
        asked = run_now.is_set()
        if asked:
            run_now.clear()
            last.clear()
            retry.clear()
            apps_due = 0
            print(datetime.now(UTC).isoformat(),"run now",flush=True)
        if MAC:
            awake = keep_display_awake(children.pop("awake",None))
            if awake:
                children["awake"] = awake
                try:
                    state = mac_apps.on_screen() and mac_apps.screen_locked()
                    if state != locked:
                        locked = state
                        print(datetime.now(UTC).isoformat(),"screen","locked, waking it" if state else "unlocked",flush=True)
                    if state:
                        mac_apps.wake()
                except Exception as exc:
                    log_failure("screen",exc)
            if time.monotonic() >= apps_due:
                apps_due = time.monotonic()+300
                try:
                    state = mac_apps.keychain_open()
                    if state != unlocked:
                        unlocked = state
                        print(datetime.now(UTC).isoformat(),"keychain","open" if state else "locked",flush=True)
                    mac_apps.keep_open()
                except Exception as exc:
                    log_failure("apps",exc)
            if asked:
                try:
                    mac_apps.fire_chrome_timers()
                except Exception as exc:
                    log_failure("chrome timers",exc)
        now = datetime.now(UTC)
        for name in enabled:
            proc = children.get(name)
            if proc and proc.poll() is None:
                if name in ("activity","imports","collector") and time.monotonic()-proc.started > 900:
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
                slot = window(name,now)
                if last.get(name)==slot:
                    continue
                last[name] = slot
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
    if len(args)==2 and args[0]=='--gmail-authorize':
        import gmail
        return gmail.authorize(args[1])
    if not MAC and args and args[0] in ("--permissions","--send","--backfill","--only"):
        raise SystemExit("This source requires macOS")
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
                    Writer(client).send("contacts","Contacts","scan",[None,at,0,log_failure("contacts",exc)])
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
            error = log_failure("wechat",exc)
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
