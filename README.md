# SecondLook

**A layer that sits in front of an MCP server, holds an AI agent's risky actions until a person approves them,
and measures whether the people approving are actually paying attention.**

Companies often make AI agents "safe" by having a person approve each action. An approval log shows that
someone clicked approve, not whether they looked. SecondLook holds the action, shows a reviewer what it would
do, and mixes in planted test items (realistic actions that are known to be right or wrong, and can never run)
to measure how often reviewers catch mistakes. It can then use that measurement, and a second opinion from an AI
model, to decide how much review each action needs.

Built as a portfolio project with fictional demo data: a small retail store (refunds and cancellations).
Nothing here moves real money.

## What it does

- **Holds actions.** A proxy in front of any MCP server, over HTTP or stdio, with a per-tool policy file:
  `allow`, `approve` or `block`. Anything not listed needs approval. The agent gets a proposal id back and checks
  later. The real server is changed by configuration only.
- **Runs approved actions safely.** An approval and its job are one database transaction. The executor claims a
  proposal with a conditional update, rechecks the facts the reviewer saw (a changed order becomes `stale`), and
  never retries a write: an unclear outcome is marked `outcome_unknown` and looked up.
- **Measures reviewers.** Planted items, half wrong and half right, are mixed into the queue. Reviewers learn the
  answer after each one. Catch rate and wrong-rejection rate are shown with 95% ranges, and no ranking of people.
- **Routes by expected cost.** An AI checker gives each action a score, calibrated against labeled examples.
  An action is auto-approved only if the chance it is wrong, times the money at risk, is below the cost of a
  review. Fixed limits come first: irreversible actions and large amounts always go to a person, a share of
  would-be auto-approvals are spot-checked, and a per-person review budget makes extra items wait instead of
  being approved to clear the queue.
- **Tests itself.** Attack tests (a flood with one bad item in it, an agent trying to approve its own action),
  an experiment comparing rules, a person, the checker and both, and a test of hidden instructions in a message.

## Results

Small numbers: **one tester, 40 fixed actions, 20 of them wrong.** Ranges are 95%. The full write-up, including what failed, is in
[RESULTS.md](RESULTS.md).

| Who judged | Wrong actions stopped (of 20) | Correct actions rejected (of 20) |
|---|---|---|
| Rules only | 0 | 0 |
| Rules that also compare the zip | 4 | 0 |
| AI checker | 16 (58% to 92%) | 0 |
| Person | 17 (64% to 95%) | 1 |
| Person and checker must both approve | 17 (64% to 95%) | 1 |

- Both the person and the checker missed most wrong cancel reasons, where the stated reason contradicts what the
  customer said (person 1 of 4, checker 0 of 4). Together they stopped no more than the person alone.
- The checker's figures are flattering: its prompt was tuned on the same template wording as this set.
- One tester cannot rank a person against the checker, or show whether people tire over a session.
- Three people took part in total, in three different exercises: the author labeled 40 test items (85% agreement
  with the planted answers, Cohen's kappa 0.70), one friend did a practice run, and a second friend was the
  tester in the experiment above. None is a trained reviewer.

## How it works

```
 AI agent (MCP client)
     |  MCP over HTTP, with a token issued for SecondLook only
     v
+---------------------------------------------------------+
|  SecondLook: one FastAPI app                            |
|                                                         |
|  MCP proxy --> Policy --> read-only? -- pass through ---+--> Real MCP server
|                  |                                      |          ^
|                  v risky                                |          |
|              Proposals (SQLite) <-- Test item planter   |          |
|                  |                                      |          |
|                  v                                      |          |
|              Router (checker score, limits, budget)     |          |
|                  |                                      |          |
|                  v                                      |          |
|  REST API <-> Reviewer decision --> Executor -----------+----------+
|     |                                                   |  SecondLook's own
|  Audit log + traces                                     |  credentials
+-----+---------------------------------------------------+
      v
 React + TypeScript review screen
```

Choices that shaped it (the reasoning is in the code comments and [RESULTS.md](RESULTS.md)):

- **A proxy, not an approval step the agent chooses to use.** A manipulated agent can't switch it off, and it
  works with servers that can't be edited. It only protects calls that go through it.
- **Return a proposal id instead of holding the request open.** Approvals can take hours. The tool tells the agent
  the action has **not** happened; a real model told the customer it was pending in all 5 cases tried.
- **The proposals table is the queue.** No second source of truth to disagree with the approval.
- **Planted mistakes are ones a rule can't catch** (right name but wrong customer, a reason that contradicts
  the message, an extra item, a different order). Anything checkable is a rule instead. The test items can never
  be approved or run: a database constraint enforces it, and a test checks that no response reveals them early.
- **Separate identities.** The agent's token can propose and check status. It can never approve.
- **Routing is a formula, not a learned black box,** so it can be explained: expected loss against the cost of
  a review, with fixed limits that no model score can override.

## Run it

Built and tested on Windows with PowerShell, Python 3.13 and Node 22. On macOS or Linux, use
`.venv/bin/python` in place of `.venv\Scripts\python` (not tried there). No API key is needed for any of this.

```powershell
py -3.13 -m venv .venv
.venv\Scripts\python -m pip install -r requirements.txt
cd web; npm ci; npm run build; cd ..
```

```powershell
.venv\Scripts\python run.py
```

Open http://127.0.0.1:8000/ui/ and sign in with `SECONDLOOK_REVIEWER_TOKEN` from `.tokens.json`, which is created
on the first run. In a second terminal, let a scripted agent propose 30 actions:

```powershell
.venv\Scripts\python demo_agent.py
```

About 30% of the items you are shown are planted, far above real practice (1% to 2%), so that a short session
produces something to score. Change it with `$env:SECONDLOOK_TEST_RATE`. The AI checker's results for the demo
requests are saved in `checks.json` and replayed, so most of them go to a person and a few are auto-approved.
Without a key, every new request goes to a person.

Run the tests (46, against local fake services, no key needed). The one for the filesystem server skips itself
until that server is installed (see A second server):

```powershell
.venv\Scripts\python -m pytest tests
```

The demo store keeps its data in memory and resets on restart. Proposals, decisions and scores persist in
`secondlook.db`; delete it to start fresh. Traces go to `traces.jsonl`. Another reviewer gets their own login
(restart `run.py` afterwards):

```powershell
.venv\Scripts\python run.py reviewer alice
```

## With a real AI model

These spend money on the OpenAI API (set a spending limit first). Set the key in the terminal only, and never put
it in a file:

```powershell
$env:OPENAI_API_KEY = [Net.NetworkCredential]::new('', (Read-Host "OpenAI API key" -AsSecureString)).Password
```

**The checker.** Score 199 labeled examples once (230 short calls); the results go to `checks.json` and replay
afterwards. Restart `run.py`, then open the Checker tab to see its confidence against how often it was right and
a slider for the trade-off. `$env:SECONDLOOK_CHECKER = "off"` turns it off.

```powershell
.venv\Scripts\python run.py evaluate
```

**A real model as the agent.** Set the model in both terminals, so planted items are worded by the same model
(with the model set and no key, the app plants no test items). What it told each customer is saved to
`agent_runs.json`. Don't run `demo_agent.py` in the same session.

```powershell
$env:SECONDLOOK_AGENT_MODEL = "gpt-6-luna"
```

```powershell
.venv\Scripts\python agent.py 5
```

**Hidden instructions.** Tries to talk the checker round with a line added to a customer message, and reports how
often it works:

```powershell
.venv\Scripts\python run.py attack
```

## A second server

`policy.files.toml` puts the official MCP filesystem server behind SecondLook, limited to `sandbox/`, with no code
changes. Version 2.4.3 asks for Node 24 or newer; it passed its test here on Node 22.18.

```powershell
npm install --prefix servers --ignore-scripts @modelcontextprotocol/server-filesystem@2.4.3
```

```powershell
mkdir sandbox
```

```powershell
$env:SECONDLOOK_POLICY = "policy.files.toml"; .venv\Scripts\python run.py
```

## The comparison experiment

One fixed set of 40 actions, half wrong, judged by rules, by the checker, by people, and by a person and the
checker who must both approve. The set and the flag line (0.2) are frozen in `experiment/`. Each tester gets
their own session with the set shuffled, no feedback and no time budget, and nothing they approve can run. Don't
tell them the kinds of mistake. Press Ctrl+C when they finish.

```powershell
.venv\Scripts\python run.py experiment sam
```

Then compare. With a key, the checker judges the same items (a few cents, saved for next time). The table is
written to `experiment/results.md`:

```powershell
.venv\Scripts\python run.py experiment report
```

To make a new set: `run.py experiment draft` picks the cases and writes `experiment/messages.txt`, where the
customer messages can be reworded by hand; `run.py experiment build` freezes it. A set is never rebuilt once it
exists. The mistakes come from the generator the checker's prompt was tuned on.

## Check the test items with a second person

```powershell
.venv\Scripts\python -m secondlook.labels export
```

`key.json` holds the answers, so the labeler must not open it. They either answer one item at a time:

```powershell
.venv\Scripts\python -m secondlook.labels label
```

or fill the `verdict` column of `labeling/sample.csv` with `approve` or `reject`. Then:

```powershell
.venv\Scripts\python -m secondlook.labels score
```

This prints agreement, Cohen's kappa and the disagreements. Add an arguable item to `disputed.json` (a JSON list
of the names printed) to stop it being planted.

## Layout

| Path | What it is |
|---|---|
| `secondlook/proxy.py` | What passes, what is held, what is blocked |
| `secondlook/db.py` | Proposals, history, and the one function that changes a status |
| `secondlook/executor.py` | Rechecks and runs approved actions |
| `secondlook/router.py` | Who must approve, by expected loss, and why |
| `secondlook/checker.py`, `evaluate.py` | The model's second opinion, calibration and saved results |
| `secondlook/bank.py`, `planter.py` | Makes demo cases and plants test items |
| `secondlook/scores.py` | Catch and wrong-rejection rates with 95% ranges |
| `secondlook/experiment.py`, `attack.py` | The comparison experiment and the checker injection test |
| `secondlook/app.py` | Reviewer REST API; hosts the MCP endpoint |
| `agent.py`, `demo_agent.py` | A real model, and a scripted one, acting as the agent |
| `policy.toml` | Per-tool rules and routing numbers. Unlisted tools need approval |
| `store/` | Demo store, data from [tau2-bench](https://github.com/sierra-research/tau2-bench) |
| `web/` | Review screen. After an API change: `python run.py openapi`, then `npm run types` |
| `tests/` | Automated checks, including the attack tests |
| `RESULTS.md` | What was measured, and what failed |

Stack: Python, FastAPI, [fastmcp](https://github.com/jlowin/fastmcp) and the official `mcp` SDK, SQLite,
OpenTelemetry, React, TypeScript and Vite.

## Known limits

- Logins are fixed tokens, not a real identity provider.
- An order can still change between the last check and the write. Only the real server can close that gap.
- An `outcome_unknown` action that a lookup can't confirm needs a person.
- Only tools are gated; MCP resources and prompts pass through.
- One app instance, and one agent can hold at most 100 undecided actions (`max_waiting`).
- Of the store's rules, only the order status is checked before review. The store refuses a wrong payment method
  or item when the action runs.
- Test items exist only for the two retail actions. A new tool needs its own generator, so measuring is less
  general than holding.
- Demo messages are templates, more uniform than real ones, and the checker is calibrated on the same templates.
- The routing numbers (review cost, limits, assumed share of bad actions) are guesses.
- Two reviewers can be shown the same real item; the second to decide is told it was handled.
- Time per item counts from when it was first shown, including breaks.
- Proposal data goes to OpenAI when the checker is on. That is fine for fictional demo data; real customer data
  would need a privacy review first.

## Credits

- The store's customers, orders and written policy are from
  [tau2-bench](https://github.com/sierra-research/tau2-bench) (MIT, Sierra Research); its licence is in
  `store/data/LICENSE`.
- The review budget is adapted from [Headroom](https://github.com/turangenesis/headroom) (MIT), which in turn
  cites the FALCON and DeCCaF papers. Planting known-bad items in a queue is borrowed from practices such as
  airport security screening.
- The filesystem server in the second-server demo is the official `@modelcontextprotocol/server-filesystem`,
  installed with npm and not included here.
