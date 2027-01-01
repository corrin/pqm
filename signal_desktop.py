"""Read messages from Signal Desktop's local encrypted database."""
import io
import re
import subprocess
from contextlib import closing
from datetime import UTC, datetime
from pathlib import Path

from dotenv import dotenv_values

from pqm_runtime import ROOT, private_text
from source_text import wording

DATABASE = Path.home() / "Library/Application Support/Signal/sql/db.sqlite"
KEY_NAME = "SIGNAL_DB_KEY"


# Class names reach runs.log and collector.health. Never attach the key or a row to one.
class SignalKeyMissing(Exception):
    pass


class SignalKeyMalformed(Exception):
    pass


class SignalKeyRejected(Exception):
    pass


class SignalNotRunning(Exception):
    pass


def running():
    return subprocess.run(["/usr/bin/pgrep","-x","Signal"],stdout=subprocess.DEVNULL).returncode == 0


def require_running():
    up = running()
    if not up:
        subprocess.run(["/usr/bin/open","-gj","-a","Signal"],check=False)
    # Signal holds a WAL file while its database is open. Waiting for a password it has none.
    if not up or not DATABASE.with_name(DATABASE.name+"-wal").exists():
        raise SignalNotRunning


def database_key():
    try:
        text = private_text(ROOT/".env")
    except FileNotFoundError:
        raise SignalKeyMissing from None
    key = dotenv_values(stream=io.StringIO(text), interpolate=False).get(KEY_NAME)
    if not key:
        raise SignalKeyMissing
    # PRAGMA key cannot take a bound parameter, so only hex may reach the statement.
    if not re.fullmatch(r"[0-9a-fA-F]{64}", key):
        raise SignalKeyMalformed
    return key


def connect(path, key):
    from sqlcipher3 import dbapi2
    db = dbapi2.connect(path.as_uri() + "?mode=ro", uri=True, timeout=10)
    try:
        # Signal Desktop's cipher settings, as in sigexport.data.get_signal_database.
        db.execute(f"PRAGMA key = \"x'{key}'\"")
        db.execute("PRAGMA cipher_page_size = 4096")
        db.execute("PRAGMA kdf_iter = 64000")
        db.execute("PRAGMA cipher_hmac_algorithm = HMAC_SHA512")
        db.execute("PRAGMA cipher_kdf_algorithm = PBKDF2_HMAC_SHA512")
        # SQLCipher checks the key on the first page read, not when it is set.
        db.execute("select count(*) from sqlite_master").fetchone()
    except dbapi2.OperationalError:
        db.close()
        raise
    except dbapi2.DatabaseError:
        db.close()
        raise SignalKeyRejected from None
    return db


def messages(start, end):
    require_running()
    with closing(connect(DATABASE, database_key())) as db:
        for row in db.execute("""
            select m.id,m.sent_at,m.conversationId,c.type,c.name,c.profileName,
                   m.type,m.sourceServiceId,p.profileName,m.body
            from messages m
            left join conversations c on c.id=m.conversationId
            left join conversations p on p.serviceId=m.sourceServiceId
            where m.type in ('incoming','outgoing') and m.sent_at>0
              and m.sent_at>=? and m.sent_at<? and m.conversationId is not null
            order by m.sent_at
            """, (int(start.timestamp()*1000) if start else 0, int(end.timestamp()*1000))):
            mid, ms, cid, kind, name, profile, direction, sender, person, body = row
            yield dict(app="signal", message_id=mid, account_id="default", chat_id=cid,
                       at=datetime.fromtimestamp(ms/1000, UTC).isoformat(),
                       chat=name if kind=="group" else profile, person_id=sender,
                       person=person, from_me=direction=="outgoing",
                       is_group={"group":True,"private":False}.get(kind),
                       chars=len(body) if body is not None else None, **wording(body))
