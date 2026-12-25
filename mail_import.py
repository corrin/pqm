"""Import Gmail connector message headers and native snippets by account and message ID."""
import json
from urllib.parse import urlsplit

import httpx

from collector import HOST, ROOT, read
from source_text import wording


def email_batch(rows):
    result = []
    for row in rows:
        data = {k:row[k] for k in ("account","id","thread_id","email_ts","from_","to","cc","sent")}
        for key in ("subject","snippet"):
            checked = wording(row[key])
            if "withheld" in checked:
                data["withheld"] = checked["withheld"]
            else:
                data[key] = checked.get("body")
        result.append(data)
    return result


def upload(rows):
    key = read(ROOT/"config.json")["key"]
    url = urlsplit(key)
    if (url.hostname,url.username,url.path)!=(HOST,"chat_writer","/neondb"):
        raise ValueError("Unexpected destination")
    total = 0
    with httpx.Client(timeout=60,trust_env=False) as client:
        for i in range(0,len(rows),100):
            data = email_batch(rows[i:i+100])
            response = client.post("https://api."+HOST.split(".",1)[1]+"/sql",
                headers={"Neon-Connection-String":key},
                json={"query":"select activity.email_batch($1::jsonb) as n","params":[json.dumps(data)]})
            response.raise_for_status()
            total += int(response.json()["rows"][0]["n"])
    return total
