"""Upload what Signal Desktop already saved and keep its chat IDs for signal_cli. Signal stays closed."""
import os
import sys
from contextlib import closing

import mac_activity
import signal_desktop
from pqm_runtime import ROOT, save_private

os.umask(0o077)
if signal_desktop.running():
    raise SystemExit("Signal is open")
with closing(signal_desktop.connect(signal_desktop.DATABASE, signal_desktop.database_key())) as db:
    rows = db.execute("select id,type,name,profileName,serviceId,groupId from conversations").fetchall()
chats = {}
for cid, kind, name, profile, service, group in rows:
    key = group if kind == "group" else service
    if key:
        chats[key] = {"id":cid, "name":name if kind == "group" else profile}
save_private(ROOT/"signal-chats.json", chats)
print(len(chats), "chat IDs kept")
signal_desktop.require_running = lambda: None
sys.argv = ["signal_import.py","--only","signal","--send"]
mac_activity.main()
