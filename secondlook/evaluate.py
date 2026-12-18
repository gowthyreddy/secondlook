"""Scores labeled examples with the checker, to calibrate it and to replay the demo:  python run.py evaluate [count]

Half the examples are correct and half have one planted mistake. Scoring is saved after every call, so a
stopped run carries on where it left off.
"""

import asyncio
import json
import random
import sys
import time

from . import bank, checker, upstream

DEFAULT = 200


def examples(count: int) -> list[dict]:
    """Labeled cases on orders the demo traffic doesn't use."""
    rng = random.Random(2)
    taken = {c["args"]["order_id"] for c in bank.traffic()}
    kinds, out, mistakes = list(bank.MISTAKES), [], 0
    for _ in range(count * 3):
        if len(out) == count:
            break
        if len(out) % 2:
            kind, mistakes = kinds[mistakes % len(kinds)], mistakes + 1
        else:
            kind = bank.GOOD
        if case := bank.make(kind, rng, taken):
            taken.add(case["args"]["order_id"])
            out.append(case)
    return out


async def wait_for_server() -> None:
    for attempt in range(30):
        try:
            await upstream.tools()
            return
        except Exception:
            if attempt == 29:
                raise
            time.sleep(0.5)


async def main(count: int) -> None:
    if not checker.live():
        sys.exit("Set OPENAI_API_KEY first. This calls the API and costs money.")
    await wait_for_server()
    data = checker.saved()
    cases = [(c, False) for c in bank.traffic()] + [(c, True) for c in examples(count)]
    calibration, spent, failures = [], 0.0, 0
    print(f"{len(cases)} cases, model {checker.MODEL}")
    async with upstream.client() as c:
        for i, (case, labeled) in enumerate(cases, 1):
            rule = upstream.POLICY["tools"][case["tool"]]
            payload = checker.payload(rule, case["tool"], case["args"], case["reason"], case,
                                      await upstream.facts(c, rule, case["args"]))
            key = checker.key_for(payload)
            if key not in data["records"]:
                result = await checker.check(payload)
                if result is None:
                    failures += 1
                    if failures == 3:
                        sys.exit("Three calls failed in a row (see above). What was scored is saved.")
                    continue
                failures, spent = 0, spent + (result["cost_usd"] or 0)
                data["records"][key] = result
            if labeled:
                calibration.append({"key": key, "bad": case["correct"] == "reject", "kind": case["kind"]})
                data["calibration"] = calibration
            checker.SAVED_PATH.write_text(json.dumps(data, indent=1), "utf-8")
            if i % 20 == 0:
                print(f"  {i} done, ${spent:.3f} this run")
    print(f"Saved {len(calibration)} labeled examples to {checker.SAVED_PATH.name}. Cost this run: ${spent:.3f}. "
          "Restart run.py to use them.")


if __name__ == "__main__":
    asyncio.run(main(int(sys.argv[1]) if len(sys.argv) > 1 else DEFAULT))
