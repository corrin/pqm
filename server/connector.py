"""The database as a connector for Claude: one tool, run_sql, for whoever holds the key in PQM_AGENT_KEY.

Claude sends the key as the connector's authorization header. SQL runs as pqm_agent, which bounds what a run misled by
an email or a chat can do.
"""
import asyncio
import hmac
import os
import sys

import psycopg
from fastmcp import FastMCP
from fastmcp.exceptions import ToolError
from fastmcp.server.auth import AccessToken, TokenVerifier
from psycopg.rows import dict_row


class Key(TokenVerifier):
    async def verify_token(self, token):
        if hmac.compare_digest(token.encode(), os.environ["PQM_AGENT_KEY"].encode()):
            return AccessToken(token=token, client_id="agent", scopes=[])


async def run_sql(sql: str) -> list[dict]:
    """Run SQL on PQM's Postgres database and return the rows of the last statement. It runs as one transaction.

    Rows can be read, added and updated. Use limit and offset to page through large results.
    """
    try:
        async with await psycopg.AsyncConnection.connect("dbname=pqm user=pqm_agent", row_factory=dict_row) as db:
            result = await db.execute(sql)
            while result.nextset():
                pass
            return await result.fetchall() if result.description else []
    except psycopg.Error as exc:
        # The caller needs Postgres's message to fix its SQL. The log gets only the code: a message can hold private text.
        print("run_sql", type(exc).__name__, exc.sqlstate, file=sys.stderr, flush=True)
        raise ToolError(str(exc)) from None


if __name__ == "__main__":
    os.environ["PQM_AGENT_KEY"]  # stop here if it is missing, and not on the first call
    mcp = FastMCP("PQM database", auth=Key())
    mcp.tool(run_sql)
    # The host and origin check guards servers that trust whoever can reach localhost. This one asks for a key.
    asyncio.run(mcp.run_http_async(show_banner=False, stateless_http=True, host_origin_protection=False,
                                   uvicorn_config=dict(uds=sys.argv[1], access_log=False)))
