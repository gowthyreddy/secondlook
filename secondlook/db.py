"""Proposals are both the record and the work queue. Every status change goes through move() or decide()."""

import os
import random
import sqlite3
import time
import uuid
from contextlib import contextmanager

PATH = os.environ.get("SECONDLOOK_DB", "secondlook.db")
TTL = float(os.environ.get("SECONDLOOK_TTL", 24 * 3600))
VERSION = 3

SCHEMA = f"""
CREATE TABLE IF NOT EXISTS proposals (
    id TEXT PRIMARY KEY,
    agent TEXT NOT NULL,
    tool TEXT NOT NULL,
    tool_hash TEXT NOT NULL,
    args TEXT NOT NULL,
    reason TEXT NOT NULL,
    case_id TEXT NOT NULL,
    snapshot TEXT NOT NULL,
    status TEXT NOT NULL CHECK (status IN ('proposed','pending','approved','executing','succeeded','failed',
        'outcome_unknown','stale','rejected','expired','test_passed','test_missed')),
    route TEXT,
    expected_loss REAL,
    reviewers INTEGER NOT NULL DEFAULT 1,
    note TEXT NOT NULL DEFAULT '',
    result TEXT,
    is_test INTEGER NOT NULL DEFAULT 0 CHECK (is_test IN (0, 1)),
    created_at REAL NOT NULL,
    expires_at REAL NOT NULL,
    -- The safety rule: a planted item can never be approved or run, and a real one is never scored as a test.
    CHECK (CASE is_test WHEN 1 THEN status IN ('pending','test_passed','test_missed')
                        ELSE status NOT IN ('test_passed','test_missed') END)
);
CREATE TRIGGER IF NOT EXISTS is_test_is_fixed BEFORE UPDATE OF is_test ON proposals
    BEGIN SELECT RAISE(ABORT, 'is_test cannot change'); END;
-- The same action cannot be queued twice while the first one is still undecided or unsettled.
-- Test items are left out, or an agent's identical request would be handed a test item's id.
CREATE UNIQUE INDEX IF NOT EXISTS one_live_proposal ON proposals (tool, args)
    WHERE is_test = 0 AND status IN ('proposed','pending','approved','executing','outcome_unknown');
CREATE TABLE IF NOT EXISTS events (
    id INTEGER PRIMARY KEY,
    proposal_id TEXT NOT NULL,
    status TEXT NOT NULL,
    actor TEXT NOT NULL,
    note TEXT NOT NULL,
    at REAL NOT NULL
);
CREATE TABLE IF NOT EXISTS decisions (
    proposal_id TEXT NOT NULL REFERENCES proposals (id),
    reviewer TEXT NOT NULL,
    verdict TEXT CHECK (verdict IN ('approve','reject')),
    reason TEXT NOT NULL DEFAULT '',
    shown_at REAL NOT NULL,
    decided_at REAL,
    PRIMARY KEY (proposal_id, reviewer)
);
CREATE TABLE IF NOT EXISTS test_answers (
    proposal_id TEXT PRIMARY KEY REFERENCES proposals (id),
    correct TEXT NOT NULL CHECK (correct IN ('approve','reject')),
    kind TEXT NOT NULL,
    source TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS checker_results (
    proposal_id TEXT PRIMARY KEY REFERENCES proposals (id),
    model TEXT NOT NULL,
    prompt_version TEXT NOT NULL,
    score REAL NOT NULL,
    p_bad REAL,
    explanation TEXT NOT NULL,
    input_tokens INTEGER,
    output_tokens INTEGER,
    cost_usd REAL,
    replayed INTEGER NOT NULL
);
CREATE TABLE IF NOT EXISTS tool_hashes (tool TEXT PRIMARY KEY, hash TEXT NOT NULL);
PRAGMA user_version = {VERSION};
"""


@contextmanager
def connect():
    c = sqlite3.connect(PATH, timeout=10)
    c.row_factory = sqlite3.Row
    try:
        with c:  # one transaction
            yield c
    finally:
        c.close()


def init() -> None:
    with connect() as c:
        old = c.execute("PRAGMA user_version").fetchone()[0]
        if old != VERSION and c.execute("SELECT 1 FROM sqlite_master WHERE name='proposals'").fetchone():
            raise RuntimeError(f"{PATH} is from an earlier stage. Move or delete it, then start again.")
        c.execute("PRAGMA journal_mode=WAL")
        c.executescript(SCHEMA)


def _event(c, proposal_id: str, status: str, actor: str, note: str) -> None:
    c.execute("INSERT INTO events (proposal_id, status, actor, note, at) VALUES (?,?,?,?,?)",
              (proposal_id, status, actor, note, time.time()))


def create(agent: str, tool: str, tool_hash: str, args: str, reason: str, case_id: str, snapshot: str,
           test: tuple[str, str, str] | None = None, created_at: float | None = None) -> str:
    """Return the new proposal id, or the id of the identical one already in flight.

    test is (correct verdict, kind of mistake, source) for a planted item. Those go straight to a reviewer;
    real ones wait for the router.
    """
    pid, now = uuid.uuid4().hex, created_at or time.time()
    status = "pending" if test else "proposed"
    try:
        with connect() as c:
            c.execute(
                "INSERT INTO proposals (id, agent, tool, tool_hash, args, reason, case_id, snapshot,"
                " status, is_test, created_at, expires_at) VALUES (?,?,?,?,?,?,?,?,?,?,?,?)",
                (pid, agent, tool, tool_hash, args, reason, case_id, snapshot, status, int(bool(test)), now,
                 now + TTL))
            if test:
                c.execute("INSERT INTO test_answers VALUES (?,?,?,?)", (pid, *test))
            _event(c, pid, status, agent, "")
    except sqlite3.IntegrityError:
        with connect() as c:
            row = c.execute(
                "SELECT id FROM proposals WHERE tool=? AND args=? AND is_test=0"
                " AND status IN ('proposed','pending','approved','executing','outcome_unknown')",
                (tool, args)).fetchone()
        if row is None:
            raise
        return row["id"]
    return pid


def move(pid: str, frm: str, to: str, actor: str, note: str = "", result: str | None = None) -> bool:
    """Conditional update of a real proposal: only one caller can win a given transition."""
    with connect() as c:
        won = c.execute(
            "UPDATE proposals SET status=?, note=?, result=COALESCE(?, result)"
            " WHERE id=? AND status=? AND is_test=0", (to, note, result, pid, frm)).rowcount == 1
        if won:
            _event(c, pid, to, actor, note)
    return won


def show(pid: str, reviewer: str) -> None:
    with connect() as c:
        c.execute("INSERT OR IGNORE INTO decisions (proposal_id, reviewer, shown_at) VALUES (?,?,?)",
                  (pid, reviewer, time.time()))


def assigned(reviewer: str) -> sqlite3.Row | None:
    """The item this reviewer was shown and has not decided. It stays theirs until they do."""
    with connect() as c:
        return c.execute(
            "SELECT p.* FROM decisions d JOIN proposals p ON p.id = d.proposal_id"
            " WHERE d.reviewer=? AND d.verdict IS NULL AND p.status='pending' AND p.expires_at>?"
            " ORDER BY d.shown_at LIMIT 1", (reviewer, time.time())).fetchone()


def route(pid: str, to: str, why: str, expected_loss: float | None, reviewers: int, check: dict | None) -> None:
    """The router's choice, its reason and the check it used, in one transaction."""
    with connect() as c:
        if c.execute("UPDATE proposals SET status=?, route=?, expected_loss=?, reviewers=?"
                     " WHERE id=? AND status='proposed' AND is_test=0",
                     (to, why, expected_loss, reviewers, pid)).rowcount != 1:
            return
        if check:
            c.execute("INSERT OR REPLACE INTO checker_results VALUES (?,?,?,?,?,?,?,?,?,?)",
                      (pid, check["model"], check["prompt_version"], check["score"], check["p_bad"],
                       check["explanation"], check["input_tokens"], check["output_tokens"], check["cost_usd"],
                       int(check["replayed"])))
        _event(c, pid, to, "router", why)


def next_pending(reviewer: str, budget_left: int) -> sqlite3.Row | None:
    """A real item this reviewer hasn't judged. If more are waiting than they can still take, only the ones
    with the most to lose are candidates. Random among those, so order gives nothing away."""
    with connect() as c:
        rows = c.execute(
            "SELECT * FROM proposals p WHERE status='pending' AND is_test=0 AND expires_at>?"
            " AND NOT EXISTS (SELECT 1 FROM decisions d WHERE d.proposal_id=p.id AND d.reviewer=?)"
            " ORDER BY expected_loss IS NULL DESC, expected_loss DESC LIMIT ?",
            (time.time(), reviewer, budget_left)).fetchall()
    return random.choice(rows) if rows else None


def waiting(agent: str) -> int:
    """This agent's actions that no one has decided yet."""
    with connect() as c:
        return c.execute("SELECT COUNT(*) FROM proposals WHERE agent=? AND is_test=0 AND expires_at>?"
                         " AND status IN ('proposed','pending')", (agent, time.time())).fetchone()[0]


def next_fixed() -> str | None:
    """Experiment only: the next item of the loaded set, in the order it was shuffled into."""
    with connect() as c:
        row = c.execute("SELECT id FROM proposals WHERE status='pending' AND is_test=1 ORDER BY created_at").fetchone()
    return row and row["id"]


def total() -> int:
    with connect() as c:
        return c.execute("SELECT COUNT(*) FROM proposals").fetchone()[0]


def session_count(reviewer: str, gap: float) -> int:
    """Decisions in the reviewer's current session: working back from now until a break longer than gap."""
    with connect() as c:
        times = c.execute("SELECT decided_at FROM decisions WHERE reviewer=? AND verdict IS NOT NULL"
                          " ORDER BY decided_at DESC", (reviewer,)).fetchall()
    count, later = 0, time.time()
    for (decided_at,) in times:
        if later - decided_at > gap:
            break
        count, later = count + 1, decided_at
    return count


def decide(pid: str, reviewer: str, verdict: str, reason: str, needed=lambda row: 1) -> dict | None:
    """Record a decision and move the proposal in one transaction.

    needed(row) says how many approvals a real proposal takes given who is approving it. Returns None if it
    was never shown to this reviewer or is no longer open. Otherwise the test answer (None for a real one)
    and whether it now waits for a second reviewer.
    """
    now = time.time()
    with connect() as c:
        c.execute("BEGIN IMMEDIATE")  # two approvers at once must see each other
        row = c.execute(
            "SELECT p.*, t.correct, t.kind FROM decisions d JOIN proposals p ON p.id = d.proposal_id"
            " LEFT JOIN test_answers t ON t.proposal_id = p.id"
            " WHERE d.proposal_id=? AND d.reviewer=? AND d.verdict IS NULL"
            " AND p.status='pending' AND p.expires_at>?", (pid, reviewer, now)).fetchone()
        if row is None:
            return None
        c.execute("UPDATE decisions SET verdict=?, reason=?, decided_at=? WHERE proposal_id=? AND reviewer=?",
                  (verdict, reason, now, pid, reviewer))
        waiting = False
        if row["is_test"]:  # never 'approved', whatever the reviewer says
            to, note = ("test_passed" if verdict == row["correct"] else "test_missed"), ""
        elif verdict == "reject":
            to, note = "rejected", reason
        else:
            required = max(row["reviewers"], needed(row))
            approvals = c.execute("SELECT COUNT(*) FROM decisions WHERE proposal_id=? AND verdict='approve'",
                                  (pid,)).fetchone()[0]
            waiting = approvals < required
            to, note = ("pending" if waiting else "approved"), ("" if waiting else reason)
            c.execute("UPDATE proposals SET reviewers=? WHERE id=?", (required, pid))
        c.execute("UPDATE proposals SET status=?, note=? WHERE id=?", (to, note, pid))
        _event(c, pid, to, reviewer, "approved, waiting for a second reviewer" if waiting else reason)
    return {"correct": row["correct"], "kind": row["kind"], "waiting": waiting}


def decisions() -> list[sqlite3.Row]:
    """Every finished decision, oldest first, with the test answer where there is one."""
    with connect() as c:
        return c.execute(
            "SELECT d.reviewer, d.verdict, d.shown_at, d.decided_at, t.correct FROM decisions d"
            " LEFT JOIN test_answers t ON t.proposal_id = d.proposal_id"
            " WHERE d.verdict IS NOT NULL ORDER BY d.decided_at").fetchall()


def get(pid: str) -> sqlite3.Row | None:
    """A real proposal. Test items are only reachable through assigned() and decide()."""
    with connect() as c:
        return c.execute("SELECT * FROM proposals WHERE id=? AND is_test=0", (pid,)).fetchone()


def rows(status: str | None = None) -> list[sqlite3.Row]:
    with connect() as c:
        if status:
            return c.execute("SELECT * FROM proposals WHERE status=? AND is_test=0 ORDER BY created_at",
                             (status,)).fetchall()
        return c.execute("SELECT * FROM proposals WHERE is_test=0 AND status NOT IN ('proposed','pending')"
                         " ORDER BY created_at DESC LIMIT 200").fetchall()


def test_usage() -> tuple[set[str], float]:
    """Order ids already in any proposal, and the age of the oldest real item still waiting."""
    with connect() as c:
        used = {r[0] for r in c.execute("SELECT json_extract(args, '$.order_id') FROM proposals")}
        oldest = c.execute("SELECT MIN(created_at) FROM proposals WHERE status='pending' AND is_test=0").fetchone()[0]
    return used, oldest or time.time()


def pinned_hash(tool: str, current: str) -> str:
    """Remember the first definition seen for an allowed tool."""
    with connect() as c:
        c.execute("INSERT OR IGNORE INTO tool_hashes VALUES (?,?)", (tool, current))
        return c.execute("SELECT hash FROM tool_hashes WHERE tool=?", (tool,)).fetchone()["hash"]
