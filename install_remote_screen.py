"""Install the AC-powered virtual display for the MacBook's logged-in session."""
import os
import plistlib
import subprocess
from pathlib import Path

root = Path.home()/".pqm-activity"
label = "local.pqm.remote-screen"
domain = f"gui/{os.getuid()}"
plist = Path.home()/"Library/LaunchAgents"/(label+".plist")
binary = root/"pqm-display"
os.umask(0o077)
subprocess.run(["clang","-Wall","-fobjc-arc","-framework","Foundation","-framework",
                "CoreGraphics","-framework","IOKit",str(root/"remote_screen.m"),
                "-o",str(binary)+".next"],check=True)
Path(str(binary)+".next").replace(binary)
plist.write_bytes(plistlib.dumps(dict(Label=label, RunAtLoad=True, KeepAlive=True,
    ThrottleInterval=30, ProgramArguments=[str(binary)], Umask=0o077,
    StandardErrorPath=str(root/"remote-screen.log"))))
target = domain+"/"+label
if subprocess.run(["launchctl","print",target],capture_output=True).returncode==0:
    subprocess.run(["launchctl","bootout",target],check=True)
subprocess.run(["launchctl","bootstrap",domain,str(plist)],check=True)
