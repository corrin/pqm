"""Register the installed macOS collector as a login agent for the current user."""
import os
import plistlib
import subprocess
from pathlib import Path

root = Path.home()/".pqm-activity"
binary = Path("/Applications/PQM Collector.app/Contents/MacOS/PQM Collector")
name = "local.pqm.activity"
folder = Path.home()/"Library/LaunchAgents"
folder.mkdir(exist_ok=True)
plist = folder/(name+".plist")
domain = f"gui/{os.getuid()}"
target = domain+"/"+name
os.umask(0o077)
if not binary.is_file() or not (root/"config.json").is_file():
    raise SystemExit("Install and configure PQM Collector first")
settings = dict(Label=name, ProgramArguments=[str(binary),"--send"],
                WorkingDirectory=str(root), RunAtLoad=True, StartInterval=3600,
                ProcessType="Background", Umask=0o077,
                StandardErrorPath=str(root/"agent-errors.log"))
if subprocess.run(["launchctl","print",target], capture_output=True).returncode == 0:
    subprocess.run(["launchctl","bootout",target],check=True)
plist.write_bytes(plistlib.dumps(settings))
subprocess.run(["launchctl","bootstrap",domain,str(plist)],check=True)
