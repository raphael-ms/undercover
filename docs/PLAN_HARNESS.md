# Plan: the agent's harness

This plan builds `docs/HARNESS.md` on the pilot in `docs/STATUS.md`. Today our code organizes the work: the CLI loops over the queue, hands the agent one claim at a time with the whole policy wording in its prompt, and refers any claim it fails on. After this build the agent organizes its own work. A queue agent plans the run as a to-do list, hands each claim to a fresh claim agent, looks up the sections of the wording and the claims manual it needs, and the harness around it puts problems right. It follows `docs/TECH_STACK.md`, `docs/CODE_STANDARDS.md`, `docs/PROCESS.md` and `docs/BRAND.md`, and it is ticked off here, not in `docs/PLAN.md`.

## The shape of it

```
uv run -m agent [--cap 5 | CLM-1001]
        │
        ▼
  Queue agent  (one per run, create_agent)
   tools: list_waiting_claims · write_todos · work_claim · finish_run
   middleware: model retry, model call limit
        │  work_claim("CLM-1004")  ──►  one line back:
        │                               "CLM-1004: approve, $420.00, decided"
        ▼                               "CLM-1007: failed (timeout), back in the queue"
  Claim agent  (fresh for every attempt, create_agent)
   tools: get_claim · get_policy · get_customer_history
          list_sections · read_section · record_decision · pay_claim
   middleware: model retry, tool retry, model call limit
        │
        ▼
  FastAPI backend: runs, to-do list, cap, attempts, sections, decisions, payments
        │
        ▼
  Dashboard: queue page shows the run's to-do list and summary;
             claim page shows the steps and the sections read
```

- **The model decides, the backend enforces.** As in the pilot, every rule that must hold is in the backend, not in a prompt: the cap on a run, the two attempts per claim, deciding and paying only once, sign-off over $1,000, and refusing to finish a run that missed a claim. The harness turns each refusal into text the model can act on.
- **The queue agent's context stays small.** It sees a list of waiting claims and one line per claim worked. Everything about a claim stays in the claim agent, which starts empty every time, so the 25th claim costs the same as the first.
- **Steps are still records.** The claim agent's steps go on the claim, as in the pilot, plus a step for each section it reads and one for each failure.

### Claim status and attempts

The four statuses stay as they are. Each claim gains `attempts` (failed attempts so far) and `run_id` (the run that last started it).

| From | Event | To |
|---|---|---|
| `waiting` | the run starts it (within the cap) | `in_progress` |
| `in_progress` | the claim agent records a decision | `decided` or `waiting_for_signoff`, as today |
| `in_progress` | the attempt fails, first time | `waiting`, `attempts` 1 |
| `in_progress` | the attempt fails, second time | `decided`, referred to a handler, `attempts` 2 |
| `in_progress` | a new run starts and finds it left over from a killed run | handled as a failed attempt |

An attempt "fails" when the claim agent raises (timeout, provider error after retries, the call limit, a backend error) or when it ends without recording a decision. A failure is only recorded on a claim still `in_progress`, so a claim that was decided before something went wrong is never put back, decided again or paid again.

## Decisions for you to review

1. **Our own harness on `create_agent` and its middleware, no Deep Agents.** The brief says to build the pieces into our agent rather than add another framework. LangChain 1.4's `create_agent` already has the middleware we need (`ModelRetryMiddleware`, `ToolRetryMiddleware`, `ModelCallLimitMiddleware`), and the to-do list and the subagent are each one tool of ours. That's the same harness the Day 5 lab builds by hand, sized to our two agents.
2. **Our own `write_todos` tool, not `TodoListMiddleware`.** The middleware keeps the list in the agent's memory with three states. We need the list in the backend so the dashboard can show it, and four states: `todo`, `in_progress`, `done` and `left_for_handler`. The tool sends the whole list each time (as the middleware's does) to `PUT /api/runs/{run_id}/todos`, and the backend checks the states.
3. **The subagent is a tool.** `work_claim(claim_id)` builds a fresh claim agent with a new thread, runs it to the end, and returns one line. It catches every failure itself, records it on the claim and says so in its line, so a bad claim never stops the run. The queue agent never sees a claim's documents.
4. **The cap is enforced by the backend.** A run is created with a cap. `start_claim` now takes the `run_id` and refuses with 409 once the run has started that many different claims. A retry of a claim the run already started doesn't count again. `uv run -m agent` with no cap creates a run capped at the number of waiting claims, so every operation keeps no optional inputs.
5. **Two attempts, counted by the backend.** A new `fail_claim` operation takes the error, records it as an `error` step, and sends the claim back to `waiting` or, on the second failure, refers it with a reason that says it failed twice and a handler needs to decide it. The queue agent's line tells it the claim is back, and its instructions say to try it again later in the run.
6. **The missed-claims check is a backend rule.** `GET /api/runs/{run_id}` lists `still_to_work`: waiting claims this run should still work (a retry it owes, or any waiting claim while it is under its cap). `finish_run` refuses with 409 while that list isn't empty and names the claims, so the queue agent goes back to them. If the queue agent stops without finishing (its model failed, or it just stopped), the harness resumes it on the same thread with a message naming what's left, up to three times. After that the harness works the claims left itself, one at a time through `work_claim`, and finishes the run with a summary that says so, since the backend won't let a run finish with claims owed.
7. **A new run tidies up after a killed one.** Starting a run treats any claim still `in_progress` as a failed attempt (back to `waiting`, or to a handler the second time). Nothing is left stuck even if someone presses Ctrl-C mid-claim.
8. **Retries in layers.** The model client keeps OpenRouter's own retries for rate limits and gets a 120-second timeout. `ModelRetryMiddleware` retries a failed model call three times with backoff. On the claim agent it then raises, which fails the attempt; on the queue agent it returns the error as a message, and decision 6 resumes it. `ToolRetryMiddleware` retries a tool when the backend can't be reached. `ModelCallLimitMiddleware` stops a claim agent after 30 model calls, so a looping model fails the attempt instead of spending money.
9. **Sections, not documents.** The seed now loads `claims_manual.md`. Two operations split a document on its `## N.` headings: `list_sections` gives the numbered titles, `read_section` gives one section's text. The claim agent's prompt holds only its instructions; it reads the contents of both documents and then the sections it needs. Section numbers are the ones the documents already use ("Section 3, Trip Delay", "Manual section 9, Repeat claims"), so a decision's `policy_section` reads the same as before.
10. **"What it read" is a step.** When `read_section` returns, the harness also records a `reading` step, such as "Claims manual, 9. Repeat claims". The claim page lists these in a "Sections read" panel above the full steps.
11. **Two sets of instructions.** `backend/instructions.md` becomes `backend/instructions/queue.md` and `backend/instructions/claim.md`. `get_instructions` returns both, and the instructions page shows them under "Running the queue" and "Working a claim". Both are written from the policy wording and the manual, never from `data/evals/`.
12. **One named claim works through a run of one.** `uv run -m agent CLM-1001` creates a run capped at 1 and calls `work_claim` directly, without a queue agent, so a single claim gets the same attempts, failure handling and steps as in a full run.
13. **One run at a time, claims one after another.** The brief doesn't ask for parallel claims, and working them in turn keeps OpenRouter's rate limit and the dashboard simple.

## The API

New and changed operations. All keep an `operation_id`, a one-line docstring and no optional inputs.

| Method and path | `operation_id` | Used by | What it does |
|---|---|---|---|
| `POST /api/runs` | `start_run` | agent runner | Takes `cap`. Tidies up claims left `in_progress` (decision 7), creates the run and returns it |
| `GET /api/runs/latest` | `get_latest_run` | dashboard | The latest run, or 404 if there's none |
| `GET /api/runs/{run_id}` | `get_run` | both | Cap, started and finished times, claims started, to-do list, `still_to_work` and summary |
| `PUT /api/runs/{run_id}/todos` | `update_todos` | agent | Replaces the to-do list: items of `content` and `status` (`todo`, `in_progress`, `done`, `left_for_handler`) |
| `POST /api/runs/{run_id}/finish` | `finish_run` | agent | Takes `summary`. 409 naming the claims while `still_to_work` isn't empty, and 409 if already finished |
| `POST /api/claims/{claim_id}/start` | `start_claim` | agent runner | **Changed:** takes `run_id`; 409 when not waiting or past the run's cap |
| `POST /api/claims/{claim_id}/fail` | `fail_claim` | agent runner | Takes `error`. Only from `in_progress`. Records an `error` step, then back to `waiting` or, on the second failure, referred |
| `GET /api/documents` | `list_documents` | agent | The two documents: `policy-wording` and `claims-manual` |
| `GET /api/documents/{document}/sections` | `list_sections` | agent | The numbered section titles |
| `GET /api/documents/{document}/sections/{number}` | `read_section` | agent | One section's text, or 404 |
| `GET /api/instructions` | `get_instructions` | both | **Changed:** `queue` and `claim`, both Markdown |
| `GET /api/claims` | `list_claims` | both | **Changed:** each claim also has `attempts` |

`add_step` gains the step kinds `reading` and `error`. `get_policy_wording` goes, since `read_section` replaces it.

## Phase 1: Runs, the cap and failed attempts in the backend

**Builds:** a `runs` table (`run_id`, `cap`, `started_at`, `finished_at`, `todos` as JSON, `summary`) and the `attempts` and `run_id` columns on claims. The operations `start_run`, `get_run`, `get_latest_run`, `update_todos`, `finish_run` and `fail_claim`, and `start_claim` with a `run_id` and the cap. The e2e test that drives CLM-1002 through the API starts a run first.

**Why first:** these are the rules that make a long run safe, and like the sign-off rule in the pilot, they should be proven without a model before any agent relies on them.

**Success criteria**

- [x] pytest: `start_run` with a cap of 2 returns a run with an empty to-do list and `still_to_work` of all 25 waiting claims in queue order
- [x] pytest: in that run, `start_claim` on two claims succeeds and a third returns 409 naming the cap; `still_to_work` is then empty while 23 claims stay waiting
- [x] pytest: `start_claim` without a run, or with an unknown run, is refused
- [x] pytest: `update_todos` stores the list and `get_run` and `get_latest_run` return it in order; an unknown status returns 422
- [x] pytest: `fail_claim` on an in-progress claim records an `error` step and puts it back to `waiting` with `attempts` 1; the same run can start it again without counting it twice against the cap
- [x] pytest: a second `fail_claim` on that claim leaves it `decided` and referred, with a reason saying it failed twice, a payout of 0 and `attempts` 2
- [x] pytest: `fail_claim` on a decided claim, or on one waiting for sign-off, returns 409 and changes nothing, so a decided claim is never put back
- [x] pytest: `finish_run` while a retry is owed, or while waiting claims remain under the cap, returns 409 naming them; after they are decided it stores the summary and the finish time; a second `finish_run` returns 409
- [x] pytest: `start_run` puts a claim left `in_progress` back to `waiting` with `attempts` 1, and refers one that was already on its second attempt
- [x] `npm run check:python` passes with coverage at 80% or more

## Phase 2: The claims manual, looked up by section

**Builds:** the seed loads `data/claims_manual.md` (still never `data/evals/`, `data/security/` or `knowledge.json`). `list_documents`, `list_sections` and `read_section` split a document on its `## N.` headings; `get_policy_wording` goes. The instructions move to `backend/instructions/queue.md` and `backend/instructions/claim.md`, written in full in Phases 3 and 4, and `get_instructions` returns both. `docs/SPEC.md` takes the manual out of "Not for now" and says decisions follow the policy wording and then the claims manual, as the manual's own section 1 puts it.

**Why now:** the claim agent in Phase 3 needs something to look up.

**Success criteria**

- [x] pytest: `list_sections` on `claims-manual` returns 14 sections, from "1. Purpose and scope" to "14. Records"; on `policy-wording` it returns 12, from "1. Your plan" to "12. Definitions"
- [x] pytest: `read_section("claims-manual", 9)` starts with "## 9. Repeat claims" and holds the third-claim rule, and nothing from section 10
- [x] pytest: an unknown document or section number returns 404
- [x] pytest: `get_instructions` returns `queue` and `claim`, neither empty
- [x] pytest: the seed's source files include `claims_manual.md` and still nothing under `data/evals/` or `data/security/`
- [x] `rtk grep -rn "evals" agent backend` finds nothing outside the tests that check for it
- [x] `docs/SPEC.md` no longer lists the claims manual under "Not for now"
- [x] `npm run check:python` passes with coverage at 80% or more

## Phase 3: The claim agent

**Builds:** in `agent/claim.py`, the claim agent and `work_claim(claim_id, run_id)`. The tools are the pilot's five plus `list_sections` and `read_section`. Its system prompt is `claim.md` alone. `work_claim` starts the claim in the run, builds a fresh agent with a new thread, streams it and records each step on the claim (with a `reading` step after each `read_section`), and returns one line. If the agent raises, or ends without a decision, it calls `fail_claim` and its line says what went wrong and whether the claim is back in the queue or left for a handler. The middleware from decision 8. The default model becomes `deepseek/deepseek-v4.1-flash` with low reasoning effort; `MODEL_NAME` still overrides it. `refer_if_undecided` goes, since `fail_claim` replaces it.

`claim.md` tells the agent to: read the claim, the policy and the customer's history; read the contents of the wording and the manual; read the sections for the benefit, its exclusions, the general exclusions, the documents it needs (manual 5), the payout (wording 10 and manual 6) and any rule the claim touches, such as repeat claims (manual 9), meals without receipts (manual 10) or a story that disagrees with its documents (manual 8); then decide, record and pay as in the pilot, citing the section relied on.

**Why this way:** the claim agent is the pilot's agent with a smaller prompt and lookup tools, so the step recording and payment rules we already trust carry over. Wrapping it in `work_claim` puts all the failure handling in one place that the queue agent and the named-claim path share.

**Success criteria**

- [x] pytest, with a stub model that lists and reads manual section 9, then approves $420.00 and pays: CLM-1001 ends `decided` and paid, a `reading` step says "Claims manual, 9. Repeat claims", and the line reads "CLM-1001: approve, $420.00, decided"
- [x] pytest: the system prompt is `claim.md` and holds neither the wording nor the manual in full
- [x] pytest, with a stub model that raises: the claim goes back to `waiting` with an `error` step, and the line says it's back in the queue
- [x] pytest, with a stub model that stops without deciding: the same, and a second failure leaves it referred to a handler, with a line that says so
- [x] pytest, with a stub model that approves $1,150.00 and tries to pay: the claim waits for sign-off with no payment, as in the pilot
- [x] pytest, with a stub model that decides and then raises: the claim stays decided and is not put back
- [x] pytest: a stub model that never stops calling tools is stopped by the call limit, and the attempt fails
- [x] pytest: the default model is `deepseek/deepseek-v4.1-flash` with low reasoning effort, and `MODEL_NAME` overrides it
- [x] `npm run check:python` passes with coverage at 80% or more

## Phase 4: The queue agent and the command line

**Builds:** in `agent/queue.py`, the queue agent: `create_agent` with `queue.md` as its prompt, the middleware from decision 8, and four tools bound to the run: `list_waiting_claims` (id, type, summary, amount and attempts), `write_todos`, `work_claim` (Phase 3's, returning its line) and `finish_run`. `run_queue(cap)` starts the run, streams the queue agent, resumes it if it stops before finishing (decision 6) and returns the summary. `agent/__main__.py` takes `uv run -m agent`, `uv run -m agent --cap 5` and `uv run -m agent CLM-1001`, prints each claim's line as it's worked, then the summary.

`queue.md` tells the agent to: list the waiting claims; plan the run as a to-do list, one item per claim up to the cap, in the order it chooses (quick, routine claims first, so a cap of five gets the most done); mark each item in progress before working it, and done or left for a handler after; try again any claim that comes back to the queue; and finish with a summary of a few sentences for the handlers: how many were approved, declined and referred, what waits for sign-off and what needs a handler.

**Why this way:** the queue agent chooses the order and keeps the list, as the brief asks, but every guarantee (the cap, the retries, nothing missed) holds in the backend whatever it does.

**Success criteria**

- [x] pytest, with stub models for both agents and a cap of 3: the run writes a to-do list of three claims, works them, updates the list to done and finishes with the summary; three claims are decided and 22 stay waiting
- [x] pytest: when the queue agent tries a fourth claim past the cap, `work_claim` returns the backend's refusal and nothing changes
- [x] pytest: a claim agent that fails on one claim doesn't stop the run: the next claim is worked, the failed claim is tried again and decided on its second attempt
- [x] pytest: a claim that fails twice is left for a handler, and its to-do item can be marked `left_for_handler`
- [x] pytest: a queue agent that calls `finish_run` with a claim still owed gets the refusal naming it, works it and then finishes
- [x] pytest: a queue agent that stops without finishing is resumed with what's left, and after three tries the harness works the claims left and finishes the run with a summary that names them
- [x] pytest: the CLI with `--cap 5` starts a run capped at 5, with no arguments one capped at the number of waiting claims, and with `CLM-1001` works only that claim (with the agents stubbed)
- [x] `npm run check:python` passes with coverage at 80% or more

## Phase 5: The dashboard

**Builds:** in `dashboard/src/api.ts`, types for runs, to-do items, attempts and the new step kinds. On the queue page, a "Current run" panel above the table: the cap, how many claims it has started, its to-do list with a badge for each state (To do in Marigold, In progress in Cerulean, Done in Sea Green, Left for a handler in Coral, as `BRAND.md` orders them), and the summary once it finishes. It refreshes with the queue every 3 seconds, and says "No runs yet" before the first. On the claim page, a "Sections read" panel listing the `reading` steps, `error` steps shown as failed attempts in Raspberry, and the attempts count. The instructions page shows "Running the queue" and "Working a claim".

**Why now:** the backend and agents are done, so the screens build against the real API, and the e2e tests can drive a run through it without a model.

**Success criteria**

- [x] vitest: the run panel shows the to-do items in order with the right labels, the count of claims started against the cap, and the summary when there is one
- [x] vitest: the queue page shows "No runs yet" when `get_latest_run` returns 404
- [x] vitest: the claim page lists the sections read, and shows a failed attempt with its error
- [x] vitest: the instructions page shows both sets of instructions with no edit controls
- [x] e2e: after the test drives a run through the API (start a run capped at 2, write a to-do list, start CLM-1001, read a section, record a decision, fail CLM-1002 once), the queue page shows the to-do list and its states, and CLM-1001's page lists the section it read
- [x] e2e: the sign-off test and the instructions test pass with their new setup
- [x] Playwright MCP: the run panel and the claim page's new panels follow the brand in light and dark mode, with no panel borders
- [x] `npm run check` passes in full

## Phase 6: A real run and the hand-over

**Builds:** no new features. It reseeds and runs the agent on the default model with a cap of five, fixes anything the run shows up, and updates `docs/TECH_STACK.md` (the default model, the two agents, the middleware and the new entry points) and `docs/STATUS.md` (what's built, every command, and the run).

**Why:** the stubs prove the harness; only a real model shows whether the queue agent plans sensibly, the claim agent finds the right sections, and the list fills in on the dashboard.

**Success criteria**

- [x] `npm run seed`, then `uv run -m agent --cap 5` with `npm run dev` running, works five claims on its own and prints a line for each and a summary
- [x] Playwright MCP: during that run, the queue page shows the to-do list being written and then ticked off, and afterwards the summary
- [x] Playwright MCP: each of the five claims' pages shows its steps and the sections it read, and at least one cites a manual section where the manual applies
- [x] After the run, the other 20 claims are `waiting`, none is `in_progress`, and no claim was paid twice
- [x] `uv run -m agent CLM-1001` works that claim alone (run after the capped run, without reseeding, so the run's results stayed; CLM-1001 was still waiting)
- [x] `docs/SPEC.md`, `docs/TECH_STACK.md` and `docs/STATUS.md` describe the product as it now is, with every command
- [x] `npm run check` passes, and the results are reported

## Not in this plan

Parallel claim agents, summarizing a long conversation (the subagents make it unnecessary), sign-in, real payments, messages to customers, scoring against `data/evals/`, and anything from the later briefs, such as durable state in Supabase, LangGraph graphs or evaluations.
