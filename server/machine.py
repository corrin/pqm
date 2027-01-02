"""Give a machine its own key to the database, or take it away. Run through setup.sh.

    setup.sh key add mac pqm_collector           print the key for the Mac's config.json
    setup.sh key add pc pqm_collector pqm_prompts
    setup.sh key list
    setup.sh key remove machine_mac_1a2b3c          that key stops working on its next request

A key has no expiry, because the machines are unattended. To replace one, add a second, install it, then remove the first.
PQM_JWT_SECRET is the file with the signing secret that PostgREST reads. PQM_HOST is the public hostname.
"""
import base64
import hmac
import json
import os
import re
import secrets
import subprocess
import sys
from pathlib import Path

GROUPS = {"pqm_collector", "pqm_prompts"}


def sql(text):
    return subprocess.run(["psql", "-XAtq", "-v", "ON_ERROR_STOP=1", "-d", "postgres"], input=text,
                          capture_output=True, text=True, check=True).stdout


def token(role, secret):
    encode = lambda data: base64.urlsafe_b64encode(data).rstrip(b"=")
    body = encode(b'{"alg":"HS256","typ":"JWT"}') + b"." + encode(json.dumps({"role": role}).encode())
    return (body + b"." + encode(hmac.digest(secret, body, "sha256"))).decode()


def add(name, *groups):
    if not re.fullmatch("[a-z0-9]{1,20}", name) or not groups or not GROUPS.issuperset(groups):
        sys.exit(__doc__)
    secret = Path(os.environ["PQM_JWT_SECRET"]).read_bytes()
    role = f"machine_{name}_{secrets.token_hex(3)}"
    sql(f"begin; create role {role}; grant {', '.join(groups)} to {role}; grant {role} to pqm_gateway; commit;")
    print(f"https://{role}:{token(role, secret)}@{os.environ['PQM_HOST']}")


def remove(role):
    if not re.fullmatch("machine_[a-z0-9]+_[0-9a-f]{6}", role):
        sys.exit(__doc__)
    sql(f"drop role {role};")


def show():
    print(sql("""select rolname, string_agg(g.roleid::regrole::text, ' ') from pg_roles r
                 join pg_auth_members g on g.member = r.oid where rolname ~ '^machine_' group by 1 order by 1"""), end="")


if __name__ == "__main__":
    command = {"add": add, "remove": remove, "list": show}.get(sys.argv[1] if len(sys.argv) > 1 else "")
    if not command:
        sys.exit(__doc__)
    command(*sys.argv[2:])
