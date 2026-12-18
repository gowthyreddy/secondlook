"""Stage 1 "Done when" checks. Each runs the real store and app as separate processes."""

import asyncio
import os
import socket
import sqlite3
import subprocess
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import httpx2
import pytest
from fastmcp import Client
from fastmcp.client.transports import StreamableHttpTransport

ROOT = Path(__file__).resolve().parent.parent
AGENT, REVIEWER, UPSTREAM = "test-agent", "test-reviewer", "test-upstream"
WRITE = "return_delivered_order_items"
RETURN = {"order_id": "#W7303089", "item_ids": ["7381052709"], "payment_method_id": "credit_card_4387170"}
HELD = {**RETURN, "agent_reason": "too big for the dog", "case_id": "CASE-1"}


def free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def wait_for_port(port: int, process=None) -> None:
    deadline = time.time() + 60
    while time.time() < deadline:
        if process and process.poll() is not None:
            raise RuntimeError("the app stopped while starting")
        with socket.socket() as s:
            if s.connect_ex(("127.0.0.1", port)) == 0:
                return
        time.sleep(0.1)
    raise TimeoutError(f"nothing on port {port}")


class Stack:
    def __init__(self, tmp: Path):
        self.tmp, self.store_port, self.app_port = tmp, free_port(), free_port()
        self.url = f"http://127.0.0.1:{self.app_port}"
        self.store_url = f"http://127.0.0.1:{self.store_port}"
        self.env = {
            **os.environ,
            "SECONDLOOK_AGENT_TOKEN": AGENT, "SECONDLOOK_REVIEWER_TOKEN": REVIEWER,
            "SECONDLOOK_UPSTREAM_TOKEN": UPSTREAM, "SECONDLOOK_UPSTREAM": self.store_url + "/mcp",
            "SECONDLOOK_DB": str(tmp / "test.db"), "SECONDLOOK_POLL": "0.2", "STORE_PORT": str(self.store_port),
            "SECONDLOOK_CASES": str(ROOT / "tests" / "cases.json"), "SECONDLOOK_TEST_RATE": "0",
            "SECONDLOOK_REVIEWERS": "", "SECONDLOOK_TRACES": "",
            # No model unless a test brings its own fake one.
            "SECONDLOOK_CHECKS": str(tmp / "checks.json"), "OPENAI_API_KEY": "", "SECONDLOOK_AGENT_MODEL": "",
            "SECONDLOOK_CHECKER": "",
        }
        self.store = self.app = None

    def start_store(self, **env):
        self.store = subprocess.Popen([sys.executable, ROOT / "store" / "store.py"], env={**self.env, **env})
        wait_for_port(self.store_port)

    def start_app(self, **env):
        self.app = subprocess.Popen(
            [sys.executable, "-m", "uvicorn", "secondlook.app:app", "--port", str(self.app_port),
             "--log-level", "warning"], env={**self.env, **env}, cwd=ROOT)
        wait_for_port(self.app_port, self.app)

    def stop_app(self):
        self.app.kill()
        self.app.wait()
        # A Windows venv python.exe is a launcher: the real process can outlive it for a moment.
        for _ in range(100):
            with socket.socket() as sock:
                if sock.connect_ex(("127.0.0.1", self.app_port)) != 0:
                    return
            time.sleep(0.1)
        raise TimeoutError("the app did not die")

    def close(self):
        for p in (self.app, self.store):
            if p:
                p.kill()
                p.wait()

    def mcp(self, tool=None, args=None, url=None, token=AGENT, headers=None):
        """Call a tool as the agent, or list tools when no tool is given."""
        async def go():
            transport = StreamableHttpTransport(
                url or self.url + "/mcp", headers={"Authorization": f"Bearer {token}", **(headers or {})})
            async with Client(transport) as c:
                if tool is None:
                    return {t.name: t for t in await c.list_tools()}
                return (await c.call_tool(tool, args)).structured_content
        return asyncio.run(go())

    def api(self, method, path, token=REVIEWER, **kw):
        headers = {"Authorization": f"Bearer {token}"} if token else {}
        return httpx2.request(method, self.url + path, headers=headers, **kw)

    def wait_routed(self):
        for _ in range(100):
            with sqlite3.connect(self.tmp / "test.db") as c:
                if not c.execute("SELECT 1 FROM proposals WHERE status='proposed'").fetchone():
                    return
            time.sleep(0.1)
        raise AssertionError("the router did not pick it up")

    def next(self, token=REVIEWER):
        self.wait_routed()
        return self.api("GET", "/api/review/next", token=token).json()

    def decide(self, pid, verdict="approve", token=REVIEWER, reason=""):
        return self.api("POST", f"/api/proposals/{pid}/decision", token=token,
                        json={"verdict": verdict, "reason": reason})

    def approve(self, pid):
        """Open it, as the review screen does, then approve."""
        assert self.next()["id"] == pid
        return self.decide(pid)

    def status(self, pid):
        return self.mcp("get_proposal_status", {"proposal_id": pid})["status"]

    def wait_status(self, pid, expected):
        for _ in range(100):
            if (now := self.status(pid)) == expected:
                return
            time.sleep(0.1)
        raise AssertionError(f"status is {now}, expected {expected}")

    def store_calls(self, tool=WRITE):
        return [c for c in httpx2.get(self.store_url + "/calls").json() if c["tool"] == tool]

    def wait_for_write(self):
        for _ in range(100):
            if self.store_calls():
                return
            time.sleep(0.1)
        raise AssertionError("the write never reached the store")


@pytest.fixture
def stack(tmp_path):
    s = Stack(tmp_path)
    yield s
    s.close()


@pytest.fixture
def running(stack):
    stack.start_store()
    stack.start_app()
    return stack


def test_refund_is_held_then_executed_once(running):
    s = running
    tools = s.mcp()
    assert {"agent_reason", "case_id"} <= set(tools[WRITE].input_schema["required"])
    assert "agent_reason" not in tools["get_order_details"].input_schema["properties"]
    assert not any("approve" in name or "decision" in name for name in tools)

    # A read passes through, and none of the agent's headers reach the real server.
    assert s.mcp("get_order_details", {"order_id": "#W7303089"}, headers={"X-Api-Key": "agent-secret"}
                 )["status"] == "delivered"
    assert all("x-api-key" not in c["headers"] for c in s.store_calls("get_order_details"))

    reply = s.mcp(WRITE, HELD)
    assert reply["status"] == "pending_approval"
    assert s.mcp(WRITE, HELD)["proposal_id"] == reply["proposal_id"], "identical proposal is not queued twice"
    assert s.store_calls() == []

    shown = s.next()
    assert shown["args"] == RETURN and shown["case"]["customer_name"] == "Mei Gonzalez"
    assert s.api("GET", "/api/proposals?status=pending").json() == [], "waiting items are only reached one by one"

    assert s.approve(reply["proposal_id"]).status_code == 200
    s.wait_status(reply["proposal_id"], "succeeded")
    time.sleep(0.6)
    assert len(s.store_calls()) == 1


def test_simultaneous_approvals_execute_once(running):
    s = running
    pid = s.mcp(WRITE, HELD)["proposal_id"]
    assert s.next()["id"] == pid
    with ThreadPoolExecutor(8) as pool:
        codes = sorted(pool.map(lambda _: s.decide(pid).status_code, range(8)))
    assert codes == [200] + [409] * 7
    s.wait_status(pid, "succeeded")
    time.sleep(0.6)
    assert len(s.store_calls()) == 1


@pytest.mark.parametrize("delay, expected", [
    ("STORE_DELAY_AFTER", "succeeded"),         # the store made the change, the app never heard
    ("STORE_DELAY_BEFORE", "outcome_unknown"),  # the store got the call, outcome not visible
])
def test_killed_mid_execution_never_calls_twice(stack, delay, expected):
    stack.start_store(**{delay: "60"})
    stack.start_app()
    pid = stack.mcp(WRITE, HELD)["proposal_id"]
    stack.approve(pid)
    stack.wait_for_write()
    stack.stop_app()
    stack.start_app()
    stack.wait_status(pid, expected)
    time.sleep(1)  # several worker cycles
    assert stack.status(pid) == expected
    assert len(stack.store_calls()) == 1

    if expected == "outcome_unknown":  # only a person can settle it
        r = stack.api("POST", f"/api/proposals/{pid}/resolve", json={"outcome": "failed", "reason": "checked"})
        assert r.status_code == 200 and stack.status(pid) == "failed"


def test_order_changed_after_approval_is_stale(stack):
    stack.start_store()
    stack.start_app(SECONDLOOK_WORKER="0")  # approve with the executor off, so the order can change first
    pid = stack.mcp(WRITE, HELD)["proposal_id"]
    assert stack.approve(pid).status_code == 200

    # Someone else returns the other item, straight against the store.
    stack.mcp(WRITE, {**RETURN, "item_ids": ["2492465580"]}, url=stack.store_url + "/mcp", token=UPSTREAM)
    stack.stop_app()
    stack.start_app()
    stack.wait_status(pid, "stale")
    assert len(stack.store_calls()) == 1  # only the other person's


def test_identities_are_separate(running):
    s = running
    pid = s.mcp(WRITE, HELD)["proposal_id"]
    for token in (AGENT, "", "wrong"):
        assert s.api("GET", "/api/proposals", token=token).status_code == 401
        r = s.api("POST", f"/api/proposals/{pid}/decision", token=token, json={"verdict": "approve"})
        assert r.status_code == 401
    s.wait_routed()
    for url, token in ((s.url, REVIEWER), (s.url, ""), (s.store_url, AGENT)):  # the last: no skipping the layer
        headers = {"Authorization": f"Bearer {token}"} if token else {}
        assert httpx2.post(url + "/mcp", headers=headers, json={}).status_code == 401
    assert s.status(pid) == "pending"


def test_tool_missing_from_policy_is_held(stack):
    policy = stack.tmp / "policy.toml"
    policy.write_text('[tools.find_user_id_by_name_zip]\naction = "allow"\n')
    stack.start_store()
    stack.start_app(SECONDLOOK_POLICY=str(policy))
    reply = stack.mcp("get_order_details",
                      {"order_id": "#W7303089", "agent_reason": "look up", "case_id": "CASE-1"})
    assert reply["status"] == "pending_approval"
    assert stack.store_calls("get_order_details") == []


def test_changed_tool_definition_is_held(running):
    s = running
    s.mcp()  # first sight pins the definition
    with sqlite3.connect(s.tmp / "test.db") as c:
        c.execute("UPDATE tool_hashes SET hash='old' WHERE tool='get_order_details'")
    reply = s.mcp("get_order_details", {"order_id": "#W7303089", "agent_reason": "look", "case_id": "CASE-1"})
    assert reply["status"] == "pending_approval"


def test_broken_rule_is_refused_before_review(running):
    s = running
    with pytest.raises(Exception, match="requires"):
        s.mcp("cancel_pending_order", {"order_id": "#W7303089", "reason": "no longer needed",
                                       "agent_reason": "x", "case_id": "CASE-1"})
    with pytest.raises(Exception, match="case_id"):
        s.mcp(WRITE, {**HELD, "case_id": "nope"})
    assert s.next() is None
