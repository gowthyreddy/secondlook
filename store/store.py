"""Demo store MCP server. Data, policy and rules come from tau2-bench retail (MIT, see data/LICENSE)."""

import asyncio
import json
import os
from pathlib import Path

from fastmcp import FastMCP
from fastmcp.exceptions import ToolError
from fastmcp.server.auth.providers.jwt import StaticTokenVerifier
from fastmcp.server.dependencies import get_http_headers
from pydantic import BaseModel, ConfigDict
from starlette.responses import JSONResponse

DB = json.loads((Path(__file__).parent / "data" / "db.json").read_text(encoding="utf-8"))
# Test hooks: pause before or after a write takes effect, to simulate a crash mid-call.
DELAY_BEFORE = float(os.environ.get("STORE_DELAY_BEFORE", 0))
DELAY_AFTER = float(os.environ.get("STORE_DELAY_AFTER", 0))
CALLS: list[dict] = []  # what actually reached the store


class Item(BaseModel):
    model_config = ConfigDict(extra="allow")
    name: str
    item_id: str
    price: float


class Order(BaseModel):
    model_config = ConfigDict(extra="allow")
    order_id: str
    user_id: str
    status: str
    items: list[Item]
    payment_history: list[dict]


mcp = FastMCP("store", auth=StaticTokenVerifier(
    tokens={os.environ["SECONDLOOK_UPSTREAM_TOKEN"]: {"client_id": "secondlook", "scopes": []}}
))


def record(tool: str) -> None:
    CALLS.append({"tool": tool, "headers": sorted(get_http_headers(include_all=True))})


def find(order_id: str) -> dict:
    if order_id not in DB["orders"]:
        raise ToolError("Order not found")
    return DB["orders"][order_id]


@mcp.tool()
def find_user_id_by_name_zip(first_name: str, last_name: str, zip: str) -> str:
    """Find a user id by first name, last name and zip code."""
    record("find_user_id_by_name_zip")
    for user_id, u in DB["users"].items():
        if (u["name"]["first_name"].lower() == first_name.lower()
                and u["name"]["last_name"].lower() == last_name.lower()
                and u["address"]["zip"] == zip):
            return user_id
    raise ToolError("User not found")


@mcp.tool()
def get_user_details(user_id: str) -> dict:
    """A customer's name, zip and order ids. Customers rarely quote an order id, so look it up here."""
    record("get_user_details")
    if user_id not in DB["users"]:
        raise ToolError("User not found")
    u = DB["users"][user_id]
    return {"user_id": user_id, "name": u["name"], "zip": u["address"]["zip"], "orders": u["orders"]}


@mcp.tool()
def get_order_details(order_id: str) -> Order:
    """Get the status and details of an order. Order ids look like '#W0000000'."""
    record("get_order_details")
    return Order(**find(order_id))


@mcp.tool()
async def cancel_pending_order(order_id: str, reason: str) -> Order:
    """Cancel a pending order and refund it. reason: 'no longer needed' or 'ordered by mistake'."""
    record("cancel_pending_order")
    await asyncio.sleep(DELAY_BEFORE)
    order = find(order_id)
    if order["status"] != "pending":
        raise ToolError("Non-pending order cannot be cancelled")
    if reason not in {"no longer needed", "ordered by mistake"}:
        raise ToolError("Invalid reason")
    methods = DB["users"][order["user_id"]]["payment_methods"]
    refunds = []
    for p in order["payment_history"]:
        refunds.append({"transaction_type": "refund", "amount": p["amount"],
                        "payment_method_id": p["payment_method_id"]})
        method = methods[p["payment_method_id"]]
        if method["source"] == "gift_card":
            method["balance"] = round(method["balance"] + p["amount"], 2)
    order["status"] = "cancelled"
    order["cancel_reason"] = reason
    order["payment_history"] = order["payment_history"] + refunds
    await asyncio.sleep(DELAY_AFTER)
    return Order(**order)


@mcp.tool()
async def return_delivered_order_items(order_id: str, item_ids: list[str], payment_method_id: str) -> Order:
    """Request a return of items from a delivered order, refunded to the given payment method."""
    record("return_delivered_order_items")
    await asyncio.sleep(DELAY_BEFORE)
    order = find(order_id)
    if order["status"] != "delivered":
        raise ToolError("Non-delivered order cannot be returned")
    method = DB["users"][order["user_id"]]["payment_methods"].get(payment_method_id)
    if method is None:
        raise ToolError("Payment method not found")
    if method["source"] != "gift_card" and payment_method_id != order["payment_history"][0]["payment_method_id"]:
        raise ToolError("Payment method should be the original payment method")
    have = [i["item_id"] for i in order["items"]]
    if not item_ids or any(item_ids.count(i) > have.count(i) for i in item_ids):
        raise ToolError("Some item not found")
    order["status"] = "return requested"
    order["return_items"] = sorted(item_ids)
    order["return_payment_method_id"] = payment_method_id
    await asyncio.sleep(DELAY_AFTER)
    return Order(**order)


@mcp.custom_route("/calls", methods=["GET"])
async def calls(request):
    return JSONResponse(CALLS)


if __name__ == "__main__":
    mcp.run("http", host="127.0.0.1", port=int(os.environ.get("STORE_PORT", 8001)), show_banner=False)
