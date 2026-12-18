"""How often reviewers catch planted mistakes, and reject correct actions, with 95% ranges."""

import math
import statistics

from pydantic import BaseModel

SESSION_GAP = 30 * 60  # seconds of no decisions that end a session
BUCKET = 10
# Routing starts everyone from a shared average and moves off it as evidence arrives (brief D13).
PRIOR_CATCH, PRIOR_WEIGHT = 0.8, 10


class Rate(BaseModel):
    hits: int
    total: int
    rate: float | None
    low: float | None
    high: float | None


class Summary(BaseModel):
    decided: int
    catch: Rate          # planted mistakes rejected
    wrong_reject: Rate   # planted correct items rejected
    balanced: float | None  # mean of catch and correct approval: 0.5 is no better than a fixed answer
    median_seconds: float | None


class Bucket(BaseModel):
    first: int
    last: int
    catch: Rate


class Scores(BaseModel):
    mine: Summary
    team: Summary
    by_position: list[Bucket]


def wilson(hits: int, total: int, z: float = 1.96) -> Rate:
    """Wilson score interval: stays sensible with few items, unlike rate +/- error."""
    if total == 0:
        return Rate(hits=hits, total=total, rate=None, low=None, high=None)
    p, denom = hits / total, 1 + z * z / total
    centre = (p + z * z / (2 * total)) / denom
    half = z * math.sqrt(p * (1 - p) / total + z * z / (4 * total * total)) / denom
    return Rate(hits=hits, total=total, rate=p, low=max(0.0, centre - half), high=min(1.0, centre + half))


def _rejections(rows, correct: str) -> Rate:
    answers = [r["verdict"] for r in rows if r["correct"] == correct]
    return wilson(answers.count("reject"), len(answers))


def summary(rows) -> Summary:
    catch, wrong = _rejections(rows, "reject"), _rejections(rows, "approve")
    balanced = None if catch.rate is None or wrong.rate is None else (catch.rate + 1 - wrong.rate) / 2
    seconds = [r["decided_at"] - r["shown_at"] for r in rows]
    return Summary(decided=len(rows), catch=catch, wrong_reject=wrong, balanced=balanced,
                   median_seconds=statistics.median(seconds) if seconds else None)


def by_position(rows) -> list[Bucket]:
    """Catch rate against how many items the reviewer had already done in that session. rows: one reviewer."""
    buckets: dict[int, list] = {}
    position, last = 0, None
    for r in rows:
        position = 0 if last is None or r["decided_at"] - last > SESSION_GAP else position + 1
        last = r["decided_at"]
        buckets.setdefault(position // BUCKET, []).append(r)
    return [Bucket(first=n * BUCKET + 1, last=(n + 1) * BUCKET, catch=_rejections(group, "reject"))
            for n, group in sorted(buckets.items())]


def estimated_miss(rows, reviewer: str | None = None) -> float:
    """Chance a mistake gets past this reviewer, or past the team when no reviewer is given."""
    def shrunk(subset, prior: float) -> float:
        rate = _rejections(subset, "reject")
        return (rate.hits + prior * PRIOR_WEIGHT) / (rate.total + PRIOR_WEIGHT)

    team = shrunk(rows, PRIOR_CATCH)
    return 1 - (team if reviewer is None else shrunk([r for r in rows if r["reviewer"] == reviewer], team))


def scores(rows, reviewer: str) -> Scores:
    mine = [r for r in rows if r["reviewer"] == reviewer]
    return Scores(mine=summary(mine), team=summary(rows), by_position=by_position(mine))
