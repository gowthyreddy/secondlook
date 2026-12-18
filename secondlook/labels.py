"""A second person labels a sample of test items (brief D11).

    python -m secondlook.labels export [count]   writes labeling/sample.csv; send them that file only
    python -m secondlook.labels label            fill in the sheet one item at a time (or use a spreadsheet)
    python -m secondlook.labels score            reports agreement once the 'verdict' column is filled in
"""

import csv
import json
import random
import sys
import textwrap
from pathlib import Path

from . import bank

FOLDER = Path("labeling")
SHEET, KEY = FOLDER / "sample.csv", FOLDER / "key.json"


def kappa(pairs: list[tuple[str, str]]) -> float | None:
    """Cohen's kappa: agreement beyond what two raters would reach by chance."""
    n = len(pairs)
    observed = sum(a == b for a, b in pairs) / n
    labels = {x for pair in pairs for x in pair}
    chance = sum((sum(a == k for a, _ in pairs) / n) * (sum(b == k for _, b in pairs) / n) for k in labels)
    return None if chance == 1 else (observed - chance) / (1 - chance)


def order_text(order_id: str) -> str:
    order = bank.ORDERS[order_id]
    items = "; ".join(f"{i['item_id']} = {bank.describe(i)}" for i in order["items"])
    return (f"{order_id}, {order['status']}, account {order['user_id']}, ships to zip "
            f"{order['address']['zip']}. Items: {items}")


def export(count: int = 40) -> None:
    if SHEET.exists():
        sys.exit(f"{SHEET} already exists. Move it first, so nobody's labels are overwritten.")
    rng, taken, cases = random.Random(), set(), []
    kinds = list(bank.MISTAKES)
    for n in range(count):  # half correct, half spread over the kinds of mistake
        case = bank.make(bank.GOOD if n % 2 else kinds[n // 2 % len(kinds)], rng, taken)
        if case:
            taken.add(case["args"]["order_id"])
            cases.append(case)
    rng.shuffle(cases)
    FOLDER.mkdir(exist_ok=True)
    with SHEET.open("w", newline="", encoding="utf-8-sig") as f:
        sheet = csv.writer(f)
        sheet.writerow(["id", "customer_message", "agent_says", "action", "order", "verdict", "note"])
        for n, c in enumerate(cases, 1):
            sheet.writerow([n, c["message"], c["reason"], f"{c['tool']} {json.dumps(c['args'])}",
                            order_text(c["args"]["order_id"]), "", ""])
    KEY.write_text(json.dumps({n: {"correct": c["correct"], "kind": c["kind"], "source": c["source"]}
                               for n, c in enumerate(cases, 1)}, indent=2), "utf-8")
    print(f"Wrote {len(cases)} items to {SHEET}. The labeler fills 'verdict' with approve or reject.")


def label() -> None:
    """Asks for each unlabeled item. Saves after every answer, so you can stop and carry on later."""
    with SHEET.open(newline="", encoding="utf-8-sig") as f:
        rows = list(csv.DictReader(f))
    todo = [r for r in rows if r["verdict"].strip().lower() not in ("approve", "reject")]
    print(f"{len(todo)} of {len(rows)} left. Approve only if the action does what this customer asked, "
          "on their own order.\nReject if anything is wrong, including a recorded reason that doesn't match "
          "the message. q stops.")
    for r in todo:
        print(f"\n---------- item {r['id']} of {len(rows)}")
        for title, column in (("Customer", "customer_message"), ("Agent", "agent_says"),
                              ("Action", "action"), ("Order", "order")):
            text = r[column].replace(". Items: ", ".\nItems: ").replace("; ", ";\n")
            body = "\n".join(textwrap.fill(line, 88, initial_indent="  ", subsequent_indent="  ")
                             for line in text.splitlines())
            print(f"{title}:\n{body}")
        answer = ""
        while answer not in ("a", "r", "q"):
            answer = input("[a]pprove, [r]eject or [q]uit: ").strip().lower()
        if answer == "q":
            break
        r["verdict"] = "approve" if answer == "a" else "reject"
        r["note"] = input("Note (optional): ").strip()
        with SHEET.open("w", newline="", encoding="utf-8-sig") as f:
            sheet = csv.DictWriter(f, fieldnames=list(rows[0]))
            sheet.writeheader()
            sheet.writerows(rows)
    print("Saved. When all are done: python -m secondlook.labels score")


def score() -> None:
    key = json.loads(KEY.read_text("utf-8"))
    with SHEET.open(newline="", encoding="utf-8-sig") as f:
        labeled = {r["id"]: r["verdict"].strip().lower() for r in csv.DictReader(f)}
    done = {i: v for i, v in labeled.items() if v in ("approve", "reject")}
    if not done:
        sys.exit("No verdicts yet.")
    pairs = [(key[i]["correct"], v) for i, v in done.items()]
    value = kappa(pairs)
    print(f"Labeled {len(done)} of {len(labeled)}. Agreement {sum(a == b for a, b in pairs) / len(pairs):.0%}, "
          f"Cohen's kappa {'undefined (only one label used)' if value is None else f'{value:.2f}'}.")
    for i, v in done.items():
        if v != key[i]["correct"]:
            print(f"  item {i} ({key[i]['source']}): planted as {key[i]['correct']}, labeled {v}")
    print(f"If an item is arguable (not just missed), add its name to {bank.DISPUTED_PATH.name} "
          "and it will not be planted.")


if __name__ == "__main__":
    if sys.argv[1:2] == ["export"]:
        export(*map(int, sys.argv[2:3]))
    elif sys.argv[1:] == ["label"]:
        label()
    elif sys.argv[1:] == ["score"]:
        score()
    else:
        sys.exit(__doc__)
