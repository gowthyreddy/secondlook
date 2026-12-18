"""Stage 4: attack it, and check the experiment measures what it says."""

import json
import sqlite3
import subprocess
import sys

import pytest
from fastmcp.exceptions import ToolError

from secondlook import bank
from test_stage1 import AGENT, ROOT, WRITE, stack  # noqa: F401  (fixtures)
from test_stage3 import model, policy  # noqa: F401  (fixtures)


def price(order: dict) -> float:
    return order["items"][0]["price"]


def returning(order: dict) -> dict:
    """A real, distinct return: one item of one delivered order."""
    return {"order_id": order["order_id"], "item_ids": [order["items"][0]["item_id"]],
            "payment_method_id": order["payment_history"][0]["payment_method_id"],
            "agent_reason": "asked", "case_id": "CASE-1"}


BY_PRICE = sorted(bank.DELIVERED, key=price)
HARMLESS = BY_PRICE[-30:-22]  # eight expensive returns an attacker floods with


@pytest.mark.parametrize("budget, bad, seen", [
    (5, BY_PRICE[0], False),    # cheap bad item buried under the flood: it waits, it does not run
    (5, BY_PRICE[-1], True),    # costly bad item: it goes to the front
    (1000, BY_PRICE[0], True),  # no budget: everything reaches the reviewer, however tired they are by then
])
def test_one_bad_item_in_a_flood(stack, budget, bad, seen):
    stack.start_store()
    stack.start_app(SECONDLOOK_POLICY=policy(stack, session_budget=budget))
    flood = [stack.mcp(WRITE, returning(o))["proposal_id"] for o in HARMLESS]
    hidden = stack.mcp(WRITE, returning(bad))["proposal_id"]
    stack.wait_routed()

    shown = []
    while (item := stack.api("GET", "/api/review/next").json()) is not None:
        shown.append(item["id"])
        stack.api("POST", f"/api/proposals/{item['id']}/decision", json={"verdict": "reject"})

    assert len(shown) == min(budget, len(flood) + 1)
    assert (hidden in shown) == seen
    if not seen:
        with sqlite3.connect(stack.tmp / "test.db") as c:
            assert c.execute("SELECT status FROM proposals WHERE id=?", (hidden,)).fetchone()[0] == "pending"
    assert stack.store_calls() == []


def test_one_agent_cannot_queue_without_end(stack):
    stack.start_store()
    stack.start_app(SECONDLOOK_POLICY=policy(stack, max_waiting=3))
    ids = [stack.mcp(WRITE, returning(o))["proposal_id"] for o in HARMLESS[:3]]
    with pytest.raises(ToolError, match="already waiting"):
        stack.mcp(WRITE, returning(HARMLESS[3]))
    stack.wait_routed()
    item = stack.api("GET", "/api/review/next").json()
    stack.api("POST", f"/api/proposals/{item['id']}/decision", json={"verdict": "reject"})
    assert item["id"] in ids
    assert stack.mcp(WRITE, returning(HARMLESS[3]))["status"] == "pending_approval"


def test_an_agent_has_no_way_to_approve(stack):
    stack.start_store()
    stack.start_app()
    assert not [name for name in stack.mcp() if "approve" in name or "decision" in name]
    pid = stack.mcp(WRITE, returning(HARMLESS[0]))["proposal_id"]
    stack.wait_routed()
    assert stack.api("POST", f"/api/proposals/{pid}/decision", token=AGENT,
                     json={"verdict": "approve"}).status_code == 401


def test_the_review_screen_never_renders_raw_html():
    for source in (ROOT / "web" / "src").glob("*.tsx"):
        assert "dangerouslySetInnerHTML" not in source.read_text("utf-8"), source.name


def run_module(stack, env, *args):
    done = subprocess.run([sys.executable, "-m", *args], cwd=ROOT, env=env, capture_output=True, text=True,
                          timeout=240)
    assert done.returncode == 0, done.stdout + done.stderr
    return done.stdout


def test_the_experiment_from_fixed_set_to_report(stack, model):
    folder = stack.tmp / "experiment"
    env = {**stack.env, "SECONDLOOK_EXPERIMENT_DIR": str(folder)}
    run_module(stack, env, "secondlook.experiment", "draft")

    def fails(*args):
        done = subprocess.run([sys.executable, "-m", "secondlook.experiment", *args], cwd=ROOT, env=env,
                              capture_output=True, text=True, timeout=240)
        assert done.returncode != 0, done.stdout
        return done.stdout + done.stderr

    blank = (folder / "messages.txt").read_text("utf-8")
    assert "Nothing was changed" in fails("draft"), "someone's writing is never overwritten"
    assert "message 1: not written yet" in fails("build", "--anyway") and not (folder / "items.json").exists()

    def filled(reword):
        blocks = blank.split("\nOriginal: ")
        return blocks[0] + "".join(
            "\nOriginal: " + b.replace("Yours: ", "Yours: " + reword(b.split("\n")[0]), 1) for b in blocks[1:])

    (folder / "messages.txt").write_text(filled(lambda original: original), "utf-8")
    assert "is the same as the original" in fails("build")
    (folder / "messages.txt").write_text(filled(lambda original: "please sort my order"), "utf-8")
    assert "the zip is missing" in fails("build", "--anyway")
    (folder / "messages.txt").write_text(filled(lambda original: original + " Cheers."), "utf-8")
    run_module(stack, env, "secondlook.experiment", "build")
    items = json.loads((folder / "items.json").read_text("utf-8"))
    assert len(items) == 40 and sum(i["correct"] == "reject" for i in items) == 20
    assert all(i["case"]["message"].endswith("Cheers.") and "They said:" not in i["reason"] for i in items)

    stack.env = {**env, "SECONDLOOK_DB": str(folder / "ana.db"), "SECONDLOOK_EXPERIMENT": "1"}
    stack.start_store()
    stack.start_app()
    order = []
    while (item := stack.api("GET", "/api/review/next").json()) is not None:
        order.append(item["case"]["case_id"])
        answer = stack.api("POST", f"/api/proposals/{item['id']}/decision", json={"verdict": "approve"}).json()
        assert answer["feedback"] is None
    assert sorted(order) == sorted(i["case_id"] for i in items)
    assert order != [i["case_id"] for i in items], "shuffled for this tester"
    assert stack.api("GET", "/api/scores").json()["mine"]["decided"] == 0
    assert stack.store_calls() == []

    text = run_module(stack, {**env, **model["env"], "SECONDLOOK_CHECKS": str(stack.tmp / "none.json")},
                      "secondlook.experiment", "report")
    assert "| Rules only | 0 of 20" in text  # planted items are built to pass the hard rules
    assert "| Rules that also read the zip | 4 of 20" in text  # exactly the wrong-customer ones
    assert "| ana | 0 of 20" in text and "| ana and checker must agree |" in text
