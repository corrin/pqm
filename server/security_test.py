"""Attack PQM's database the way a stranger, a leaked key or a misled agent would.

On the server:                            sudo /opt/pqm/server/setup.sh test
From anywhere else, for the public face:  PQM_HOST=pqm.example.org python3 security_test.py Outside

Nothing it sends adds a row. It makes two machine keys for itself and removes them.
  PQM_HOST    host[:port] as the collectors use it
  PQM_CA      a CA file, when the certificate is not from a public authority
  PQM_LOGS    the Postgres and nginx logs, separated by colons, to search for private text
"""
import base64
import concurrent.futures
import hmac
import http.client
import json
import os
import re
import socket
import ssl
import subprocess
import time
import unittest
from pathlib import Path

import machine

HOST = os.environ["PQM_HOST"]
NAME, PORT = HOST.partition(":")[0], int(HOST.partition(":")[2] or 443)
TRUST = ssl.create_default_context(cafile=os.environ.get("PQM_CA"))
ROUTES = {"pqm_prompts": {"ai_chats.record", "ai_chats.record_outcomes", "ai_chats.job_brief"},
          "pqm_collector": {"collector.submit", "collector.register_chrome", "collector.chat_batch", "activity.ingest",
                            "activity.label_handles", "activity.label_facebook", "activity.email_batch"}}
HARMLESS = {"ai_chats.record": {"p_computer": "security-test", "p_rows": []},
            "activity.ingest": {"machine": "security-test", "feed": "messages", "batch": []}}


def post(path, token=None, body=None, schema="ai_chats", method="POST", context=TRUST, host=NAME):
    connection = http.client.HTTPSConnection(host, PORT, timeout=30, context=context)
    headers = {"Content-Type": "application/json", "Content-Profile": schema, "Accept-Profile": schema}
    if token:
        headers["Authorization"] = "Bearer " + token
    try:
        connection.request(method, path, None if body is None else json.dumps(body), headers)
        response = connection.getresponse()
        return response.status, response.read().decode()
    finally:
        connection.close()


def call(function, token, body=None):
    schema, name = function.split(".")
    return post("/rpc/" + name, token, HARMLESS.get(function, {}) if body is None else body, schema)


def unsigned(claims, header=b'{"alg":"none","typ":"JWT"}', secret=None):
    encode = lambda data: base64.urlsafe_b64encode(data).rstrip(b"=")
    text = encode(header) + b"." + encode(json.dumps(claims).encode())
    return (text + b"." + (encode(hmac.digest(secret, text, "sha256")) if secret else b"")).decode()


class Outside(unittest.TestCase):
    """What a stranger on the internet can try."""

    def test_plain_http_is_refused(self):
        connection = http.client.HTTPConnection(NAME, int(os.environ.get("PQM_HTTP_PORT", 80)), timeout=10)
        connection.request("POST", "/rpc/record", "{}", {"Host": NAME})
        status = connection.getresponse().status
        connection.close()
        self.assertEqual(status, 403)

    def test_the_certificate_is_checked(self):
        self.assertEqual(call("ai_chats.record", None)[0], 401)  # the ordinary client connects
        with self.assertRaises(ssl.SSLCertVerificationError):   # a certificate nobody trusts
            post("/rpc/record", context=ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT))
        with self.assertRaises(ssl.SSLCertVerificationError):   # the right server under another name
            with socket.create_connection((NAME, PORT), 10) as raw:
                TRUST.wrap_socket(raw, server_hostname="other.example.org")

    def test_old_tls_is_refused(self):
        old = ssl.create_default_context(cafile=os.environ.get("PQM_CA"))
        old.minimum_version = ssl.TLSVersion.TLSv1
        old.maximum_version = ssl.TLSVersion.TLSv1_1
        old.set_ciphers("DEFAULT:@SECLEVEL=0")
        with self.assertRaises((ssl.SSLError, ConnectionError)):
            post("/rpc/record", context=old)

    def test_only_signed_tokens_are_accepted(self):
        for role in ("pqm_collector", "pqm_agent", "pqm", "postgres"):
            for token in (None, "garbage", "a.b.c", unsigned({"role": role}),
                          unsigned({"role": role}, b'{"alg":"HS256","typ":"JWT"}', b"guess" * 8),
                          unsigned({"role": role}, b'{"alg":"HS256","typ":"JWT"}', b"")):
                self.assertEqual(call("ai_chats.record", token)[0], 401, (role, token))

    def test_the_connector_needs_its_key(self):
        query = {"jsonrpc": "2.0", "id": 1, "method": "tools/call", "params": {"name": "run_sql", "arguments": {"sql": "select 1"}}}
        for token in (None, "garbage", "", unsigned({"role": "pqm_agent"})):
            self.assertEqual(post("/mcp", token, query)[0], 401)

    def test_a_flood_is_throttled_and_ends(self):
        with concurrent.futures.ThreadPoolExecutor(15) as pool:
            codes = list(pool.map(lambda _: call("ai_chats.record", "garbage")[0], range(600)))
        self.assertIn(429, codes)
        self.assertEqual(set(codes) - {401, 429, 503}, set())
        time.sleep(6)
        self.assertEqual(call("ai_chats.record", None)[0], 401)

    @unittest.skipIf(NAME == "localhost", "only means something against the real server")
    def test_no_other_way_in(self):
        for port in (5432, 5433, 3000, 3001, 6379, 8000):
            with self.subTest(port=port), self.assertRaises(OSError):
                socket.create_connection((NAME, port), 5).close()


@unittest.skipUnless("PQM_JWT_SECRET" in os.environ, "runs on the server")
class Inside(unittest.TestCase):
    """What a leaked machine key, a misled agent or another tenant's login can do."""

    @classmethod
    def setUpClass(cls):
        cls.keys = {}
        for group in ROUTES:
            out = subprocess.run(["python3", machine.__file__, "add", "securitytest", group],
                                 capture_output=True, text=True, check=True).stdout
            role, token = re.fullmatch(r"https://(\w+):([^@]+)@.*\n", out).groups()
            cls.keys[group] = role, token
            cls.addClassCleanup(lambda role=role: machine.sql(f"drop role if exists {role};"))

    def sql(self, text, role=None):
        prefix = f"set session authorization {role};" if role else ""
        return subprocess.run(["psql", "-XAtq", "-v", "ON_ERROR_STOP=1", "-d", "pqm"], input=prefix + text,
                              capture_output=True, text=True)

    def rows(self, text):
        out = self.sql(text)
        self.assertEqual(out.returncode, 0, out.stderr)
        return out.stdout.split()

    def test_each_key_calls_its_own_functions_only(self):
        for group, (role, token) in self.keys.items():
            # Everything reachable through the gateway's schemas, from the catalog, so a new function is covered too.
            allowed = set(self.rows(f"""select p.oid::regproc from pg_proc p join pg_namespace n on n.oid = pronamespace
                where nspname !~ '^(pg_|information_schema)' and has_schema_privilege('{role}', n.oid, 'usage')
                  and has_function_privilege('{role}', p.oid, 'execute')"""))
            self.assertEqual(allowed, ROUTES[group])
            self.assertEqual(self.rows(f"""select c.oid::regclass from pg_class c join pg_namespace n on n.oid = relnamespace
                where nspname !~ '^(pg_|information_schema)' and relkind in ('r','v','m','p')
                  and has_table_privilege('{role}', c.oid, 'select,insert,update,delete,truncate')"""), [])
            for function in HARMLESS:
                self.assertEqual(call(function, token)[0], 200 if function in ROUTES[group] else 403, (group, function))

    def test_a_key_cannot_read_or_change_tables(self):
        for role, token in self.keys.values():
            for schema, path in (("ai_chats", "/messages"), ("ai_chats", "/rpc/../messages"), ("collector", "/screen"),
                                 ("public", "/facts"), ("pg_catalog", "/pg_authid")):
                for method in ("GET", "PATCH", "DELETE"):
                    status, text = post(path, token, None if method == "GET" else {}, schema, method)
                    self.assertGreaterEqual(status, 400, (schema, path, method))

    def test_a_removed_key_stops_at_once(self):
        out = subprocess.run(["python3", machine.__file__, "add", "securitytest", "pqm_prompts"],
                             capture_output=True, text=True, check=True).stdout
        role, token = re.fullmatch(r"https://(\w+):([^@]+)@.*\n", out).groups()
        self.assertEqual(call("ai_chats.record", token)[0], 200)
        subprocess.run(["python3", machine.__file__, "remove", role], check=True)
        status, text = call("ai_chats.record", token)
        self.assertIn(status, (400, 401, 403), text)
        self.assertEqual(call("ai_chats.record", self.keys["pqm_prompts"][1])[0], 200)  # the others still work

    def test_a_signed_token_for_another_role_is_refused(self):
        secret = Path(os.environ["PQM_JWT_SECRET"]).read_bytes()
        for role in ("postgres", "pqm", "pqm_agent", "pqm_backup"):
            self.assertIn(call("ai_chats.record", machine.token(role, secret))[0], (400, 401, 403), role)

    def test_the_agent_reads_and_writes_rows_only(self):
        for text in ("select count(*) from ai_chats.messages", "begin; insert into nudges (about, said) values ('x', 'y'); rollback",
                     "begin; update facts set rule = rule; rollback", "select collector.integration_line()"):
            out = self.sql(text, "pqm_agent")
            self.assertEqual(out.returncode, 0, out.stderr)
        for text in ("delete from facts", "truncate facts", "drop table facts", "create table x ()", "alter table facts add x int",
                     "create schema x", "create role x", "create extension dblink", "select * from pg_authid",
                     "select pg_read_file('/etc/passwd')", "copy facts to program 'cat'", "copy facts from '/etc/passwd'",
                     "set role pqm", "alter system set log_statement = 'all'", "select lo_import('/etc/passwd')"):
            out = self.sql("begin;" + text + ";rollback", "pqm_agent")
            self.assertNotEqual(out.returncode, 0, text)

    def test_logins_are_ordinary_and_limited(self):
        self.assertEqual(self.rows("""select rolname from pg_roles where rolname ~ '^(pqm|machine_)'
            and (rolsuper or rolcreaterole or rolcreatedb or rolreplication or rolbypassrls)"""), [])
        self.assertEqual(self.rows("""select m.rolname from pg_auth_members a join pg_roles m on m.oid = member join pg_roles g on g.oid = roleid
            where m.rolname ~ '^(pqm|machine_)' and g.rolname !~ '^(pqm|machine_)'"""), [])
        self.assertEqual(self.rows("select rolname||rolconnlimit from pg_roles where rolname ~ '^pqm' and rolcanlogin order by 1"),
                         ["pqm_agent10", "pqm_backup2", "pqm_gateway20"])
        self.assertEqual(self.rows("""select proname from pg_proc p join pg_roles r on r.oid = proowner join pg_namespace n on n.oid = pronamespace
            where prosecdef and rolsuper and nspname !~ '^(pg_|information_schema)'"""), [])

    def test_no_route_between_this_database_and_the_others(self):
        # The postgres and template1 databases hold no data and are open to every login by default.
        self.assertEqual(self.rows("""select rolname||'>'||datname from pg_roles cross join pg_database
            where rolname ~ '^(pqm|machine_)' and rolcanlogin and datallowconn and datname not in ('pqm', 'postgres', 'template1')
              and has_database_privilege(rolname, datname, 'connect')"""), [])
        self.assertEqual(self.rows("""select rolname from pg_roles where rolcanlogin and not rolsuper and rolname !~ '^pqm_'
            and has_database_privilege(rolname, 'pqm', 'connect')"""), [])
        self.assertEqual(self.rows("select extname from pg_extension where extname in ('dblink', 'postgres_fdw')"), [])
        for address in self.rows("show listen_addresses"):
            self.assertIn(address, ("localhost", "127.0.0.1", "127.0.0.1,::1"))

    def test_logs_hold_no_private_text(self):
        marker = "private-marker-" + os.urandom(6).hex()
        token = self.keys["pqm_collector"][1]
        for bad in ({"machine": marker, "feed": marker, "batch": [{"body": marker}]},
                    {"machine": "x", "feed": "messages", "batch": [{"at": marker, "body": marker}]}):
            self.assertGreaterEqual(call("activity.ingest", token, bad)[0], 400)
        # Logged in for real, because that is when a role's settings apply.
        out = subprocess.run(["psql", "-XAtq", "-U", "pqm_agent", "-d", "pqm", "-c", f"select '{marker}'::int"],
                             capture_output=True, text=True)
        self.assertIn(marker, out.stderr)
        logs = os.environ["PQM_LOGS"].split(":")
        for path in logs:
            with self.subTest(path=path), open(path, errors="replace") as log:
                self.assertNotIn(marker, log.read())

    def test_a_backup_restores_to_the_same_database(self):
        here = os.path.dirname(os.path.abspath(__file__))
        subprocess.run([here + "/backup.sh"], check=True, capture_output=True)
        out = subprocess.run([here + "/restore_check.sh"], capture_output=True, text=True)
        # backup.sh records its own success after the dump, which is the one row the dump cannot hold.
        different = [l for l in out.stdout.splitlines() if l[:1] in "<>" and not re.match("[<>] (rows|sequence) collector.scans", l)]
        self.assertIn("restored", out.stdout, out.stderr)
        self.assertEqual(different, [])


if __name__ == "__main__":
    unittest.main(verbosity=2)
