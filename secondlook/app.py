"""One FastAPI app: the MCP endpoint for agents, a REST API for reviewers, and the executor."""

import asyncio
import json
import os
import random
import secrets
import time
from contextlib import asynccontextmanager
from typing import Any, Literal

from fastapi import Depends, FastAPI, Header, HTTPException
from fastapi.responses import RedirectResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

from . import bank, checker, db, executor, experiment, planter, proxy, router, scores, tracing
from .tracing import tracer

tracing.setup()

# One token per person: "reviewer" plus any "name=token" pairs, comma separated.
REVIEWERS = {"reviewer": os.environ["SECONDLOOK_REVIEWER_TOKEN"]} | dict(
    pair.split("=", 1) for pair in os.environ.get("SECONDLOOK_REVIEWERS", "").split(",") if pair)
if len({*REVIEWERS.values(), os.environ["SECONDLOOK_AGENT_TOKEN"]}) != len(REVIEWERS) + 1:
    raise RuntimeError("The agent and each reviewer need their own token")
# Share of items a reviewer is shown that are planted. Practitioner advice is 0.01 to 0.02.
TEST_RATE = float(os.environ.get("SECONDLOOK_TEST_RATE", 0.02))
# A tester's session in the experiment: the fixed set, no budget and no feedback (brief section 13).
EXPERIMENT = os.environ.get("SECONDLOOK_EXPERIMENT") == "1"


class Case(BaseModel):
    case_id: str
    customer_name: str
    message: str


class Proposal(BaseModel):
    id: str
    tool: str
    args: dict[str, Any]
    reason: str
    case: Case | None
    facts: dict[str, Any] | None
    status: str
    note: str
    created_at: float
    expires_at: float
    route: str | None = None  # why it was sent where it was; only filled in the history


class Decision(BaseModel):
    verdict: Literal["approve", "reject"]
    reason: str = ""


class Feedback(BaseModel):
    """Sent only after a decision on a planted item."""
    correct: bool
    expected: Literal["approve", "reject"]
    explanation: str


class Decided(BaseModel):
    feedback: Feedback | None
    needs_second: bool = False


class Budget(BaseModel):
    used: int
    limit: int


class Example(BaseModel):
    score: float
    wrong: bool


class Bin(BaseModel):
    low: float
    high: float
    wrong: scores.Rate  # how many of the examples given this confidence really were wrong


class CheckerReport(BaseModel):
    model: str
    prompt_version: str
    live: bool
    examples: list[Example]  # labeled examples the checker was calibrated on
    bins: list[Bin]
    cost_per_check: float | None
    bad_rate: float


class Resolution(BaseModel):
    outcome: Literal["succeeded", "failed"]
    reason: str


# Fixed per-person tokens are a Stage 1 stand-in for a real identity provider (brief D16).
def reviewer(authorization: str = Header("")) -> str:
    for name, token in REVIEWERS.items():
        if secrets.compare_digest(authorization.encode(), f"Bearer {token}".encode()):
            return name
    raise HTTPException(401, "Reviewer token required")


def view(row, history: bool = False) -> Proposal:
    snapshot = json.loads(row["snapshot"])
    return Proposal(**{**dict(row), "args": json.loads(row["args"]), "route": row["route"] if history else None,
                       **snapshot})


mcp_app = proxy.build().http_app(path="/mcp")


@asynccontextmanager
async def lifespan(app: FastAPI):
    db.init()
    if EXPERIMENT:
        experiment.load()
    async with mcp_app.lifespan(app):
        interval = float(os.environ.get("SECONDLOOK_POLL", 1))
        tasks = [asyncio.create_task(router.run(interval))]
        if os.environ.get("SECONDLOOK_WORKER") != "0":
            tasks.append(asyncio.create_task(executor.run(interval)))
        yield
        for task in tasks:
            task.cancel()


app = FastAPI(title="SecondLook", lifespan=lifespan)


@app.get("/api/review/next")
async def next_item(who: str = Depends(reviewer)) -> Proposal | None:
    """One item at a time, so decision time can be measured and a reviewer can't skip or pick."""
    row = db.assigned(who)
    if EXPERIMENT:
        if row is None and (pid := db.next_fixed()):
            db.show(pid, who)
            row = db.assigned(who)
        return view(row) if row else None
    # Out of budget means items wait. They are never approved to clear the queue (brief D20).
    left = router.BUDGET - db.session_count(who, scores.SESSION_GAP)
    if row is None and left > 0 and (real := db.next_pending(who, left)):
        started = time.monotonic()
        planted = random.random() < TEST_RATE and await planter.plant()
        if checker.agent_writes():  # writing a planted reason takes a model call; make every item as slow
            await asyncio.sleep(max(0, 2 - (time.monotonic() - started)))
        db.show(planted or real["id"], who)
        row = db.assigned(who)
    return view(row) if row else None


@app.get("/api/review/budget")
def budget(who: str = Depends(reviewer)) -> Budget:
    return Budget(used=db.session_count(who, scores.SESSION_GAP), limit=db.total() + 1 if EXPERIMENT else router.BUDGET)


@app.get("/api/checker")
def checker_report(who: str = Depends(reviewer)) -> CheckerReport:
    costs = [r["cost_usd"] for r in checker.saved()["records"].values()
             if r.get("cost_usd") is not None and (r.get("model"), r.get("prompt_version"))
             == (checker.MODEL, checker.PROMPT_VERSION)]
    pairs = checker.calibration_set()
    groups = [[bad for s, bad in pairs if min(int(s * 5), 4) == i] for i in range(5)]
    return CheckerReport(
        model=checker.MODEL, prompt_version=checker.PROMPT_VERSION, live=checker.live(),
        examples=[Example(score=s, wrong=bad) for s, bad in pairs],
        bins=[Bin(low=i / 5, high=(i + 1) / 5, wrong=scores.wilson(sum(g), len(g)))
              for i, g in enumerate(groups) if g],
        cost_per_check=sum(costs) / len(costs) if costs else None, bad_rate=router.SETTINGS["bad_rate"])


@app.post("/api/proposals/{pid}/decision")
def decide(pid: str, d: Decision, who: str = Depends(reviewer)) -> Decided:
    def needed(row) -> int:
        """A second approval if what this particular reviewer lets through would cost more than asking."""
        if row["expected_loss"] is None:
            return 1
        rule = proxy.POLICY["tools"].get(row["tool"], {})
        amount = router.money_at_risk(rule, json.loads(row["args"]), json.loads(row["snapshot"])["facts"])
        if not amount:
            return 1
        miss = scores.estimated_miss(db.decisions(), who)
        return 2 if router.second_review_worth_it(row["expected_loss"] / amount, amount, miss) else 1

    with tracer.start_as_current_span("secondlook.decision", attributes={"proposal.id": pid, "reviewer": who}):
        answer = db.decide(pid, who, d.verdict, d.reason, needed)
    if answer is None:
        raise HTTPException(409, "Already handled, expired or never shown to you")
    if EXPERIMENT:
        return Decided(feedback=None)  # learning from each answer would change the later ones
    if answer["correct"] is None:
        return Decided(feedback=None, needs_second=answer["waiting"])
    return Decided(feedback=Feedback(
        correct=d.verdict == answer["correct"], expected=answer["correct"],
        explanation=bank.MISTAKES.get(answer["kind"], "Nothing was wrong with it.")))


@app.get("/api/proposals")
def history(status: str | None = None, who: str = Depends(reviewer)) -> list[Proposal]:
    """Real proposals only. Waiting ones are reached one at a time through /api/review/next."""
    if status in ("proposed", "pending"):
        return []
    return [view(r, history=True) for r in db.rows(status)]


@app.get("/api/scores")
def get_scores(who: str = Depends(reviewer)) -> scores.Scores:
    """Your own figures and team totals. No ranking of people (brief section 9)."""
    return scores.scores([] if EXPERIMENT else db.decisions(), who)


@app.post("/api/proposals/{pid}/resolve")
def resolve(pid: str, r: Resolution, who: str = Depends(reviewer)) -> Proposal:
    """A person settles an unknown outcome after checking the real system."""
    if not db.move(pid, "outcome_unknown", r.outcome, who, r.reason):
        raise HTTPException(409, "Not waiting for a resolution")
    return view(db.get(pid))


@app.get("/", include_in_schema=False)
def home():
    return RedirectResponse("/ui/")


if (proxy.ROOT / "web" / "dist").is_dir():
    app.mount("/ui", StaticFiles(directory=proxy.ROOT / "web" / "dist", html=True))
app.mount("/", mcp_app)  # last: it matches every remaining path, including /mcp
