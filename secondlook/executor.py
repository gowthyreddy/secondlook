"""Runs approved proposals. Never retries a write: an unclear outcome is looked up, not repeated."""

import asyncio
import json
import logging
import time

from fastmcp.exceptions import ToolError

from . import db, upstream
from .proxy import POLICY
from .tracing import tracer

ACTOR = "executor"
log = logging.getLogger("secondlook")


def watched(rule: dict, facts: dict | None):
    keys = rule.get("watch")
    return facts if facts is None or not keys else {k: facts.get(k) for k in keys}


async def execute(row) -> None:
    pid, rule, args = row["id"], POLICY["tools"].get(row["tool"], {}), json.loads(row["args"])
    # A failure to connect or read leaves the row 'approved' for the next cycle: nothing was written yet.
    async with upstream.client() as c:
        tool = {t.name: t for t in await c.list_tools()}.get(row["tool"])
        if tool is None or upstream.definition_hash(tool) != row["tool_hash"]:
            db.move(pid, "approved", "stale", ACTOR, "tool definition changed")
            return
        try:
            now = await upstream.facts(c, rule, args)
        except ToolError as e:
            db.move(pid, "approved", "stale", ACTOR, f"facts can no longer be read: {e}")
            return
        if watched(rule, now) != watched(rule, json.loads(row["snapshot"])["facts"]):
            db.move(pid, "approved", "stale", ACTOR, "facts changed since the reviewer saw them")
            return
        # ponytail: a change between this check and the write slips through. Only the server can close
        # that gap, with version-checked writes.

        if not db.move(pid, "approved", "executing", ACTOR):
            return
        try:
            res = await c.call_tool(row["tool"], args, raise_on_error=False)
        except Exception as e:
            db.move(pid, "executing", "outcome_unknown", ACTOR, f"no answer from the server: {e!r}")
            return
        if not res.is_error:
            db.move(pid, "executing", "succeeded", ACTOR, result=json.dumps(res.structured_content))
        elif upstream.matches(await upstream.facts(c, rule, args), rule.get("done_when")):
            db.move(pid, "executing", "succeeded", ACTOR, "server reported an error but the change is there")
        else:
            db.move(pid, "executing", "failed", ACTOR, res.content[0].text)


async def reconcile(row) -> None:
    """Look up an unclear outcome. Not finding the change proves nothing (it may still be in flight)."""
    rule = POLICY["tools"].get(row["tool"], {})
    if "done_when" not in rule:
        return
    async with upstream.client() as c:
        now = await upstream.facts(c, rule, json.loads(row["args"]))
    # ponytail: assumes the change was ours. Someone else making the same change looks identical.
    if upstream.matches(now, rule["done_when"]):
        db.move(row["id"], "outcome_unknown", "succeeded", ACTOR, "confirmed by looking it up")


async def run(interval: float) -> None:
    # One app instance (brief D5), so anything still 'executing' at startup was interrupted.
    for row in db.rows("executing"):
        db.move(row["id"], "executing", "outcome_unknown", ACTOR, "app stopped during execution")
    while True:
        for row in db.rows("pending"):
            if row["expires_at"] <= time.time():
                db.move(row["id"], "pending", "expired", ACTOR)
        for status, handle in (("approved", execute), ("outcome_unknown", reconcile)):
            for row in db.rows(status):
                try:
                    with tracer.start_as_current_span(f"secondlook.{handle.__name__}",
                                                      attributes={"proposal.id": row["id"], "tool": row["tool"]}):
                        await handle(row)
                except Exception:
                    log.exception("proposal %s", row["id"])
        await asyncio.sleep(interval)
