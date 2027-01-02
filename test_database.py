import json
import unittest
from unittest.mock import patch

import httpx

from collector import call, enrolled
from database import answer, request
from pqm_profile import PROFILE

OURS = "https://machine_mac_ab12:tok.en-_1@db.example.org"
NEON = "postgresql://chat_writer:pw@ep-x.region.neon.tech/neondb"


class Database(unittest.TestCase):
    def test_our_server_gets_the_token_in_a_header_and_the_arguments_by_name(self):
        seen = []
        def api(req):
            seen.append(req)
            return httpx.Response(200, json=3)
        with httpx.Client(transport=httpx.MockTransport(api)) as client:
            self.assertEqual(call(client, OURS, "activity.ingest", dict(machine="m", batch=[1])), 3)
        self.assertEqual(str(seen[0].url), "https://db.example.org/rpc/ingest")
        self.assertEqual(seen[0].headers["Authorization"], "Bearer tok.en-_1")
        self.assertEqual(seen[0].headers["Content-Profile"], "activity")
        self.assertEqual(json.loads(seen[0].content), dict(machine="m", batch=[1]))

    def test_neon_gets_the_same_call_as_sql(self):
        url, headers, body = request(NEON, "ai_chats.record", dict(p_computer="c", p_rows=[{"a": None}]))
        self.assertEqual((url, headers), ("https://api.region.neon.tech/sql", {"Neon-Connection-String": NEON}))
        self.assertEqual(body, dict(query="select ai_chats.record(p_computer=>$1,p_rows=>$2) as r",
                                    params=["c", '[{"a": null}]']))

    def test_answers(self):
        self.assertEqual(answer(OURS, b'{"added": 1}'), {"added": 1})
        self.assertIsNone(answer(OURS, b""))
        self.assertEqual(answer(NEON, b'{"rows": [{"r": 0}]}'), 0)

    def test_only_this_deployments_hosts_are_accepted(self):
        with patch.dict(PROFILE, database_host="db.example.org", neon_host="ep-x.region.neon.tech"):
            self.assertEqual([enrolled(OURS), enrolled(NEON)], [OURS, NEON])
            for key in ("https://r:t@evil.example", "http://r:t@db.example.org",
                        "postgresql://neondb_owner:pw@ep-x.region.neon.tech/neondb"):
                with self.assertRaises(ValueError):
                    enrolled(key)
        with patch.dict(PROFILE, clear=True), self.assertRaises(ValueError):
            enrolled(OURS)


if __name__ == "__main__":
    unittest.main()
