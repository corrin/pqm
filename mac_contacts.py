"""Resolve only handles already present in the Mac's calls and messages."""
import sqlite3
from collections import defaultdict
from contextlib import closing
from pathlib import Path

from activity import send

LIB = Path.home()/"Library"


def canonical(value):
    value = value.strip().casefold()
    if "@" in value:
        return value
    number = "".join(c for c in value if c not in " ()-.")
    if number.startswith("0") and not number.startswith("00"):
        number = "+64"+number[1:]
    if number.startswith("+") and number[1:].isdecimal() and len(number)>8:
        return number
    return None


def directory():
    matches = defaultdict(set)
    books = list((LIB/"Application Support/AddressBook").rglob("AddressBook*.abcddb"))
    if not books:
        raise FileNotFoundError("Address book unavailable")
    for path in books:
        with closing(sqlite3.connect(path.as_uri()+"?mode=ro",uri=True)) as db:
            for table, field in (("ZABCDPHONENUMBER","ZFULLNUMBER"),("ZABCDEMAILADDRESS","ZADDRESS")):
                for address, uid, first, last in db.execute(f"""
                    select a.{field},r.ZUNIQUEID,r.ZFIRSTNAME,r.ZLASTNAME
                    from {table} a join ZABCDRECORD r on r.Z_PK=a.ZOWNER
                    where a.{field} is not null"""):
                    key = canonical(address)
                    name = " ".join(filter(None,(first,last))).strip()
                    if key:
                        matches[key].add((uid,name))
    return {k:next(iter(v)) for k,v in matches.items() if len(v)==1 and all(next(iter(v)))}


def labels():
    names = directory()
    seen = set()
    for path, query in [
        ("Messages/chat.db","select id from handle union select chat_identifier from chat where style=45"),
        ("Application Support/CallHistoryDB/CallHistory.storedata","select distinct ZADDRESS from ZCALLRECORD")]:
        with closing(sqlite3.connect((LIB/path).as_uri()+"?mode=ro",uri=True)) as db:
            for address, in db.execute(query):
                if not address or address in seen:
                    continue
                seen.add(address)
                match = names.get(canonical(address))
                if match:
                    yield {"handle":address,"contact_id":match[0],"name":match[1]}


def upload(client, config):
    rows = list(labels())
    send(client,config,"names",rows)
    return len(rows)
