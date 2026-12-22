"""Register private PQM user jobs from the installed source directory."""
import os
import plistlib
import subprocess
import sys
from pathlib import Path

ROOT = Path.home()/".pqm-activity"
JOBS = {
    "watch": ("venv", "activity_watch.py", 10),
    "imports": ("venv", "local_imports.py", 30),
    "facebook": ("facebook-env", "facebook_feed.py", None),
}


def install(name):
    env, script, period = JOBS[name]
    label = "local.pqm."+name
    python = ROOT/env/"bin/python"
    if not python.is_file() or not (ROOT/script).is_file():
        raise FileNotFoundError(script)
    plist = Path.home()/"Library/LaunchAgents"/(label+".plist")
    spec = dict(Label=label, WorkingDirectory=str(ROOT), RunAtLoad=True,
                ProgramArguments=[str(python),str(ROOT/script)], Umask=0o077,
                StandardErrorPath=str(ROOT/(name+"-errors.log")),
                StandardOutPath=str(ROOT/(name+".log")))
    if period:
        spec["StartCalendarInterval"] = [dict(Minute=i) for i in range(5,60,period)]
    else:
        spec.update(KeepAlive=True,ThrottleInterval=300)
    domain = f"gui/{os.getuid()}"
    target = domain+"/"+label
    if subprocess.run(["launchctl","print",target],capture_output=True).returncode == 0:
        subprocess.run(["launchctl","bootout",target],check=True)
    plist.write_bytes(plistlib.dumps(spec))
    subprocess.run(["launchctl","bootstrap",domain,str(plist)],check=True)


if __name__ == "__main__":
    os.umask(0o077)
    for name in sys.argv[1:]:
        install(name)
