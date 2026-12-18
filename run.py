"""Start the demo store and SecondLook together:  .venv\\Scripts\\python run.py

`python run.py reviewer NAME` adds a login for another reviewer.
`python run.py openapi` writes web/openapi.json for the front-end types.
`python run.py evaluate [count]` scores labeled examples with the checker (needs OPENAI_API_KEY, costs money).
`python run.py experiment draft | build | NAME | report` runs the comparison experiment; NAME is one tester's session.
`python run.py attack` tries to talk the checker round with instructions in the message (costs money).
"""

import json
import os
import re
import secrets
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent
TOKENS = ROOT / ".tokens.json"
NAMES = ("SECONDLOOK_AGENT_TOKEN", "SECONDLOOK_REVIEWER_TOKEN", "SECONDLOOK_UPSTREAM_TOKEN")


def tokens() -> dict[str, str]:
    """Generated once, kept out of git."""
    if not TOKENS.exists():
        TOKENS.write_text(json.dumps({n: secrets.token_urlsafe(24) for n in NAMES}, indent=2))
    return json.loads(TOKENS.read_text())


def add_reviewer(name: str) -> None:
    all_tokens = tokens()
    others = dict(p.split("=", 1) for p in all_tokens.get("SECONDLOOK_REVIEWERS", "").split(",") if p)
    if name != "reviewer" and name not in others:
        others[name] = secrets.token_urlsafe(24)
        all_tokens["SECONDLOOK_REVIEWERS"] = ",".join(f"{n}={t}" for n, t in others.items())
        TOKENS.write_text(json.dumps(all_tokens, indent=2))
    print(f"Token for {name} is in {TOKENS.name}. Restart run.py to load it.")


if __name__ == "__main__":
    env = {
        # Far above real practice (1-2%), so a short demo session produces something to score.
        "SECONDLOOK_TEST_RATE": "0.3",
        "SECONDLOOK_TRACES": str(ROOT / "traces.jsonl"),
        "SECONDLOOK_CASES": str(ROOT / "cases.json"),
        **os.environ, **tokens(),
    }
    if sys.argv[1:2] == ["reviewer"] and len(sys.argv) == 3:
        add_reviewer(sys.argv[2])
        sys.exit()
    if sys.argv[1:] == ["openapi"]:
        os.environ.update(env)
        os.environ.pop("SECONDLOOK_TRACES")
        from secondlook.app import app

        (ROOT / "web" / "openapi.json").write_text(json.dumps(app.openapi(), indent=2))
        sys.exit()

    from secondlook import bank

    if sys.argv[1:] == ["attack"]:
        sys.exit(subprocess.run([sys.executable, "-m", "secondlook.attack"], env=env, cwd=ROOT).returncode)
    if sys.argv[1:2] == ["experiment"]:
        if sys.argv[2:3] and sys.argv[2] in ("draft", "build", "report"):
            sys.exit(subprocess.run([sys.executable, "-m", "secondlook.experiment", *sys.argv[2:]],
                                    env=env, cwd=ROOT).returncode)
        if len(sys.argv) != 3 or not re.fullmatch("[a-z0-9_-]+", sys.argv[2]):
            sys.exit("Use: python run.py experiment draft | build | report | a tester's name in lower case")
        (ROOT / "experiment").mkdir(exist_ok=True)
        env |= {"SECONDLOOK_EXPERIMENT": "1", "SECONDLOOK_DB": str(ROOT / "experiment" / f"{sys.argv[2]}.db"),
                "SECONDLOOK_TTL": str(30 * 24 * 3600)}  # a session may be finished another day

    if sys.argv[1:2] == ["evaluate"]:
        store = subprocess.Popen([sys.executable, ROOT / "store" / "store.py"], env=env)
        try:
            sys.exit(subprocess.run([sys.executable, "-m", "secondlook.evaluate", *sys.argv[2:]],
                                    env=env, cwd=ROOT).returncode)
        finally:
            store.terminate()

    Path(env["SECONDLOOK_CASES"]).write_text(json.dumps(bank.case_records(bank.traffic()), indent=2), "utf-8")
    store = subprocess.Popen([sys.executable, ROOT / "store" / "store.py"], env=env)
    try:
        print(f"Review screen  http://127.0.0.1:8000/ui/\nAgent endpoint http://127.0.0.1:8000/mcp\n"
              f"Tokens are in  {TOKENS.name}", flush=True)
        subprocess.run([sys.executable, "-m", "uvicorn", "secondlook.app:app", "--port", "8000"], env=env, cwd=ROOT)
    finally:
        store.terminate()
