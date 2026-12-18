"""Decides who needs to see each proposal, by expected cost, and records why (brief D14, D20)."""

import asyncio
import json
import logging
import random
from collections import Counter

from . import checker, db, scores
from .proxy import POLICY
from .tracing import tracer

log = logging.getLogger("secondlook")
# A policy file may leave any of these out. policy.toml says what each one means.
SETTINGS = {"review_cost": 0.50, "auto_limit": 500, "second_review_cost": 10, "bad_rate": 0.02,
            "audit_rate": 0.10, "min_calibration": 100, "session_budget": 40} | POLICY.get("routing", {})
BUDGET = SETTINGS["session_budget"]


def money_at_risk(rule: dict, args: dict, facts: dict | None) -> float | None:
    spec = rule.get("amount")
    if not spec or facts is None:
        return None
    rows = facts[spec["list"]]
    if "only" in spec:  # just the rows the call names, counting repeats
        wanted, chosen = Counter(args[spec["only"]]), []
        for row in rows:
            if wanted[row[spec["key"]]] > 0:
                wanted[row[spec["key"]]] -= 1
                chosen.append(row)
        rows = chosen
    return round(sum(row[spec["value"]] for row in rows), 2)


def second_review_worth_it(p: float, amount: float | None, miss: float) -> bool:
    """Would what one reviewer lets through cost more than asking another?"""
    return amount is not None and p * amount * miss > SETTINGS["second_review_cost"]


def choose(rule: dict, amount: float | None, p: float | None, miss: float) -> tuple[str, str, int]:
    """(new status, reason, reviewers needed). Fixed limits come before anything a model says."""
    reviewers = 2 if second_review_worth_it(p if p is not None else SETTINGS["bad_rate"], amount, miss) else 1
    who = "two people" if reviewers == 2 else "a person"

    def ask(why: str):
        return "pending", f"{who}: {why}", reviewers

    if amount is None:
        return ask("the money at risk is unknown")
    if rule.get("irreversible"):
        return ask("this can't be undone")
    if amount > SETTINGS["auto_limit"]:
        return ask(f"${amount:,.2f} is above the fixed limit of ${SETTINGS['auto_limit']:,}")
    if p is None:
        return ask("there is no calibrated check")
    loss = f"expected loss ${p * amount:.2f}"
    if p * amount >= SETTINGS["review_cost"]:
        return ask(f"{loss} is at least the ${SETTINGS['review_cost']:.2f} a review costs")
    if random.random() < SETTINGS["audit_rate"]:
        return ask(f"spot check ({loss} would have allowed auto-approval)")
    return "approved", f"auto-approved: {loss} is below the ${SETTINGS['review_cost']:.2f} a review costs", 1


async def route(row) -> None:
    rule = POLICY["tools"].get(row["tool"], {"action": "approve"})
    snapshot, args = json.loads(row["snapshot"]), json.loads(row["args"])
    amount = money_at_risk(rule, args, snapshot["facts"])
    # With no amount a person reviews it whatever a model thinks, so don't send the data anywhere.
    result = None if amount is None else await checker.check(
        checker.payload(rule, row["tool"], args, row["reason"], snapshot["case"], snapshot["facts"]))
    p = None
    if result:
        p = checker.real_world_probability(result["score"], SETTINGS["bad_rate"], SETTINGS["min_calibration"])
        result["p_bad"] = p
    to, why, reviewers = choose(rule, amount, p, scores.estimated_miss(db.decisions()))
    expected = None if amount is None else amount * (p if p is not None else SETTINGS["bad_rate"])
    db.route(row["id"], to, why, expected, reviewers, result)


async def run(interval: float) -> None:
    while True:
        for row in db.rows("proposed"):
            try:
                with tracer.start_as_current_span("secondlook.route", attributes={"proposal.id": row["id"]}):
                    await route(row)
            except Exception:
                log.exception("could not route %s", row["id"])
                db.route(row["id"], "pending", "a person: routing failed, see the log", None, 1, None)
        await asyncio.sleep(interval)
