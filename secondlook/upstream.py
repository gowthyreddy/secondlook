"""SecondLook's own connection to the real server, with its own credential. Nothing of the agent's is forwarded."""

import hashlib
import json
import os
import tomllib
from pathlib import Path

from fastmcp import Client
from fastmcp.client.transports import StdioTransport, StreamableHttpTransport
from fastmcp.exceptions import ToolError

ROOT = Path(__file__).resolve().parent.parent
POLICY = tomllib.loads(Path(os.environ.get("SECONDLOOK_POLICY", ROOT / "policy.toml")).read_text("utf-8"))
# A policy can name the server to start over stdio: [upstream] command = ["node", "server.js"].
COMMAND = POLICY.get("upstream", {}).get("command")
URL = os.environ.get("SECONDLOOK_UPSTREAM", "http://127.0.0.1:8001/mcp")
TOKEN = os.environ["SECONDLOOK_UPSTREAM_TOKEN"]


def client() -> Client:
    # A plain Client, not ProxyClient: ProxyClient forwards the caller's headers upstream.
    if COMMAND:
        # ponytail: starts the server for every connection (a few hundred ms). Keep one running if it matters.
        return Client(StdioTransport(COMMAND[0], COMMAND[1:], cwd=str(ROOT), keep_alive=False), timeout=30)
    return Client(StreamableHttpTransport(URL, headers={"Authorization": f"Bearer {TOKEN}"}), timeout=30)


def definition_hash(tool) -> str:
    parts = [tool.name, tool.description, tool.input_schema, tool.output_schema]
    return hashlib.sha256(json.dumps(parts, sort_keys=True).encode()).hexdigest()


async def tools() -> dict:
    async with client() as c:
        return {t.name: t for t in await c.list_tools()}


async def facts(c: Client, rule: dict, args: dict) -> dict | None:
    """What the action is about to touch. Raises ToolError if the server refuses the read."""
    if "facts_tool" not in rule:
        return None
    res = await c.call_tool(rule["facts_tool"], {k: args[k] for k in rule["facts_args"]}, raise_on_error=False)
    if res.is_error:
        raise ToolError(res.content[0].text)
    return res.structured_content


def matches(facts_now: dict | None, expected: dict | None) -> bool:
    return bool(expected) and facts_now is not None and all(facts_now.get(k) == v for k, v in expected.items())
