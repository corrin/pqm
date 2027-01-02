"""Register PQM Collector for the logged-in Mac user."""
import os
import plistlib
import subprocess
import sys
import time
from pathlib import Path

from strava_native import install, ORIGIN as strava
from chatgpt_native import install as install_chatgpt, ORIGIN as chatgpt
from messenger_native import install as install_messenger, origin

os.umask(0o077)
from pqm_runtime import ROOT as root
entry = Path(__file__).resolve().with_name("pqm_collector.py")
from mac_contacts import enrollment
from google_people import connect

source = enrollment()
if source:
    with connect(source['account']) as people:
        people.list_cards()
subprocess.run([sys.executable, str(entry), "--job", "check"], check=True)
name = "local.pqm.collector"
domain = f"gui/{os.getuid()}"
path = Path.home()/"Library/LaunchAgents"/f"{name}.plist"
log = str(root/"service.log")
spec = dict(Label=name, ProgramArguments=[sys.executable,str(entry),"--serve"], WorkingDirectory=str(root),
            EnvironmentVariables={"PQM_DATA_DIR":str(root)},
            RunAtLoad=True, KeepAlive=True, Umask=0o077, ThrottleInterval=30,
            StandardOutPath=log, StandardErrorPath=log)
install()
install_chatgpt()
install_messenger()
path.write_bytes(plistlib.dumps(spec))
subprocess.run(["launchctl","bootout",domain+"/"+name],check=False,capture_output=True)
for _ in range(60):
    if subprocess.run(["launchctl","print",domain+"/"+name],capture_output=True).returncode:
        break
    time.sleep(.25)
else:
    raise TimeoutError("Collector is still shutting down")
subprocess.run(["launchctl","bootstrap",domain,str(path)],check=True)
# Chrome keeps running the cached extensions across restarts until they reload themselves.
if subprocess.run(["pgrep","-x","Google Chrome"],stdout=subprocess.DEVNULL).returncode == 0:
    for extension in (origin(),chatgpt,strava):
        subprocess.run(["open","-g","-a","Google Chrome",extension+"reload.html"],check=True)
