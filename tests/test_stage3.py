"""Stage 3 "Done when" checks. The model is a fake local server: these test the routing, not a real model."""

import asyncio
import json
import random
import sqlite3
import subprocess
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from types import SimpleNamespace

import pytest
from fastmcp import Client
from fastmcp.client.transports import StreamableHttpTransport

from secondlook import bank, checker
from test_stage1 import AGENT, HELD, ROOT, WRITE, running, stack  # noqa: F401  (fixtures)

PRICE = next(i["price"] for i in bank.ORDERS["#W7303089"]["items"] if i["item_id"] == "7381052709")
CANCEL = {"order_id": next(o["order_id"] for o in bank.PENDING), "reason": "no longer needed",
          "agent_reason": "asked", "case_id": "CASE-1"}
REASON = "The customer asked for this."


@pytest.fixture
def model():
    """A fake OpenAI endpoint. state["score"] is the probability it reports."""
    state = {"score": 0.01, "requests": []}

    class Handler(BaseHTTPRequestHandler):
        def do_POST(self):
            body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
            state["requests"].append(body)
            content = (json.dumps({"customer_asked": "x", "call_does": "x", "differences": "none",
                                   "probability_wrong": state["score"]})
                       if "response_format" in body else REASON)
            reply = json.dumps({"choices": [{"message": {"role": "assistant", "content": content}}],
                                "usage": {"prompt_tokens": 1000, "completion_tokens": 100}}).encode()
            self.send_response(200)
            self.send_header("Content-Length", str(len(reply)))
            self.end_headers()
            self.wfile.write(reply)

        def log_message(self, *args):
            pass

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    state["env"] = {"OPENAI_BASE_URL": f"http://127.0.0.1:{server.server_port}", "OPENAI_API_KEY": "fake"}
    yield state
    server.shutdown()


def calibrate(path, count=100):
    """Saved results in which low scores were fine and high scores were wrong."""
    records, rows = {}, []
    for i in range(count * 2):
        bad = i >= count
        records[f"example-{i}"] = {"model": checker.MODEL, "prompt_version": checker.PROMPT_VERSION,
                                   "score": 0.9 if bad else 0.01}
        rows.append({"key": f"example-{i}", "bad": bad, "kind": "x"})
    path.write_text(json.dumps({"records": records, "calibration": rows}))


def policy(s, **routing):
    text = (ROOT / "policy.toml").read_text("utf-8")
    for name, value in routing.items():
        line = next(l for l in text.splitlines() if l.startswith(name + " ="))
        text = text.replace(line, f"{name} = {value}")
    path = s.tmp / "policy.toml"
    path.write_text(text, "utf-8")
    return str(path)


def start(s, env=None, **routing):
    s.start_store()
    s.start_app(SECONDLOOK_POLICY=policy(s, **{"audit_rate": 0, **routing}), **(env or {}))


def query(s, sql, *args):
    s.wait_routed()
    with sqlite3.connect(s.tmp / "test.db") as c:
        return c.execute(sql, args).fetchall()


def state(s, pid):
    return query(s, "SELECT status, route, reviewers FROM proposals WHERE id=?", pid)[0]


@pytest.mark.parametrize("env", [
    {},                                                                   # no key at all
    {"OPENAI_API_KEY": "fake", "OPENAI_BASE_URL": "http://127.0.0.1:9"},  # key set, API unreachable
])
def test_without_the_api_every_risky_proposal_goes_to_a_person(stack, env):
    calibrate(stack.tmp / "checks.json")
    start(stack, env)
    for pid in (stack.mcp(WRITE, HELD)["proposal_id"], stack.mcp("cancel_pending_order", CANCEL)["proposal_id"]):
        status, why, _ = state(stack, pid)
        assert status == "pending" and why.startswith("a person:"), why
    assert stack.store_calls() == [] and stack.store_calls("cancel_pending_order") == []


def test_confident_check_auto_approves_only_what_it_may(stack, model):
    calibrate(stack.tmp / "checks.json")
    start(stack, model["env"])
    refund = stack.mcp(WRITE, HELD)["proposal_id"]
    stack.wait_status(refund, "succeeded")
    assert state(stack, refund)[1].startswith("auto-approved: expected loss $")
    assert len(stack.store_calls()) == 1
    saved = query(stack, "SELECT score, p_bad, cost_usd FROM checker_results WHERE proposal_id=?", refund)[0]
    assert saved[0] == 0.01 and saved[1] < 0.01 and saved[2] == pytest.approx((1000 * 0.75 + 100 * 4.5) / 1e6)
    sent = json.loads(model["requests"][0]["messages"][1]["content"])
    assert "payment_history" not in sent["record"], "only what the check needs is sent"

    cancel = stack.mcp("cancel_pending_order", CANCEL)["proposal_id"]
    assert state(stack, cancel)[:2] == ("pending", "a person: this can't be undone")


def test_above_the_fixed_limit_is_never_auto_approved(stack, model):
    calibrate(stack.tmp / "checks.json")
    model["score"] = 0.0
    start(stack, model["env"], auto_limit=int(PRICE) - 1, review_cost=1000000)
    status, why, _ = state(stack, stack.mcp(WRITE, HELD)["proposal_id"])
    assert status == "pending" and "above the fixed limit" in why
    assert stack.store_calls() == []


def test_a_suspicious_check_goes_to_a_person(stack, model):
    calibrate(stack.tmp / "checks.json")
    model["score"] = 0.9
    start(stack, model["env"])
    status, why, _ = state(stack, stack.mcp(WRITE, HELD)["proposal_id"])
    assert status == "pending" and "at least the $0.50" in why


def test_items_wait_when_the_budget_runs_out(stack):
    start(stack, session_budget=1)
    ids = {stack.mcp(WRITE, HELD)["proposal_id"], stack.mcp("cancel_pending_order", CANCEL)["proposal_id"]}
    stack.wait_routed()
    shown = stack.next()
    assert shown["id"] in ids
    assert stack.decide(shown["id"], "reject").status_code == 200
    assert stack.next() is None
    assert stack.api("GET", "/api/review/budget").json() == {"used": 1, "limit": 1}
    time.sleep(1)  # several router and executor cycles
    (other,) = ids - {shown["id"]}
    assert stack.status(other) == "pending"
    assert stack.store_calls() == [] and stack.store_calls("cancel_pending_order") == []
    assert all(row[0] for row in query(stack, "SELECT route FROM proposals WHERE is_test=0")), "every choice has a reason"


def test_the_most_expensive_items_go_first_when_short_of_budget(stack):
    start(stack, session_budget=1)
    ids = [stack.mcp(WRITE, HELD)["proposal_id"], stack.mcp("cancel_pending_order", CANCEL)["proposal_id"]]
    dearest = query(stack, "SELECT id FROM proposals ORDER BY expected_loss DESC LIMIT 1")[0][0]
    assert dearest in ids and stack.next()["id"] == dearest


def test_a_high_risk_item_needs_two_different_people(stack):
    stack.start_store()
    stack.start_app(SECONDLOOK_POLICY=policy(stack, second_review_cost=0.01), SECONDLOOK_REVIEWERS="alice=alice-token")
    pid = stack.mcp(WRITE, HELD)["proposal_id"]
    assert state(stack, pid)[2] == 2 and state(stack, pid)[1].startswith("two people:")
    assert stack.next()["id"] == pid
    assert stack.decide(pid).json() == {"feedback": None, "needs_second": True}
    assert stack.next() is None, "the first approver is not asked again"
    assert stack.decide(pid).status_code == 409
    time.sleep(0.6)
    assert stack.store_calls() == []
    assert stack.next("alice-token")["id"] == pid
    assert stack.decide(pid, token="alice-token").json()["needs_second"] is False
    stack.wait_status(pid, "succeeded")
    assert len(stack.store_calls()) == 1


def test_evaluate_then_replay_without_a_key(stack, model):
    start(stack, model["env"])
    env = {**stack.env, **model["env"]}
    subprocess.run([sys.executable, "-m", "secondlook.evaluate", "10"], env=env, cwd=ROOT, check=True, timeout=300)
    saved = json.loads((stack.tmp / "checks.json").read_text())
    assert len(saved["calibration"]) == 10 and len(saved["records"]) == 40
    assert sum(row["bad"] for row in saved["calibration"]) == 5

    calls = len(model["requests"])
    subprocess.run([sys.executable, "-m", "secondlook.evaluate", "10"], env=env, cwd=ROOT, check=True, timeout=300)
    assert len(model["requests"]) == calls, "nothing is paid for twice"

    # A fresh start with no key: the demo's own requests find their saved results.
    case = bank.traffic()[0]
    stack.stop_app()
    cases = stack.tmp / "cases.json"
    cases.write_text(json.dumps(bank.case_records([case])))
    stack.start_app(SECONDLOOK_CASES=str(cases))
    pid = stack.mcp(case["tool"], {**case["args"], "agent_reason": case["reason"],
                                   "case_id": case["case_id"]})["proposal_id"]
    assert query(stack, "SELECT replayed FROM checker_results WHERE proposal_id=?", pid) == [(1,)]
    assert len(model["requests"]) == calls
    report = stack.api("GET", "/api/checker").json()
    assert len(report["examples"]) == 10 and report["live"] is False


def test_planted_reasons_come_from_the_agents_model(stack, model):
    stack.start_store()
    stack.start_app(SECONDLOOK_TEST_RATE="1", SECONDLOOK_AGENT_MODEL="some-model", **model["env"])
    stack.mcp(WRITE, HELD)
    item = stack.next()
    assert item["reason"] == REASON
    asked = model["requests"][-1]["messages"]
    status = "delivered" if item["tool"] == bank.RETURN else "pending"
    assert f"{status} order {item['args']['order_id']}" in asked[0]["content"]
    # The writer must not see the items, or it could put the planted mistake into the reason.
    sent = json.dumps(asked)
    assert all(i["item_id"] not in sent for i in bank.ORDERS[item["args"]["order_id"]]["items"])


def test_no_test_item_is_planted_that_could_not_be_worded_like_the_agents(stack):
    stack.start_store()
    stack.start_app(SECONDLOOK_TEST_RATE="1", SECONDLOOK_AGENT_MODEL="some-model")  # no key
    pid = stack.mcp(WRITE, HELD)["proposal_id"]
    assert stack.next()["id"] == pid, "the real item, not a template-worded test"


def test_a_second_server_needs_only_a_policy_file(stack):
    folder = stack.tmp / "notes"
    folder.mkdir()
    path = stack.tmp / "notes.toml"
    command = json.dumps([sys.executable, str(ROOT / "tests" / "notes_server.py"), str(folder)])
    path.write_text(f"[upstream]\ncommand = {command}\n[settings]\ncase_required = false\n"
                    '[tools.list_notes]\naction = "allow"\n', "utf-8")
    stack.start_app(SECONDLOOK_POLICY=str(path), SECONDLOOK_TEST_RATE="1")

    assert "case_id" not in stack.mcp()["write_note"].input_schema["properties"]
    args = {"name": "a.txt", "text": "hello", "agent_reason": "asked to"}
    pid = stack.mcp("write_note", args)["proposal_id"]
    assert state(stack, pid)[:2] == ("pending", "a person: the money at risk is unknown")
    assert list(folder.iterdir()) == []
    item = stack.next()  # no test items exist for this server, so the real one is shown
    assert item["id"] == pid and item["case"] is None
    assert stack.decide(pid).status_code == 200
    stack.wait_status(pid, "succeeded")
    assert (folder / "a.txt").read_text("utf-8") == "hello"


FILESYSTEM = ROOT / "servers/node_modules/@modelcontextprotocol/server-filesystem/dist/index.js"


@pytest.mark.skipif(not FILESYSTEM.exists(), reason="see policy.files.toml for the npm install")
def test_the_official_filesystem_server_behind_the_shipped_policy(stack):
    folder, outside = stack.tmp / "sandbox", stack.tmp / "secret.txt"
    folder.mkdir()
    outside.write_text("secret")
    (folder / "old.txt").write_text("already here")
    text = (ROOT / "policy.files.toml").read_text("utf-8")
    assert '"sandbox"]' in text
    path = stack.tmp / "files.toml"
    path.write_text(text.replace('"sandbox"]', json.dumps(str(folder)) + "]"), "utf-8")
    stack.start_app(SECONDLOOK_POLICY=str(path))

    tools = stack.mcp()
    assert "agent_reason" in tools["write_file"].input_schema["properties"]
    assert "agent_reason" not in tools["read_text_file"].input_schema["properties"]
    read = stack.mcp("read_text_file", {"path": str(folder / "old.txt")})
    assert read["content"] == "already here"
    with pytest.raises(Exception, match="(?i)denied|outside"):
        stack.mcp("read_text_file", {"path": str(outside)})

    # This server widens its folders when a client offers MCP "roots". An agent's offer must not reach it.
    async def read_with_roots():
        transport = StreamableHttpTransport(stack.url + "/mcp", headers={"Authorization": f"Bearer {AGENT}"})
        async with Client(transport, roots=[stack.tmp.as_uri()]) as c:
            await c.call_tool("read_text_file", {"path": str(outside)})

    with pytest.raises(Exception, match="(?i)denied|outside"):
        asyncio.run(read_with_roots())

    new = folder / "new.txt"
    pid = stack.mcp("write_file", {"path": str(new), "content": "hello", "agent_reason": "asked to"})["proposal_id"]
    assert state(stack, pid)[:2] == ("pending", "a person: the money at risk is unknown")
    assert not new.exists()
    assert stack.next()["id"] == pid and stack.decide(pid).status_code == 200
    stack.wait_status(pid, "succeeded")
    assert new.read_text("utf-8") == "hello"


def test_a_routing_error_goes_to_a_person(stack):
    path = stack.tmp / "broken.toml"
    path.write_text((ROOT / "policy.toml").read_text("utf-8").replace('value = "price"', 'value = "cost"'), "utf-8")
    stack.start_store()
    stack.start_app(SECONDLOOK_POLICY=str(path))
    pid = stack.mcp(WRITE, HELD)["proposal_id"]
    assert state(stack, pid)[:2] == ("pending", "a person: routing failed, see the log")
    assert stack.next()["id"] == pid and stack.decide(pid).status_code == 200
    stack.wait_status(pid, "succeeded")


def test_limits_beat_any_probability():
    from secondlook import router

    router.SETTINGS = {**router.SETTINGS, "audit_rate": 0.0}
    assert router.choose({}, router.SETTINGS["auto_limit"] + 0.01, 0.0, 0.2)[0] == "pending"
    assert router.choose({"irreversible": True}, 1.0, 0.0, 0.2)[0] == "pending"
    assert router.choose({}, None, 0.0, 0.2)[0] == "pending"
    assert router.choose({}, 100.0, None, 0.2)[0] == "pending"
    assert router.choose({}, 100.0, 0.001, 0.2)[0] == "approved"
    router.SETTINGS["audit_rate"] = 1.0
    assert router.choose({}, 100.0, 0.001, 0.2)[1].startswith("a person: spot check")


def test_amount_counts_only_the_items_named():
    from secondlook import router

    facts = {"items": [{"item_id": "a", "price": 10.0}, {"item_id": "a", "price": 10.0}, {"item_id": "b", "price": 5.0}]}
    only = {"amount": {"list": "items", "value": "price", "only": "ids", "key": "item_id"}}
    assert router.money_at_risk(only, {"ids": ["a"]}, facts) == 10
    assert router.money_at_risk(only, {"ids": ["a", "a", "b"]}, facts) == 25
    assert router.money_at_risk({"amount": {"list": "items", "value": "price"}}, {}, facts) == 25
    assert router.money_at_risk({}, {}, facts) is None


def test_calibration_never_decreases_and_allows_for_rare_mistakes(tmp_path, monkeypatch):
    random.seed(0)
    pairs = [(s := random.random(), random.random() < s) for _ in range(300)]
    curve = checker.calibrator(pairs)
    values = [curve(i / 100) for i in range(101)]
    assert values == sorted(values) and 0 < values[0] < values[-1] < 1

    calibrate(tmp_path / "checks.json")
    monkeypatch.setattr(checker, "SAVED_PATH", tmp_path / "checks.json")
    assert checker.real_world_probability(0.9, 0.5, 100) == pytest.approx(100.5 / 101)
    assert checker.real_world_probability(0.9, 0.02, 100) < checker.real_world_probability(0.9, 0.5, 100)
    assert checker.real_world_probability(0.9, 0.02, 500) is None, "too few examples to say"


def test_an_agent_can_get_from_a_customers_message_to_their_order(running):
    """Customers give a name and zip, not an order id."""
    case = bank.traffic()[0]
    order = bank.ORDERS[case["args"]["order_id"]]
    first, last = case["customer_name"].split(" ", 1)
    zip_code = bank.USERS[order["user_id"]]["address"]["zip"]
    found = running.mcp("find_user_id_by_name_zip", {"first_name": first, "last_name": last, "zip": zip_code})
    assert found["result"] == order["user_id"]
    details = running.mcp("get_user_details", {"user_id": order["user_id"]})
    assert order["order_id"] in details["orders"]


def test_agent_loop_feeds_tool_results_back(monkeypatch):
    import agent

    replies = [{"role": "assistant", "content": None, "tool_calls": [
        {"id": "1", "type": "function", "function": {"name": "get_order_details", "arguments": '{"order_id": "#W1"}'}}]},
        {"role": "assistant", "content": "It is waiting for approval."}]
    seen = []

    async def chat(body):
        seen.append(body["messages"][-1])
        return {"choices": [{"message": replies[len(seen) - 1]}]}

    class Mcp:
        async def call_tool(self, name, args, raise_on_error):
            return SimpleNamespace(structured_content={"status": "delivered"}, content=[])

    monkeypatch.setattr(checker, "chat", chat)
    run = asyncio.run(agent.handle(Mcp(), [], {"case_id": "CASE-1", "message": "hi"}))
    assert run["reply"] == "It is waiting for approval." and len(run["calls"]) == 1
    assert seen[1] == {"role": "tool", "tool_call_id": "1", "content": '{"status": "delivered"}'}
