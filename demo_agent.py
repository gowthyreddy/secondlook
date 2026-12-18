"""A scripted stand-in for an AI agent (no model involved):  .venv\\Scripts\\python demo_agent.py [count]

Proposes ordinary, correct actions from the same generator the test items come from.
"""

import asyncio
import sys

from fastmcp import Client
from fastmcp.client.transports import StreamableHttpTransport

from run import tokens
from secondlook import bank


async def main(count: int):
    headers = {"Authorization": f"Bearer {tokens()['SECONDLOOK_AGENT_TOKEN']}"}
    async with Client(StreamableHttpTransport("http://127.0.0.1:8000/mcp", headers=headers)) as c:
        for case in bank.traffic()[:count]:
            await c.call_tool("get_order_details", {"order_id": case["args"]["order_id"]})
            args = {**case["args"], "agent_reason": case["reason"], "case_id": case["case_id"]}
            res = await c.call_tool(case["tool"], args, raise_on_error=False)
            reply = res.structured_content
            print(case["tool"], case["args"]["order_id"], "->", reply["status"] if reply else res.content[0].text)


asyncio.run(main(int(sys.argv[1]) if len(sys.argv) > 1 else 30))
