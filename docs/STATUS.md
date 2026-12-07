# Status

The claims pilot from `docs/SPEC.md`, built to `docs/PLAN.md`, with the agent's harness from `docs/HARNESS.md`, built to `docs/PLAN_HARNESS.md`.

## What's built

- `backend/`: FastAPI on SQLite. `backend/seed.py` loads the records from `data/`, including the claims manual (never `data/evals/`, `data/security/` or `knowledge.json`). The API serves the claims queue, each claim in full, policies with their plan and add-ons, customers' claim history (no personal details), the numbered sections of the policy wording and the claims manual (`list_documents`, `list_sections`, `read_section`), the agent's two sets of instructions and the handlers. The backend seeds an empty database on startup.

  The backend owns the business rules.
  - **Runs.** `start_run` creates a run capped at a number of claims, after treating any claim left `in_progress` by an unfinished run as a failed attempt. A run holds the agent's to-do list (`update_todos`; states `todo`, `in_progress`, `done` and `left_for_handler`), lists `still_to_work` (retries it owes, and any waiting claim while it's under its cap), and `finish_run` refuses until that list is empty.
  - **Claims.** A claim moves from `waiting` to `in_progress` when a run starts it (`start_claim` takes the `run_id` and refuses past the cap), then to `decided`, or to `waiting_for_signoff` when the agent approves a payout over the $1,000 limit in `data/company.json`. `fail_claim` records a failed attempt as an `error` step and puts the claim back to `waiting`; the second failure refers it to a handler. Only a claim in progress can fail, so a decided claim is never put back.
  - **Payments.** `pay_claim` pays only an approved claim, only the approved amount, only once, and refuses a payout over the limit with a 403 until a handler signs off. Signing off pays the claim and marks it decided. The agent's steps are recorded against the claim.
- `agent/`: the UnderCover Agent, as two agents on LangChain's `create_agent` and OpenRouter.
  - **The queue agent** (`agent/queue.py`) follows `backend/instructions/queue.md`. Its tools are `list_waiting_claims`, `write_todos`, `work_claim` and `finish_run`. It plans the run as a to-do list, chooses the order, hands each claim to a claim agent, tries again any claim that comes back to the queue, and finishes with a summary for the handlers. If it stops before finishing, the harness resumes it with what's left, up to three times, then works the remaining claims itself and finishes the run with a summary that says so.
  - **The claim agent** (`agent/claim.py`) starts fresh for every claim and follows `backend/instructions/claim.md`. Its tools are `get_claim`, `get_policy`, `get_customer_history`, `list_sections`, `read_section`, `record_decision` and `pay_claim`; it has no sign-off tool. `work_claim` records each model message, tool call, tool result and section read on the claim, and reports back in one line. If the agent raises or ends without a decision, the attempt fails through `fail_claim`.
  - **The harness** (`agent/main.py`): a 120-second model timeout with the client's own retries, `ModelRetryMiddleware` (three retries with backoff), `ToolRetryMiddleware` (when the backend can't be reached) and `ModelCallLimitMiddleware` (30 model calls per claim, and four per claim plus ten for the queue agent).
- `dashboard/`: React in the UnderCover brand (Instrument Sans, Instrument Serif and JetBrains Mono, light and dark). Three screens with hash routes:
  - the queue (`#/`): a count for each status, the current run (its to-do list with each item's state, the claims started against the cap, and the summary once finished) and every claim with its status, decision and payout
  - a claim (`#/claims/CLM-1001`): the story, items, documents, policy, history, the agent's decision, the sections it read, failed attempts and every step, refreshing every second while the agent works, with a sign-off panel when the payout waits for a handler
  - the instructions (`#/instructions`): "Running the queue" and "Working a claim", read only

  `dashboard/src/api.ts` is the typed API client. The dashboard reads the backend address from `BACKEND_URL`, `http://127.0.0.1:8000` by default.
- `e2e/`: Playwright tests of the queue, a run's to-do list and the sections read, the sign-off of a payout over $1,000 and the instructions. They start their own backend on port 8001 with `e2e/e2e.db`, seeded fresh, and a dashboard on port 5174, so they never touch your own database. They run one at a time, since they share that backend.

## Commands

- `npm run dev`: the backend on port 8000 and the dashboard on port 5173
- `npm run seed`: reset the database from `data/`, which wipes every decision and run
- `uv run -m agent`: run the queue agent on every waiting claim (needs `npm run dev` running)
- `uv run -m agent --cap 5`: a run capped at five claims, with the rest left waiting
- `uv run -m agent CLM-1001`: work one claim, through a run capped at one
- `npm run check`: every check

The agents use `deepseek/deepseek-v4.1-flash` with low reasoning effort, or the model in `MODEL_NAME`, with `OPENROUTER_API_KEY` from `.env`. They reach the backend at `BACKEND_URL`, `http://127.0.0.1:8000` by default.

The database is `undercover.db` at the root of the repo, or the file in `UNDERCOVER_DB`.

## Real runs

On December 3, 2026, the pilot's `uv run -m agent` on `openai/gpt-6-luna` worked all 25 claims: 14 approved, 5 declined and 6 referred. Four approvals over $1,000 waited for sign-off with no payment recorded.

On December 7, 2026, after `npm run seed`, `uv run -m agent --cap 5` on the default DeepSeek V4.1 Flash worked five claims on its own in about a minute. The queue agent planned the five smallest routine claims first (CLM-1023, CLM-1025, CLM-1013, CLM-1004, CLM-1019), and the queue page showed the to-do list written and then ticked off. It approved three ($61.00, $71.00 and $186.00, each paid once), declined CLM-1013 (a 7-hour delay, short of the Economy plan's 12-hour waiting period), and referred CLM-1019 as the customer's third claim in 12 months, citing "Claims manual section 9, Repeat claims" and noting it appeared payable at $210. Each claim agent read 7 to 10 sections, recorded on the claim page. No attempt failed, the other 20 claims stayed waiting and none was left in progress. Then `uv run -m agent CLM-1001` worked that claim alone: approve, $420.00. The agent hasn't been scored against `data/evals/` yet.

## Not built yet

Sign-in, real payments, messages to customers and scoring the agent against `data/evals/`, as `docs/SPEC.md`, `docs/PLAN.md` and `docs/PLAN_HARNESS.md` say.
