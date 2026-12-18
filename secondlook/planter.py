"""Plants test items. They go through the same path as real proposals and are stored as is_test."""

import logging
import random
import time

from fastmcp.exceptions import ToolError

from . import bank, checker, db, proxy, upstream

log = logging.getLogger("secondlook")
TRAFFIC_ORDERS = {c["args"]["order_id"] for c in bank.traffic()}


async def plant() -> str | None:
    """Create one test item, half of them correct (brief D12). Returns its id, or None if none could be made."""
    real = await upstream.tools()
    if not {bank.RETURN, bank.CANCEL} & real.keys():
        return None  # no test items for this server's tools
    kinds = [bank.GOOD] if random.random() < 0.5 else list(bank.MISTAKES)
    used, oldest = db.test_usage()
    for _ in range(8):
        case = bank.make(random.choice(kinds), random.Random(), used | TRAFFIC_ORDERS)
        if case is None or case["tool"] not in real:
            continue
        rule = proxy.rule_for(real[case["tool"]])
        if rule["action"] != "approve":
            continue
        reason = case["reason"]
        if checker.AGENT_MODEL:
            if not checker.agent_writes():
                log.warning("no test item: a real agent is in use and the app has no OPENAI_API_KEY to word one like it")
                return None
            try:
                reason = await checker.write_reason(
                    case["message"], case["args"]["order_id"], "delivered" if case["tool"] == bank.RETURN else "pending")
            except Exception as e:
                log.warning("no test item: the agent model failed: %s", e)
                return None  # a template reason among model-written ones would give it away
        try:
            # An age between the oldest waiting item and now, so a new timestamp doesn't stand out.
            return await proxy.propose(
                real[case["tool"]], rule, case["args"], reason,
                {k: case[k] for k in ("case_id", "customer_name", "message")},
                test=(case["correct"], case["kind"], case["source"]),
                created_at=random.uniform(oldest, time.time()))
        except ToolError:
            continue  # the order has changed since the dataset was written
    log.warning("could not plant a test item")
    return None
