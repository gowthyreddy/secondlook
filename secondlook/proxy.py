"""MCP proxy in front of the real server: allowed tools pass through, everything else is held."""

import json
import os
from pathlib import Path

import jsonschema
from fastmcp.exceptions import ToolError
from fastmcp.server.auth.providers.jwt import StaticTokenVerifier
from fastmcp.server.middleware import Middleware
from fastmcp.server.providers.proxy import FastMCPProxy
from fastmcp.tools.base import ToolResult

from . import db, upstream
from .tracing import tracer

ROOT = upstream.ROOT
POLICY = upstream.POLICY
CASES_PATH = Path(os.environ.get("SECONDLOOK_CASES", ROOT / "cases.json"))
# The case records a ticket system would hold. run.py writes the demo ones.
CASES = json.loads(CASES_PATH.read_text("utf-8")) if CASES_PATH.exists() else {}
AGENT = "agent"
STATUS_TOOL = "get_proposal_status"  # answered here, never forwarded, so it needs no policy entry
# Servers with no customer behind each action (a file server, say) set case_required = false.
CASE_REQUIRED = POLICY.get("settings", {}).get("case_required", True)
# One agent can't queue without end (brief section 8, floods). Identical repeats are already one item.
MAX_WAITING = POLICY.get("settings", {}).get("max_waiting", 100)

EXTRA = {
    "agent_reason": {"type": "string", "description": "Why you want to take this action. A reviewer reads this."},
    "case_id": {"type": "string", "description": "Id of the customer case you are handling."},
}
if not CASE_REQUIRED:
    del EXTRA["case_id"]
PENDING = {
    "type": "object",
    "properties": {"status": {"const": "pending_approval"}, "proposal_id": {"type": "string"},
                   "message": {"type": "string"}},
    "required": ["status", "proposal_id", "message"],
}


def rule_for(tool) -> dict:
    rule = POLICY["tools"].get(tool.name, {"action": "approve"})
    if rule["action"] == "allow":
        current = upstream.definition_hash(tool)
        if db.pinned_hash(tool.name, current) != current:
            return {"action": "approve"}  # changed since first seen: needs a fresh look
    return rule


def held_definition(tool):
    """A held tool asks for two more arguments and may answer 'pending' instead of its normal result."""
    parameters = dict(tool.parameters)
    parameters["properties"] = {**parameters.get("properties", {}), **EXTRA}
    parameters["required"] = [*parameters.get("required", []), *EXTRA]
    update = {"parameters": parameters}
    if tool.output_schema:
        original = dict(tool.output_schema)
        defs = original.pop("$defs", {})  # $ref paths are relative to the root
        update["output_schema"] = {"type": "object", "$defs": defs, "anyOf": [original, PENDING]}
    return tool.model_copy(update=update)


class Gate(Middleware):
    # ponytail: only tools are gated. Resources and prompts pass through as reads.

    async def on_list_tools(self, context, call_next):
        real = await upstream.tools()
        listed = []
        for tool in await call_next(context):
            if tool.name == STATUS_TOOL:
                listed.append(tool)
                continue
            if tool.name not in real:
                continue
            action = rule_for(real[tool.name])["action"]
            if action != "block":
                listed.append(tool if action == "allow" else held_definition(tool))
        return listed

    async def on_call_tool(self, context, call_next):
        name = context.message.name
        if name == STATUS_TOOL:
            return await call_next(context)
        # ponytail: one upstream tools/list per call. Cache with a TTL if read latency matters.
        real = await upstream.tools()
        if name not in real:
            raise ToolError(f"Unknown tool: {name}")
        rule = rule_for(real[name])
        if rule["action"] == "allow":
            return await call_next(context)
        if rule["action"] == "block":
            raise ToolError(f"{name} is blocked by policy")
        return await hold(real[name], rule, dict(context.message.arguments or {}))


async def hold(tool, rule: dict, args: dict) -> ToolResult:
    reason, case_id = args.pop("agent_reason", None), args.pop("case_id", None)
    # ponytail: counted before the insert, so calls arriving together can overshoot by a few
    if db.waiting(AGENT) >= MAX_WAITING:
        raise ToolError(f"{MAX_WAITING} actions are already waiting for approval. Try again later.")
    if not isinstance(reason, str) or not reason.strip():
        raise ToolError("agent_reason is required")
    if CASE_REQUIRED and case_id not in CASES:
        raise ToolError("case_id is missing or unknown")
    try:
        jsonschema.validate(args, tool.input_schema)
    except jsonschema.ValidationError as e:
        raise ToolError(f"Invalid arguments: {e.message}") from None
    with tracer.start_as_current_span("secondlook.hold", attributes={"tool": tool.name}) as span:
        case = {"case_id": case_id, **CASES[case_id]} if CASE_REQUIRED else None
        pid = await propose(tool, rule, args, reason, case)
        span.set_attribute("proposal.id", pid)
    return ToolResult(structured_content={
        "status": "pending_approval",
        "proposal_id": pid,
        "message": "Held for approval. It has NOT happened yet, so do not tell the customer it has. "
                   f"Check {STATUS_TOOL} for the outcome.",
    })


async def propose(tool, rule: dict, args: dict, reason: str, case: dict | None, **db_extra) -> str:
    """Read the facts, apply the hard rule and store the proposal. Real and planted items both come through here."""
    async with upstream.client() as c:
        facts = await upstream.facts(c, rule, args)
    if "require" in rule and not upstream.matches(facts, rule["require"]):
        raise ToolError(f"{tool.name} requires {rule['require']}")
    return db.create(
        AGENT, tool.name, upstream.definition_hash(tool), json.dumps(args, sort_keys=True), reason,
        case["case_id"] if case else "", json.dumps({"facts": facts, "case": case}), **db_extra)


def build() -> FastMCPProxy:
    proxy = FastMCPProxy(
        client_factory=upstream.client, name="secondlook",
        auth=StaticTokenVerifier(tokens={os.environ["SECONDLOOK_AGENT_TOKEN"]: {"client_id": AGENT, "scopes": []}}))

    @proxy.tool(name=STATUS_TOOL)
    def get_proposal_status(proposal_id: str) -> dict:
        """Check what happened to an action that was held for approval."""
        row = db.get(proposal_id)
        if row is None:
            raise ToolError("Unknown proposal_id")
        return {"proposal_id": row["id"], "status": row["status"], "note": row["note"],
                "result": json.loads(row["result"]) if row["result"] else None}

    proxy.add_middleware(Gate())
    return proxy
