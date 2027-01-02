"""Claude side of PQM's Chrome native host. The extension reads the account; this stores new turns."""
import httpx

from chatgpt_native import Sync, serve
from collector import Writer


class ClaudeSync(Sync):
    provider = 'claude'
    title = 'Claude'
    site = 'claude.ai'
    source = 'claude-web'
    label = 'Claude in Chrome'


def main():
    with httpx.Client(timeout=60,trust_env=False) as client:
        serve(ClaudeSync(Writer(client)))
