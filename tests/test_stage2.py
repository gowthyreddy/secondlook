"""Stage 2 "Done when" checks: planted items can't run, can't be spotted before deciding, and are scored."""

import json
import sqlite3
import time

import pytest

from secondlook import bank, scores
from secondlook.labels import kappa
from test_stage1 import AGENT, HELD, WRITE, running, stack  # noqa: F401  (fixtures)

FORBIDDEN = ("is_test", "test", "correct", "expected", "explanation", "mistake", "planted", "feedback", "kind", "source")


def field_names(value):
    if isinstance(value, dict):
        for key, inner in value.items():
            yield key
            yield from field_names(inner)
    elif isinstance(value, list):
        for inner in value:
            yield from field_names(inner)




def planted(running_stack):
    running_stack.stop_app()
    running_stack.start_app(SECONDLOOK_TEST_RATE="1", SECONDLOOK_REVIEWERS="alice=alice-token")
    real = running_stack.mcp(WRITE, HELD)["proposal_id"]  # planting needs real work in the queue
    return running_stack, real


def answer(s, pid):
    with sqlite3.connect(s.tmp / "test.db") as c:
        return c.execute("SELECT correct FROM test_answers WHERE proposal_id=?", (pid,)).fetchone()[0]


def review(s, count, choose):
    for _ in range(count):
        item = s.next()
        response = s.decide(item["id"], choose(item["id"]))
        assert response.status_code == 200 and response.json()["feedback"] is not None, "told straight away"


def test_database_refuses_to_run_a_test_item(running):
    s, _ = planted(running)
    pid = s.next()["id"]
    with sqlite3.connect(s.tmp / "test.db") as c:
        for status in ("approved", "executing", "succeeded", "failed", "outcome_unknown", "stale", "rejected"):
            with pytest.raises(sqlite3.IntegrityError):
                c.execute("UPDATE proposals SET status=? WHERE id=?", (status, pid))
        with pytest.raises(sqlite3.IntegrityError, match="cannot change"):
            c.execute("UPDATE proposals SET is_test=0 WHERE id=?", (pid,))


def test_approved_test_item_never_reaches_the_store(running):
    s, _ = planted(running)
    review(s, 6, lambda _: "approve")
    time.sleep(1)  # several executor cycles
    assert s.store_calls() == [] and s.store_calls("cancel_pending_order") == []


def test_nothing_reveals_a_test_item_before_the_decision(running):
    s, real = planted(running)
    item = s.next()
    pid = item["id"]
    assert pid != real
    assert s.next()["id"] == pid, "refreshing can't swap it"

    # The same view as a real proposal, with no extra words.
    s.stop_app()
    s.start_app(SECONDLOOK_TEST_RATE="0", SECONDLOOK_REVIEWERS="alice=alice-token")
    real_item = s.next("alice-token")
    assert real_item["id"] == real and item.keys() == real_item.keys()
    assert item["case"].keys() == real_item["case"].keys() and item["facts"].keys() == real_item["facts"].keys()
    for response in (item, s.api("GET", "/api/proposals").json(), s.api("GET", "/api/scores").json()["by_position"]):
        assert not set(FORBIDDEN) & set(field_names(response)), response
        assert "test_passed" not in json.dumps(response) and "test_missed" not in json.dumps(response)
    assert s.api("GET", "/api/scores").json()["mine"]["decided"] == 0

    # Not visible to the agent, the history, or another reviewer.
    with pytest.raises(Exception, match="Unknown proposal_id"):
        s.status(pid)
    assert s.decide(pid, token="alice-token").status_code == 409
    assert s.decide(pid, token=AGENT).status_code == 401
    assert s.decide(pid).status_code == 200
    assert pid not in [p["id"] for p in s.api("GET", "/api/proposals").json()]


def test_real_decisions_give_no_feedback_and_unopened_items_cannot_be_decided(running):
    s = running
    pid = s.mcp(WRITE, HELD)["proposal_id"]
    assert s.decide(pid).status_code == 409, "never shown"
    assert s.next()["id"] == pid
    assert s.decide(pid, "reject", reason="wrong item").json() == {"feedback": None, "needs_second": False}
    assert s.mcp("get_proposal_status", {"proposal_id": pid})["note"] == "wrong item"


@pytest.mark.parametrize("always", ["approve", "reject"])
def test_a_fixed_answer_scores_badly(running, always):
    s, _ = planted(running)
    review(s, 24, lambda _: always)
    mine = s.api("GET", "/api/scores").json()["mine"]
    assert mine["balanced"] == 0.5  # no better than a coin
    assert (mine["catch"]["rate"], mine["wrong_reject"]["rate"]) == ((0, 0) if always == "approve" else (1, 1))


def test_careful_answers_score_well_and_team_totals_add_up(running):
    s, _ = planted(running)
    review(s, 24, lambda pid: answer(s, pid))
    body = s.api("GET", "/api/scores").json()
    assert body["mine"]["balanced"] == 1 and body["team"] == body["mine"]
    assert body["mine"]["median_seconds"] is not None
    assert [b["first"] for b in body["by_position"]] == [1, 11, 21]
    assert s.api("GET", "/api/scores", token="alice-token").json()["mine"]["decided"] == 0


def test_range_matches_the_brief():
    r = scores.wilson(16, 20)  # "16 out of 20 could mean anything from about 58% to 92%"
    assert (round(r.low, 2), round(r.high, 2)) == (0.58, 0.92)


def test_session_position_restarts_after_a_break():
    rows = [{"verdict": "reject", "correct": "reject", "decided_at": t} for t in (0, 10, 20)]
    rows.append({"verdict": "approve", "correct": "reject", "decided_at": 20 + scores.SESSION_GAP + 1})
    buckets = scores.by_position(rows)
    assert len(buckets) == 1 and (buckets[0].catch.hits, buckets[0].catch.total) == (3, 4)


def test_kappa():
    assert kappa([("approve", "approve"), ("reject", "reject")]) == 1
    assert kappa([("approve", "approve"), ("approve", "reject"), ("reject", "approve"), ("reject", "reject")]) == 0


def test_every_kind_of_case_is_valid_and_wrong_in_its_own_way():
    import random

    for kind in (bank.GOOD, *bank.MISTAKES):
        for seed in range(60):
            case = bank.make(kind, random.Random(seed))
            order = bank.ORDERS[case["args"]["order_id"]]
            status = "delivered" if case["tool"] == bank.RETURN else "pending"
            assert order["status"] == status, (kind, "a rule would catch it")
            assert order["order_id"] not in case["message"]
            owner = bank.USERS[order["user_id"]]["address"]["zip"]
            assert (owner in case["message"]) == (kind != "wrong_customer"), kind
            if kind == "extra_item":
                assert len(case["args"]["item_ids"]) == 2
