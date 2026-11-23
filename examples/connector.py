"""A complete connector. Copy to ~/.mote/connectors/<name>.py and it becomes the
MCP server <name>. Try it without the model:  mote mcp <name>
"""
import ssl
import urllib.request

import certifi

from mote.connector import run, tool

CERTS = ssl.create_default_context(cafile=certifi.where())


@tool
def fetch(url: str, max_chars: int = 4000) -> str:
    "Fetch a URL and return the start of its body as text."
    with urllib.request.urlopen(url, timeout=20, context=CERTS) as resp:
        return resp.read(max_chars * 4).decode(errors="replace")[:max_chars]


run()
