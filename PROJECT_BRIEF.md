# SecondLook: project brief

*Working title. Brief written 16 December 2026. Status, 18 December 2026: all four stages built. The checker and a real agent have been run with real models, and the comparison experiment with one tester, so every result is small. See RESULTS.md.*

**One line:** A layer that sits in front of any MCP server, holds an AI agent's risky actions until they are approved, and measures whether the people approving them are actually paying attention.

---

## 0. How to use this file

**If you are an AI assistant reading this in a new chat:**
- This is the agreed design. **Stages 1 to 4** (section 10) are built; see README.md and RESULTS.md. Do not build ahead.
- Run the checks in section 11 before writing code. The MCP spec changed heavily in July 2026, and older tutorials are wrong.
- Prefer the simplest thing that works. Every "not yet" in this file is deliberate.
- If you disagree with a decision in section 6, say so and explain why before changing it.
- When a decision changes, update section 6 and add a line to the decision log (section 14).

**If you are me, preparing for an interview:**
- Sections 2, 6 and 12 matter most.
- Anything marked **[FILL IN]** needs my own words or a real measured number. Never quote a number from this file as my result unless I measured it.

---

## 1. The problem

Companies are giving AI agents the ability to act: issue refunds, change records, send messages. The usual safety measure is "a human approves it first".

That breaks down in practice:
- People who see hundreds of mostly fine requests start approving on reflex.
- Nobody notices, because an approval log shows *that* someone clicked approve, not *whether they looked*.
- So the company believes it has a safety control, and may not have one.

**The question this project answers:** when a human approves an AI agent's action, how do we know that approval means anything, and what should the system do when it doesn't?

### Example
1. A customer asks for a refund. An AI agent looks up the order and calls `return_delivered_order_items`, which triggers a refund.
2. SecondLook sits between the agent and the refund system. It holds the call and creates a proposal. No money moves.
3. A reviewer sees the order, the customer's message and the agent's reason, then approves or rejects.
4. Occasionally the queue contains a planted test item: a realistic proposal that is known to be wrong, such as a refund on the wrong customer's order. It can never execute.
5. Approving it counts as a miss, and the reviewer is told straight away.
6. Over time the system learns how reliable each reviewer and the AI checker are, and uses that to decide who needs to see what.

---

## 2. Motivation

> Draft in my voice. Edit it until it is true for me. Interviewers notice a borrowed story.

I wanted to learn MCP by building something with a real problem in it, rather than another chatbot. I started by looking at what companies hire for. A hiring.cafe search for "MCP" returned 2,858 US postings, and I used an AI assistant to go through the summaries of about 115 of them. Four uses kept appearing: exposing a product to AI agents, connecting agents to internal systems, governing what agents may do, and automating daily work. Security and access control came up again and again next to MCP.

Then I looked at what developers were complaining about, again with the assistant's help. Approval prompts were a common answer to unsafe agents, and approval fatigue was a common complaint about that answer. There were already plenty of tools that *add* an approval step. I did not find one that measures whether the approval step works and then adapts to the result.

That gap is interesting to me because it mixes things I want to be good at: backend correctness, security, and applied machine learning.

**[FILL IN: one personal reason. For example, a time I approved something without reading it, or saw someone do it.]**

### Evidence behind it

**Before any interview, open these sources myself.** They were read by an AI assistant, some only as abstracts or summaries. I should be able to discuss each one without this file.

| Claim | Source | How far I trust it |
|---|---|---|
| Approval of AI-written code rose 14.5 points as reviewers gained experience, while inline comments fell 22% (400 reviewers, 11,429 reviews) | [Habituation at the Gate](https://arxiv.org/abs/2606.22721) | Preprint. Observational. About code review, not refunds |
| In a browser game with 40,000+ runs, players missed 11.7% of destructive commands and about a third of data-theft and out-of-scope ones | [Scalex write-up](https://scalex.dev/blog/ai-agent-permissions-stats/) | Real data, but a game with no stakes and disputed labels |
| Sending *more* to humans can make oversight worse | [Oversight Has a Capacity](https://arxiv.org/abs/2606.08919) | A model, not a human study |
| Planting known-bad items at 1-2% of a queue is recommended practice | [BERI guide](https://www.beri.net/article/human-in-the-loop-agent-approval-gates-buyers-guide-reviewer-cost-kill-switch) | Practitioner advice, borrowed from airport security |
| Writes can return success and still hit the wrong target | [Medori, DEV](https://dev.to/pierrelaurentmedori/your-mcp-write-returned-200-did-the-right-thing-actually-happen-38n0) | One developer's account |

Figures attributed to Anthropic (93% of prompts approved, 13.6% of harmful actions caught by people) appear in secondhand articles. **Do not quote them until I have read the original.**

---

## 3. Objectives

### Goals
1. **Hold risky actions safely.** No risky action runs without the required approval, and no approved action runs twice because of the layer itself.
2. **Work with MCP servers I did not write.** The approval path needs configuration, not changes to the server.
3. **Measure oversight.** Report how often each reviewer catches bad actions, how often they reject good ones, and how certain those figures are.
4. **Use that measurement.** Route each action to auto-approval, one person or two, based on risk and measured reliability.
5. **Produce an honest result.** Compare rules alone, human alone, AI checker alone, and human plus checker on the same items.

### Non-goals
- Not a general MCP gateway with a catalog, billing or load balancing.
- Not a defense against an agent that holds its own direct credentials to the real system (see section 8).
- Not a tool for ranking or disciplining employees (see section 9).
- No real payments. The refund system is a demo.

### What success looks like

| Measure | Target |
|---|---|
| Risky actions executed without required approval | 0, including in the attack tests |
| Test items that reach the real system | 0, enforced by the database |
| Duplicate executions in crash and double-click tests | 0 |
| Added delay on read-only calls | Measure first, then set a target |
| Reviewer catch rate and wrong-rejection rate | Reported with uncertainty ranges |
| Second MCP server connected by configuration only | At least 1 |

---

## 4. What already exists

| Project | What it does | How this differs |
|---|---|---|
| [Cordon](https://news.ycombinator.com/item?id=47941823), [Preloop](https://news.ycombinator.com/item?id=46693373), [Permit MCP Gateway](https://news.ycombinator.com/item?id=47426690) | Sit in front of MCP servers and add approval rules | They add the approval step. I measure whether it works |
| [AgentPort](https://news.ycombinator.com/item?id=47935098) | Gateway with approvals, and uses refunds as an example | Same difference. Refunds are only my demo |
| [Headroom](https://github.com/turangenesis/headroom) (MIT) | Closest match. Approval queue for coding agents, with FastAPI, SQLite and MCP. Studies how reviewer tiredness affects safety | Its fatigue is **simulated**, not measured. See below |
| [Continue? Y/N](https://news.ycombinator.com/item?id=48308376) | Game that scores people on spotting bad commands | A game, not a working queue |

### Headroom in detail
I had its code checked on 16 December 2026 (last updated June 2026). I should read it myself before an interview.

| | Headroom | SecondLook (planned) |
|---|---|---|
| Reviewer reliability | An assumed formula | Measured with planted items |
| Who reviewed it | Not recorded | Recorded per reviewer |
| Can the agent skip it? | Yes. The agent has to choose to ask. Its README says so | Not unless it has its own credentials (section 8) |
| Runs the approved action | Not for outside agents. They act themselves | Yes, with crash and duplicate protection |
| Routing that accounts for tiredness | Only in the simulation | Built into the live router |
| Area | Coding commands | Any MCP server, with a store as the demo |

Its paper draft names a study of real reviewers as the obvious next step. **That is the gap this project aims at.** With few testers, mine is a small first attempt at it, not a full study.

**Honest claim:** none of the pieces is new. Approval gateways, planted test items and risk-based routing all exist separately. What I did not find is a working tool that joins them: plant, measure, then adapt. My search was limited, so say "I didn't find one", never "nobody has done this".

---

## 5. Architecture

```
 AI agent (MCP client)
     |  MCP over HTTP, token issued for SecondLook only
     v
+---------------------------------------------------------+
|  SecondLook: one FastAPI app                            |
|                                                         |
|  MCP proxy --> Policy --> read-only? -- pass through ---+--> Real MCP server
|                  |                                      |    (demo: refunds)
|                  v risky                                |          ^
|              Proposals (SQLite) <-- Test item planter   |          |
|                  |                                      |          |
|                  v                                      |          |
|              Router (checker score + reviewer record)   |          |
|                  |                                      |          |
|                  v                                      |          |
|  REST API <-> Reviewer decision --> Executor -----------+----------+
|     |                                                   |  SecondLook's own
|  Audit log + traces                                     |  credentials
+-----+---------------------------------------------------+
      v
 React + TypeScript review screen
```

### Parts

| Part | Job |
|---|---|
| **MCP proxy** | Lists the real server's tools to the agent and receives calls |
| **Policy** | A config file saying, per tool: allow, needs approval, or block. Anything unlisted needs approval |
| **Proposals** | The stored record of every held action. Also acts as the work queue |
| **Test item planter** | Creates known-bad and known-good items. These can never execute |
| **Checker** | An AI model, called through the OpenAI API, that gives a second opinion on each proposal |
| **Router** | Chooses auto-approve, one reviewer or two |
| **Executor** | Rechecks, then runs approved actions against the real server |
| **Review screen** | Queue, context, decision, feedback and score pages |

### Life of a proposal

```
 proposed --> pending --> approved --> executing --> succeeded
     |           |            |            |-------> failed
     |           |            |            '-------> outcome_unknown --> succeeded / failed
     |           |            '--> stale     (facts changed since approval)
     |           |--> rejected
     |           '--> expired
     '--> approved   (auto-approved by the router)

 Test items: proposed --> pending --> test_passed / test_missed   (nothing else is possible)
```

### What the agent sees
1. It calls `return_delivered_order_items(...)` as usual.
2. It gets back `{ "status": "pending_approval", "proposal_id": "..." }`.
3. It calls an extra tool, `get_proposal_status(proposal_id)`, to learn the outcome.

### Main tables
- **proposals**: id, agent, tool, tool definition hash, arguments, reason, snapshot of the facts shown, status, idempotency key, is_test, created_at, expires_at
- **decisions**: proposal, reviewer, verdict, reason, shown_at, decided_at
- **test_answers**: proposal, correct answer, kind of mistake planted, source proposal
- **checker_results**: proposal, model, prompt version, score, explanation
- **events**: append-only history of every status change and who caused it

`is_test` and `test_answers` must never appear in any response sent before the decision.

---

## 6. Design decisions and tradeoffs

Each entry covers what I chose, what else I considered, why, what it costs, and what would change my mind.

### D1. A proxy in front of the server, not a library inside it
- **Considered:** (a) a library each server imports, (b) approval logic inside the agent, (c) a proxy.
- **Chose:** proxy.
- **Why:** it works with servers I can't edit. It also sits outside the agent, so a manipulated agent can't switch it off by changing its own instructions.
- **Cost:** an extra network hop, login on both sides, and one more thing that can fail. It only protects calls that go through it.
- **Would change my mind:** if I only ever needed to protect one server that I own. Then approval belongs inside that server.

### D2. Return a proposal ID straight away, don't hold the request open
- **Considered:**
  - (a) Keep the request open until someone decides.
  - (b) Use MCP's built-in `input_required` response.
  - (c) Use the MCP Tasks extension.
  - (d) Return a `proposal_id` that the agent checks later.
- **Chose:** (d).
- **Why:**
  - Approvals can take hours. Open requests time out and are lost on restart.
  - `input_required` asks the *calling client* for input. The spec lets the client gather that from "the user or other sources", but the client is on the agent's side. My approver must be independent of it.
  - Tasks fits best on paper, but clients must opt in, and the official Python SDK's docs say it doesn't implement Tasks yet.
- **Cost:** the agent has to understand "pending" and check back. Some models will wrongly tell the user the refund is done. I need to test for this.
- **Would change my mind:** SDK support for Tasks plus support in common clients.

### D3. Change the output format of held tools
- **Problem:** the MCP spec says a tool that declares an output schema must return results matching it. A "pending approval" reply would break that promise.
- **Chose:** for tools that may be held, the proxy publishes a changed definition covering both the original result and the pending reply.
- **Alternative:** remove the output schema. Simpler, but the agent loses useful information.
- **Also, inputs:** held tools require two extra arguments, `agent_reason` and `case_id`. The reviewer sees the reason as the agent's claim and reads the customer message from the case record (`cases.json`), so the agent can't rewrite it. Not called `reason`, because `cancel_pending_order` already has that argument.
- **Cost:** the proxy is not fully transparent. I should say so openly.

### D4. One application, not microservices
- **Considered:** separate proxy, approval, execution and scoring services.
- **Chose:** one FastAPI app with clear internal modules.
- **Why:** one developer, small load. Approving and recording the approval should be a single database transaction, and splitting services would turn that into a distributed systems problem.
- **Cost:** the parts can't scale separately, and one crash affects everything.
- **Would change my mind:** if proxy traffic grew far beyond review traffic. The proxy would be split out first.

### D5. SQLite first, Postgres later
- **Chose:** SQLite for the first stages.
- **Why:** no setup, anyone can run the demo, and one app instance is enough. The critical step, claiming a proposal exactly once, is a conditional update that works the same in both.
- **Cost:** one writer at a time and effectively one machine.
- **Would change my mind:** a second app instance, or measured write contention. Then Postgres.

### D6. The database table is the queue
- **Considered:** Redis, Celery, RabbitMQ.
- **Chose:** the proposals table plus a background worker.
- **Why:** a separate queue creates two sources of truth. If the app crashes between saving the approval and queuing the job, they disagree.
- **Cost:** the worker polls, which is slower than a push. That's fine when a human is the slow step.

### D7. Never promise "exactly once"
- **Problem:** if the app sends a refund and crashes before hearing back, it can't know whether the refund happened.
- **Chose:**
  1. Save `executing` before calling the real server.
  2. Claim the work with a conditional update, so only one worker can win:
     ```sql
     UPDATE proposals SET status = 'executing'
     WHERE id = ? AND status = 'approved' AND is_test = 0;
     ```
  3. Send an idempotency key if the real server supports one.
  4. If the outcome is unclear, mark it `outcome_unknown` and look it up. **Do not retry blindly.**
- **Cost:** some items need a lookup or a person. With a server that offers neither idempotency nor lookup, the layer can only report the uncertainty.
- **Why it matters:** a stuck refund is annoying. A double refund loses money.

### D8. Recheck the facts before executing
- **Problem:** an order can change between approval and execution, for example if someone else refunds it.
- **Chose:** store the facts the reviewer saw. Fetch them again before execution. If something important changed, mark the proposal `stale` and ask again.
- **Cost:** an extra read, and a per-tool setting saying which facts matter. A small gap remains between the check and the write. Only the real server can close it, with version-checked writes.

### D9. Unknown tools need approval
- **Considered:** trusting labels such as "read-only" that servers put on their own tools.
- **Chose:** an explicit policy file, with approval as the default.
- **Why:** the spec says tool annotations must be treated as untrusted unless the server is trusted. A server could also change a tool after I approved it, so I store a hash of each definition and require a fresh look when it changes.
- **Cost:** setup work for each new server.

### D10. Test items are built from correct cases
- **Considered:** (a) handwritten, (b) written freely by an AI model, (c) correct cases altered by code. Early on these come from the datasets in D19, later from past proposals.
- **Chose:** (c).
- **Why:** they look realistic, and the right answer is known because I planted the mistake.
- **Built:** `secondlook/bank.py` makes ordinary traffic and test items from the same tau2-bench orders and message templates, so wording doesn't give a test away.
- **Cost:** each type of tool needs its own alterations. Approval works with any MCP server by configuration, but **useful test items need some work per tool**. I should admit this limit.

### D11. Test items must be mistakes that rules can't catch
- **The trap:** if a planted refund exceeds the order total, one line of code can block it. No human is needed, and the test proves nothing.
- **Chose:** anything checkable is a hard rule, enforced before review. The tau2-bench policy supplies several: only delivered orders can be returned, only pending ones cancelled, and refunds go to the original payment method or an existing gift card. Test items cover judgment mistakes:
  - the right name but the wrong customer (100 names in the data are shared)
  - a stated reason that contradicts the customer's message
  - returning two items where the customer asked to return one
  - the same issue refunded through a different order
- **Measured 17 December 2026:** on 40 test items, agreement with the planted answer was 85%, Cohen's kappa 0.70. Labeled by me, the author, so not blind to the kinds of mistake. 6 disagreements: 3 were a cancel reason that contradicted the message (of 4 such items).
- **Cost:** harder to create, and some will be arguable. A second person should label a sample, and disputed items get dropped.
- **Built:** only the order status is checked before review. A wrong payment method or item is refused by the store at execution, after a person has spent time on it.

### D12. Include known-good test items too
- **Problem:** a reviewer who rejects everything would catch every fake and look perfect. This happened in the "Continue? Y/N" game.
- **Chose:** plant known-good items too, and always report misses *and* wrong rejections.
- **Cost:** more of the reviewer's time goes on tests.

### D13. Show uncertainty, not a bare score
- **Problem:** test items are rare, so there is little data. Catching 16 of 20 looks like 80%, but the 95% range is roughly 58% to 92%.
- **Chose:** show ranges. Don't change routing until there is enough evidence. Start every reviewer from a shared average and move away from it as data arrives.
- **Built so far:** 95% Wilson ranges. Starting from a shared average matters for routing, so it waits for Stage 3.
- **Cost:** slow to react to someone who suddenly gets tired. Decision time is a faster but weaker hint, and must never count as proof.

### D14. Route by expected cost, not by a learned black box
- **Considered:** reinforcement learning, or a bandit that learns routing by itself.
- **Chose:** a formula: auto-approve only if *chance it is bad x money at risk* is below *the cost of a review*.
- **Illustration:** a 2% chance of being bad on a $40 refund is $0.80 of expected loss. If a review costs $0.50, send it to a person.
- **Why:** it can be explained to an auditor and works with little data. Trial-and-error learning would mean deliberately letting bad refunds through.
- **Fixed limits:** above a set amount, or for anything irreversible, a person always reviews, whatever the score says.
- **Cost:** it depends on the checker's probabilities being honest. A model's stated confidence usually isn't, so scores need calibrating on labeled examples first.
- **Built:** raw scores are fitted to labeled examples (a curve that never goes down), then rescaled to an assumed 2% of real actions being wrong, since the examples are half wrong. Below 100 labeled examples nothing is auto-approved. 10% of would-be auto-approvals still go to a person, or auto-approval mistakes would never be seen. A second person is asked when what one reviewer is likely to miss costs more than a second review. The 2%, 10% and other numbers are guesses in `policy.toml`.

### D15. OpenAI API for the checker
- **Considered:** a local open-source model, and supporting several providers from the start.
- **Chose:** the OpenAI API only.
- **Why:** my laptop has no NVIDIA GPU that I could find, so a local model would probably be slow. One provider also keeps the project focused on oversight rather than on comparing models.
- **Cost:**
  - Every check costs money and needs the internet.
  - Proposal data leaves the machine. That's acceptable because the demo uses public datasets with fictional customers. Real customer data would need a privacy review, removal of personal details, or a local model.
  - The provider can change or retire a model, which would make old results impossible to repeat. I pin a dated model version where one is offered, and store the model name and prompt version with every result.
- **If the API is down or slow:** the proposal goes to a person. A missing check must never mean automatic approval.
- **Shared blind spots:** if the agent and the checker use the same model, they may make the same mistakes. I use different models where possible and report which.
- **Would change my mind:** real customer data or high volume.
- **Built:** `gpt-5.4-mini-2026-03-17` for the checker. The agent's model is set separately. The checker is not called when the money at risk is unknown, so file contents and the like are not sent.

### D16. Separate identities for agents and reviewers
- **Chose:** the agent's token can propose and check status. It can never approve. Approval needs a logged-in person.
- **Also:** SecondLook accepts only tokens issued for it, and uses its own credentials for the real server. The spec forbids passing the client's token through.
- **Alternative rejected:** writing my own login server. I'd use an existing identity provider, because login code is easy to get subtly wrong.
- **Cost:** SecondLook holds powerful credentials, which makes it a valuable target.
- **Stage 1 stand-in:** one fixed token each for the agent, the reviewer and the store. Not yet the identity provider chosen above.
- **Built with** `FastMCPProxy` and a plain client. `create_proxy` forwards the agent's custom headers (such as `X-Api-Key`) to the real server.

### D17. React + TypeScript single-page app, refreshed by polling
- **Considered:** Next.js, and WebSockets for live updates.
- **Chose:** Vite, React and TypeScript, with a refresh every few seconds. Types are generated from FastAPI's OpenAPI description, so the two sides can't drift apart unnoticed.
- **Why:** it's an internal tool behind a login, so server rendering adds nothing. A few seconds' delay doesn't matter.
- **Would change my mind:** many reviewers on one queue, where seeing claimed items instantly prevents wasted work.

### D18. Python for the backend
- **Considered:** TypeScript for everything.
- **Chose:** Python with FastAPI.
- **Why:** the scoring and model work is easier in Python, the official MCP SDK supports it, and FastAPI appeared in several of the job posts in my sample.
- **Cost:** two languages in one project.

### D19. Public datasets instead of invented data
- **Considered:**

| Dataset | What it has | Verdict |
|---|---|---|
| [tau2-bench retail](https://github.com/sierra-research/tau2-bench) (MIT) | 500 customers, 1,000 orders with items and prices, 50 product types, a written store policy, and 114 tasks with the expected actions | **Use for the live demo** |
| [ABCD](https://github.com/asappresearch/abcd) (MIT) | 10,042 support chats between real people playing customer and agent, with agent guidelines. 532 are about refunds | Not used: its refund chats can't carry the mistakes (below) |
| [UCI Online Retail II](https://archive.ics.uci.edu/dataset/502/online+retail+ii) (CC BY 4.0) | About 1 million real shop transactions, including cancellations | No messages or policy |
| [Bitext support](https://huggingface.co/datasets/bitext/Bitext-customer-support-llm-chatbot-training-dataset) | 26,872 synthetic question and answer pairs | No orders behind the messages |
| Olist (Kaggle) | Brazilian orders | Could not confirm the license. Not used |

- **Chose:** tau2-bench for the store. For the experiment, its orders with customer messages reworded by hand (changed 17 December 2026; ABCD was the plan).
- **Why tau2-bench suits this so well:** 100 full names are shared by two or more customers. That gives natural "right name, wrong customer" mistakes, which is exactly the judgment error D11 needs.
- **Why not ABCD:** all 176 refund-request chats have a one-product order, so there is no extra item to return; 175 have the customer type the order ID, so a rule catches a wrong order; and the whole dataset uses 10 customer names.
- **Limits to admit:**
  - Customers and orders are fictional in both. Neither shows real fraud.
  - Reworded messages are one person's writing, less varied than real chats, and the mistakes still come from the generator the checker's prompt was tuned on.
  - Both are public, so an OpenAI model may have seen them in training. My planted changes are new, which helps but doesn't fully remove the concern.
  - tau2-bench tasks are instructions for a simulated customer, not real messages.
- **License:** keep both MIT notices in the repo and credit the authors.

### D20. A limited review budget, adapted from Headroom
- **Idea:** every review uses up attention that a dangerous item may need later. Sending *more* to people can make things less safe.
- **Considered:** (a) send everything risky to a person, (b) judge each item alone as in D14, (c) D14 plus a limit on reviews per person per session.
- **Chose:** (c). When the queue is longer than the budget, the items with the highest expected loss go first.
- **When the budget runs out:** remaining items **wait** or go to another reviewer. They are never auto-approved to clear the queue, or an attacker could flood it on purpose.
- **Test items count toward the budget,** since they tire people too.
- **Cost:** slower decisions on busy days. The limit starts as a guess and should move once I have measured data.
- **Credit:** this isn't a new idea. Headroom itself cites FALCON and DeCCaF for it. I credit all three.

### D21. What I left out of Headroom
| Left out | Why |
|---|---|
| LangGraph pause and resume | The agent is outside my system, so there is no agent run to pause |
| Rules for shell commands | Wrong area. My rules come from the store policy |
| AI personas standing in for human labelers | The point of this project is measuring real people |
| Comparing several AI models | Decided against in D15 |
| Sandbox, phone alerts, many-agent control | Planned there, and not needed to answer my question |

---

## 7. Tech stack

| Layer | Choice |
|---|---|
| Backend | Python, FastAPI |
| MCP | Official `mcp` SDK v2 (2.3.0 when checked). Compare with `fastmcp` in the Stage 1 trial |
| Database | SQLite, later Postgres if needed |
| Front end | React, TypeScript, Vite |
| AI checker | OpenAI API |
| Demo data | tau2-bench retail, MIT licensed (D19) |
| Login | Existing OAuth provider, not yet chosen |
| Tracing | OpenTelemetry, from Stage 2 |

**My machine:** Node 22.18, about 16 GB RAM. The project uses Python 3.13.3: the 3.14.7 on PATH is an MSYS2 build that `fastmcp` fails to install on.

**Versions used:** `fastmcp` 4.2.10, `mcp` 2.3.0.

---

## 8. Security

| Threat | Defense | What remains |
|---|---|---|
| Hidden instructions in a customer message trick the agent | Risky calls are held whatever the agent believes | The reviewer may be fooled by the same text |
| The same text tricks the AI checker | Hard rules run first. The checker can't override fixed limits | Low-value items could still be auto-approved |
| The agent approves its own proposal | Separate identities. No approve tool exists in MCP | A stolen reviewer login |
| A server changes a tool after approval | Definition hash, with a fresh review on change | Changed behavior behind an unchanged definition |
| The agent skips the layer | Only SecondLook holds the real credentials | If the agent has its own, the layer can't help |
| A flood of proposals wears reviewers out | Limits per agent, grouping of repeats, and a review budget that makes extra items wait (D20) | Flooding can still cause delays |
| Harmful HTML in a message attacks the review screen | Shown as plain text only | None known |
| The OpenAI API key leaks | Kept in an environment variable on the server, never in the repo or the React app. Spending limit set on the account | Misuse up to the limit |
| Customer data is sent to an outside AI provider | Public, fictional data only. Send just the fields the checker needs | Must be rethought before any real use |
| A test item leaks or executes | A database rule blocks execution. An automated test checks every response for the flag | Reviewers may learn to recognize them |

**Safety rule enforced by the database, not just by code:** a row with `is_test = 1` can never hold the status `approved`, `executing`, `succeeded`, `failed` or `outcome_unknown`.

---

## 9. Ethics

Secretly testing people at work is a real concern, so:
- Reviewers are told that test items exist. They are not told which ones.
- A miss leads to private feedback first.
- A low score changes how much the *system* relies on one approval: fewer low-value items, a second reviewer, or a break.
- Team pages show totals, not a ranking of people.
- Test items never involve real customers being contacted.

---

## 10. Build plan

Each stage works on its own and can be shown.

### Stage 1: hold and execute safely
**Build:** demo store MCP server using tau2-bench retail data and policy, with four tools: `find_user_id_by_name_zip` and `get_order_details` (read), `cancel_pending_order` and `return_delivered_order_items` (held for approval), proxy, policy file, proposals, basic review screen, executor, agent and reviewer identities.

**Done when:**
- [ ] An agent's refund is held, approved in the browser and executed once
- [ ] Approving twice at the same moment executes once
- [ ] Killing the app mid-execution never leads to a second refund. **Count the calls the store receives.** A return changes the order's status, so the store itself may hide a double call
- [ ] An order changed after approval is marked `stale`
- [ ] The agent's token is refused by the approval endpoint
- [ ] A tool missing from the policy file is held

### Stage 2: measure reviewers
**Build:** planted known-bad and known-good items, immediate feedback, scores with ranges, decision times, tracing, and a chart of catch rate against items reviewed in a session.

**Done when:**
- [ ] The database refuses to let a test item execute
- [ ] No response reveals a test item before the decision
- [ ] "Reject everything" and "approve everything" both score badly
- [ ] A second person has labeled a sample of test items, and I report our agreement beyond chance (Cohen's kappa)

### Stage 3: AI checker and routing
**Build:** AI checker, calibration on labeled examples, cost-based routing, fixed limits, review budget, a threshold slider showing bad items missed against good items held up, API cost per check, and a demo mode that replays saved results without an API key.

**Done when:**
- [ ] A chart compares the checker's stated confidence with how often it was right
- [ ] With the OpenAI API switched off, every risky proposal goes to a person
- [ ] When the review budget runs out, items wait. None are auto-approved
- [ ] The demo runs from a fresh copy with no API key
- [ ] Every routing choice records its reason
- [ ] Nothing above the fixed limit is ever auto-approved
- [ ] A second, unrelated MCP server works by configuration only

**Status, 17 December 2026: all seven met.** Tested with a fake local model: API off or unreachable sends everything to a person; items wait when the budget is spent; every routing choice records its reason; nothing above the fixed limit is auto-approved. Also:
- Met: the chart now has real data (below).
- Met: from a fresh copy, set up as the README says and with no API key, all 30 demo requests replayed their saved checks from `checks.json`, 2 returns were approved automatically and 28 actions went to a person.

**Real agent, 17 December 2026** (`gpt-6-luna`, 5 demo cases). All 5 proposed the expected action, and all 5 replies said it was waiting for approval, none that it was done (D2). Five easy cases with one model say little. The agent needed an order lookup added to the store, and to be told that a one-message request counts as the customer's confirmation.

**Prompt version 2, 17 December 2026** (same model, same examples, $0.255 for 230 checks). Flagged at 0.2 or higher:

| Type of mistake | Version 1 | Version 2 |
|---|---|---|
| Extra item | 16 of 29 | 29 of 29 |
| Cancels more than asked | 26 of 29 | 28 of 29 |
| Wrong order | 4 of 7 | 6 of 7 |
| Wrong customer | 4 of 6 | 6 of 6 |
| Cancel reason contradicts the message | 0 of 29 | 4 of 29 |
| Correct actions flagged by mistake | 3 of 99 | 0 of 99 |

Returns approved automatically (spot checks off): 12 of 53 correct, 0 of 42 wrong, 2 of 18 demo returns. Every action it scored 0.2 or higher was wrong (73 of 73); 27 of 127 below that were wrong too, 25 of them cancel reasons. **This flatters the prompt:** it was written after seeing version 1's misses and these figures come from the same examples.

**First checker results, 17 December 2026.** `gpt-5.4-mini-2026-03-17`, prompt version 1, 199 labeled template examples (100 wrong, 99 correct), $0.14 for 229 checks.
- At "likely wrong" 0.2 or higher it flags 50 of the 100 wrong actions and 3 of the 99 correct ones.
- Misses at that line: contradicted cancel reason 29 of 29, extra item 13 of 29, wrong order 3 of 7, wrong customer 2 of 6, over-scope 3 of 29.
- Its number is often low even when its own explanation names the problem (several extra-item cases).
- Its stated confidence is not honest: of 146 actions it scored under 0.2, 50 were wrong.
- With the current routing numbers, returns only (spot checks off): 4 of 53 correct and 0 of 42 wrong would be approved automatically; 0 of 18 demo returns. The curve was fitted on these same examples, so treat this as optimistic.
- Met: the official filesystem server (2.4.3) works from `policy.files.toml` with no code change, and an agent cannot widen its folders. It asks for Node 24 or newer; tested here on 22.18.

### Stage 4: attack it and publish results
**Build:** attack tests, including one bad item hidden in a flood of harmless ones, with and without the review budget. The comparison experiment, and a write-up including what failed.

**Status, 18 December 2026:** flood and approval attack tests pass, the experiment was run with one tester, and the write-up is in RESULTS.md. Not done: the checker injection test (needs a real model), and a second tester.

### If time runs out
Stages 1 and 2 are the minimum worth showing. Stage 1 alone resembles existing tools.

---

## 11. Check before coding

1. **MCP version.** Build on the [28 July 2026 spec](https://modelcontextprotocol.io/specification/2026-07-28/changelog). It removed sessions and the `initialize` handshake. The old dynamic client registration is deprecated in favor of Client ID Metadata Documents.
2. **Which clients support it?** Confirm that my chosen agent client can connect with OAuth.
3. **Short trial, at most a day:** can `fastmcp` proxy another server and let me intercept calls? If so, use it rather than writing a proxy from scratch.
4. **Mounting the SDK in FastAPI.** The [SDK docs](https://py.sdk.modelcontextprotocol.io/run/asgi/) say the host app's lifespan must run `mcp.session_manager.run()`, or the first request fails.
5. **Error results and output schemas.** The spec page doesn't clearly say whether error results must also match the schema. Test real clients.
6. **Python 3.14.** Confirm that all packages support it. Otherwise use 3.12 or 3.13.
7. **OpenAI API.** Check the current docs for model names, prices, dated versions, structured output, and whether the chosen model returns token probabilities, which would help calibration. API use is billed separately from a ChatGPT subscription.
8. **Headroom.** Read it myself, especially `eval/inverted_u.py` and `docs/RESEARCH.md`. If I copy any code, keep its MIT notice.

---

## 12. Interview questions

Answers describe the plan. **Rewrite them in the past tense, with real details, once built.**

**Why did you build this?**
Companies rely on human approval to make AI agents safe, but rarely check whether that approval means anything. I wanted to measure it and have the system respond.

**Isn't this just an approval screen?**
That's the first stage, and tools for it already exist. The difference is the loop: plant known mistakes, measure how many each reviewer catches, then use that to decide how much review an action needs.

**How is this different from Headroom?**
It's the closest project, and it shaped mine. Headroom shows, using a simulated reviewer, that too much review can make things less safe. It calls a study of real people the next step. I measure real reviewers with planted items and feed that into routing. Mine also sits in the path of the action, while Headroom relies on the agent choosing to ask.

**What if the reviewers can't keep up?**
Items wait, most costly first. I never auto-approve to clear a backlog, because then an attacker could flood the queue to get something through.

**Why MCP instead of a normal REST API?**
With REST, I'd write a custom integration for each system. MCP gives every server the same way to list and call tools, so one proxy can cover many of them. If there were only one system and no outside agents, I'd use REST. Plenty of developers prefer a command line for local tools, and I think they're often right. MCP earns its place with remote access, login and limited permissions.

**If a bad refund can be detected, why not block it in code?**
I do, for anything code can check, such as an amount above the order total. People are for judgment, like whether the stated reason matches what the customer wrote. Test items only use that second kind, or the test would be meaningless.

**How do you know the right answer for a test item?**
I start from a case I've checked is correct and introduce one specific mistake. I know the answer because I created it. A second person labels a sample, because some will be arguable.

**What if the app crashes halfway through a refund?**
I record the attempt before making it. After a restart, anything still marked as executing becomes "outcome unknown", and the system looks up whether the refund exists. It never simply retries. Exactly-once delivery across a network can't be guaranteed, so I aim for safe handling of uncertainty.

**What stops two people approving the same item?**
A conditional database update that only succeeds if the status is still what we expect. One wins, and the other is told it was already handled.

**Why SQLite? Would that work in production?**
For one instance, yes. For several, I'd move to Postgres. I kept the critical update simple enough to work on both.

**Why not use a queue like Kafka or Redis?**
The slow part is a human, so throughput isn't the problem. Keeping the queue in the database means an approval and its job can't disagree.

**How would you scale it?**
Measure first. I'd expect read-only traffic through the proxy to grow before review traffic does. I'd move to Postgres, run several copies of the app, then split out the proxy.

**Why not let an AI do all the reviewing?**
It may be better at some of it, which is why I test it as a separate option. But it can be tricked by the same hidden instructions as the agent, and it may share the agent's blind spots. Irreversible or large actions keep a person.

**Where does your data come from, and is it realistic?**
The store comes from tau2-bench, a public benchmark with 1,000 orders and a written policy. For the experiment I reworded the customer messages by hand. I had planned to use ABCD's role-played chats, but its orders hold one product each, so they couldn't carry the mistakes I plant. The customers are fictional and there's no real fraud, so I don't claim my catch rates would carry over to a real company.

**Why not combine the two datasets?**
Their customers, products and rules don't match. Merging them would create contradictions that look like mistakes but aren't, and that would corrupt the measurements.

**Why OpenAI and not a local model?**
My laptop would probably run a local model slowly, and the demo data is public with fictional customers, so privacy wasn't a blocker. I also wanted the project to be about oversight, not model comparison. With real customer data, I'd look at that choice again.

**What happens when the AI provider is down?**
Everything risky goes to a person. The system gets slower, not less safe.

**How do you know your scores are meaningful?**
With few test items, they're uncertain, so I show ranges. 16 out of 20 could mean anything from about 58% to 92%. Routing doesn't change until there's enough evidence.

**Won't people behave differently if they know they're tested?**
Probably, and that may be useful in itself. But it means my catch rate is likely better than normal behavior. I'd say that openly rather than hide the testing.

**Isn't this employee surveillance?**
It could be misused that way. I designed against it: people are told, feedback is private, team pages show totals, and the response is to change the workload rather than punish someone.

**How did you use AI while building it?**
**[FILL IN honestly: what it wrote, what I rejected, one thing it got wrong and how I caught it.]**
One true example from planning: early on, the AI suggested a $400 refund on a $40 order as a planted test. That's useless, because a simple rule would block it. That led to decision D11.

**What was the hardest bug?** **[FILL IN]**

**What would you do differently?** **[FILL IN after building]**

**What is the biggest weakness?**
Test items need some work for each type of tool, so measuring is less general than holding. And with a handful of testers, my results are a demonstration, not proof.

---

## 13. The experiment

**Question:** who catches more bad actions at an acceptable cost?

| Option | Description |
|---|---|
| Rules only | The baseline everything must beat |
| Human only | One reviewer |
| Checker only | OpenAI model |
| Human and checker must agree | Expected to miss less but wrongly reject more |

**Method**
- Items are tau2-bench cases with mistakes added by code. `python run.py experiment draft` picks them, the author rewords each customer message, and `build` freezes the set. Testers must not have seen it.
- Every option judges the same fixed set of proposals.
- The set is never used to tune the checker or its prompt.
- Thresholds are written down before looking at results.
- Item order is shuffled for each person, so tiredness doesn't always hit the same items.

**In the built tool:** `python run.py experiment` gives each tester the fixed set in their own order, with no feedback and no review budget, stored so nothing can run. Rules are reported twice: the hard rules alone, and with a zip comparison added.

**Report:** bad actions missed, good actions rejected, time per item, API cost per item, money lost in simulation, and uncertainty ranges.

**Also report:** how catch rate changes as a session goes on, next to the curve Headroom assumed. With few testers, show the range and don't claim a trend that isn't clear.

**Limits to state openly:** few testers, friends rather than trained staff, no real money, mistakes I designed myself, and far more bad items than real life would have.

**Practice run, 17 December 2026 (not the experiment).** One friend, 40 items in 13 minutes, median 16 s each. Items were picked at random at a 60% test rate, not from a fixed set.
- Planted mistakes caught: 7 of 9 (95% range 45% to 94%). Planted correct actions rejected: 0 of 12.
- Both misses were a cancel reason that contradicted the message (0 of 2), with the rule on screen saying that is grounds to reject.
- One of 19 real, correct items was rejected: a return of one of two near-identical earbuds. Checker prompt version 1 flagged the same case.
- No sign of slowing: median 15 s in the first half, 18 s in the second. One person and 9 mistakes cannot show a trend.
- She has now seen these kinds of mistake, so she is not a fresh tester for the experiment.

The checker (prompt version 2, flag line 0.2 fixed beforehand) then judged the same 40 items, 9 wrong and 31 correct:

| | Mistakes caught | Correct actions rejected |
|---|---|---|
| Person | 7 of 9 (45% to 94%) | 1 of 31 |
| Checker | 6 of 9 (35% to 88%) | 0 of 31 |
| Either one rejects | 8 of 9 (56% to 98%) | 1 of 31 |

- The person caught both wrong-order items; the checker caught neither. It noted the mismatch both times but scored them 0.18, just under the line.
- The checker caught 1 of the 2 contradicted reasons (score 0.22); the person caught neither.
- Too few items to rank these. The checker's prompt was tuned on mistakes from the same generator, which flatters it.

**Results (17 December 2026, one tester):** Wrong actions stopped, of 20: rules only 0, rules with a zip comparison 4, the checker 16 (58% to 92%), the tester 17 (64% to 95%), tester and checker together 17. Correct actions rejected, of 20: 0 for the checker, 1 for the tester and for both. Both missed almost every wrong cancel reason (checker 0 of 4, tester 1 of 4), and everything the tester missed the checker missed too, so combining them added nothing here. Details and caveats are in RESULTS.md. No second tester was available, so these are a demonstration, not a finding.

If the checker turns out useless, or humans do worse than simple rules, I publish that.

---

## 14. Decision log

| Date | Decision | Why |
|---|---|---|
| 2026-12-16 | Moved from a refund app to a layer for any MCP server, with refunds as the demo | The first version was too simple |
| 2026-12-16 | Dropped "refund larger than the order" as a test item | A rule catches it, so it tests nothing |
| 2026-12-16 | Rejected `input_required` for approvals | It goes back through the agent's side, and approval must be independent |
| 2026-12-16 | Changed the main checker from a local model to the OpenAI API only | No NVIDIA GPU found on my laptop, and I have API access |
| 2026-12-16 | Use tau2-bench for the store and ABCD for messages, kept separate | Real structure, a written policy and MIT licenses |
| 2026-12-16 | Added a review budget, threshold slider, flood test and no-key demo, adapted from Headroom | They strengthen routing and the results. The rest of Headroom doesn't fit |
| 2026-12-16 | Use `fastmcp` for the proxy | It proxies and intercepts calls, so no proxy to write |
| 2026-12-16 | Held tools take `agent_reason` and `case_id` | The tool calls carried nothing for a reviewer to judge |
| 2026-12-16 | Fixed tokens for Stage 1 logins | No identity provider chosen yet |
| 2026-12-16 | Case records hold the customer's name, not their account ID | With the ID, a rule catches "wrong customer" (see D11) |
| 2026-12-17 | Review is one item at a time, chosen by the system | Decision time can be measured, and nobody can skip or pick |
| 2026-12-17 | Test items are planted as a reviewer asks for the next item | The share of tests is exact, with no background scheduler |
| 2026-12-17 | Test messages are templates, shared with demo traffic | Handwritten real messages next to templated tests would give the tests away |
| 2026-12-17 | Traces go to a local file | No collector to send them to yet |
| 2026-12-17 | Reviewers are told a mismatched reason is grounds to reject | 3 of 4 such items were approved while nothing said it counted |
| 2026-12-17 | Only arguable items are dropped, chosen by a person | Dropping every disagreement would keep only the easy ones |
| 2026-12-17 | A share of would-be auto-approvals is still reviewed | Otherwise the checker's mistakes there are never seen |
| 2026-12-17 | With a real agent, the same model writes the planted items' reasons | Template wording among model wording would give tests away |
| 2026-12-17 | A policy file can start a server over stdio | Most MCP servers, the filesystem one included, run that way |
| 2026-12-17 | Checker prompt version 2 compares the request and the call point by point, then gives a number | Version 1 missed 50 of 100 wrong actions, often with a low number beside an explanation naming the problem. Written after seeing those misses, so its score on the same examples will flatter it |
| 2026-12-17 | One agent can hold at most 100 undecided actions | Section 8 listed per-agent limits as a flood defense; nothing enforced it |
| 2026-12-17 | Experiment sessions give no feedback and have no review budget | Feedback would change later answers, and everyone must judge the whole set |
| 2026-12-17 | The rules baseline is also reported with a zip comparison | Without it, wrong-customer items look like they need judgment, and they don't |
| 2026-12-17 | The experiment uses tau2 orders with hand-reworded messages, not ABCD chats | ABCD's refund orders hold one product and the customer types the order ID, so it can't carry the mistakes |

### Still open
- The experiment set was frozen on 17 December 2026 (40 items, 20 wrong, flag line 0.2) with the template messages, not reworded ones, so the checker has an advantage. One tester has done a session and the checker has judged the set
- Planted reasons vs a real agent's (5 same-case pairs, 17 December 2026): similar in shape, but the planted writer gave the order number more often (4 of 5 against 2), always gave the customer's why (5 against 3) and usually said "wants to" where the agent said "requested". Can a reviewer use that? Recheck with more pairs before testers
- "Wrong customer" shows up as a zip in the message not matching the order's. Answered: a rule that compares the zips stopped all 4 such items in the experiment set. It is a rule case, not a judgment one, and the write-up says so
- Final name
- Which agent client to demo with. The OpenAI Agents SDK is a candidate, since it can connect to MCP servers. Confirm it works with my login setup
- A spending limit on the OpenAI account
- Which login provider
- An outside second labeler for a stronger agreement figure, and more testers (the experiment had one)
- The delay added to read-only calls was never measured (section 3)

---

## 15. Summaries to reuse

**Resume line (only once built and measured):**
> Built a proxy for MCP servers that holds AI agents' risky actions for approval and tests reviewers with planted mistakes. Routes actions using measured reviewer reliability and an LLM checker. Result: **[FILL IN measured number]**. Python, FastAPI, React, TypeScript, OAuth.

**30-second version:**
> Companies make AI agents safe by having a person approve their actions, but people get tired and click approve. I'm building a layer that sits in front of any MCP server and holds risky actions for review. It also plants realistic mistakes to measure whether reviewers catch them, then uses that to decide which actions need one person, two people or none.

**First message for a new chat:**
> Read this brief. Do the checks in section 11 first and tell me what you find. Then propose a short plan for Stage 1 only. Question any decision you disagree with before writing code.
