"""Receive Signal messages as a linked device through signal-cli."""
import json
import shutil
import subprocess
from datetime import UTC, datetime

from pqm_runtime import ROOT, private_text
from source_text import wording

ACCOUNT = ROOT/"signal-cli"
RECEIVED = ROOT/"signal-received.jsonl"
CHATS = ROOT/"signal-chats.json"
CONTENT = ("message","attachments","sticker","contacts","payment","pollCreate")


# Class names reach runs.log and collector.health. Never attach output or a message to one.
class SignalCliMissing(Exception):
    pass


class SignalReceiveFailed(Exception):
    pass


def receive():
    """Signal delivers each message to a device once, so output stays on disk until Neon has it."""
    command = shutil.which("signal-cli", path="/opt/homebrew/bin:/usr/local/bin")
    if not command:
        raise SignalCliMissing
    RECEIVED.touch(mode=0o600)
    private_text(RECEIVED)
    with RECEIVED.open("ab") as out:
        done = subprocess.run([command,"--config",str(ACCOUNT),"-o","json","receive","--timeout","5",
                               "--ignore-attachments","--ignore-stories","--ignore-avatars","--ignore-stickers"],
                              stdin=subprocess.DEVNULL,stdout=out,stderr=subprocess.DEVNULL,timeout=300)
    if done.returncode:
        raise SignalReceiveFailed


def parse(lines, chats):
    """chats maps a Signal service or group ID to the chat ID and name already stored for it."""
    names = {key:chat["name"] for key,chat in chats.items()}
    for line in lines:
        envelope = json.loads(line)["envelope"]
        source = envelope.get("sourceUuid")
        if envelope.get("sourceName"):
            names[source] = envelope["sourceName"]
        sent = (envelope.get("syncMessage") or {}).get("sentMessage")
        data = sent or envelope.get("dataMessage") or {}
        if not any(data.get(key) for key in CONTENT):
            continue
        group = data.get("groupInfo")
        peer = group["groupId"] if group else sent["destinationUuid"] if sent else source
        body = data.get("message")
        yield dict(app="signal", message_id=f"{source}:{data['timestamp']}", account_id="default",
                   chat_id=chats[peer]["id"] if peer in chats else peer,
                   at=datetime.fromtimestamp(data["timestamp"]/1000, UTC).isoformat(),
                   chat=group.get("groupName") if group else names.get(peer),
                   person_id=source, person=envelope.get("sourceName") or names.get(source),
                   from_me=bool(sent), is_group=bool(group),
                   chars=len(body) if body is not None else None, **wording(body))


def messages(start, end):
    """Everything here is waiting for Neon, so the window does not apply."""
    receive()
    chats = json.loads(private_text(CHATS)) if CHATS.exists() else {}
    with RECEIVED.open(encoding="utf8") as lines:
        yield from parse(lines, chats)


def uploaded():
    """Neon holds the messages. Keep no second copy."""
    RECEIVED.unlink()
