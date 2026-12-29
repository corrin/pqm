"""Register PQM Collector for the logged-in Mac user."""
import os
import plistlib
import subprocess
from pathlib import Path

from strava_native import install

os.umask(0o077)
from pqm_runtime import ROOT as root
app = Path("/Applications/PQM Collector.app/Contents/MacOS/PQM Collector")
if not app.is_file():
    raise FileNotFoundError(app)
name = "local.pqm.collector"
domain = f"gui/{os.getuid()}"
path = Path.home()/"Library/LaunchAgents"/f"{name}.plist"
log = str(root/"service.log")
spec = dict(Label=name, ProgramArguments=[str(app),"--serve"], WorkingDirectory=str(root),
            EnvironmentVariables={"PQM_DATA_DIR":str(root)},
            RunAtLoad=True, KeepAlive=True, Umask=0o077, ThrottleInterval=30,
            StandardOutPath=log, StandardErrorPath=log)
install()
path.write_bytes(plistlib.dumps(spec))
subprocess.run(["launchctl","bootout",domain+"/"+name],check=False,capture_output=True)
subprocess.run(["launchctl","bootstrap",domain,str(path)],check=True)
