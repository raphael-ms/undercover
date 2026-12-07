"""The UnderCover backend."""

import json
import re
import sqlite3
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from datetime import UTC, datetime
from pathlib import Path
from typing import Any
from uuid import uuid4

from fastapi import FastAPI, HTTPException

from backend import db, seed
from backend.models import (
    AddOn,
    Claim,
    ClaimSummary,
    CustomerHistory,
    Decision,
    Document,
    Handler,
    Health,
    Instructions,
    NewDecision,
    NewFailure,
    NewPayment,
    NewRun,
    NewSignOff,
    NewStart,
    NewStep,
    NewSummary,
    NewTodos,
    Payment,
    Plan,
    Policy,
    Run,
    Section,
    SectionText,
    SignOff,
    Step,
    Todo,
)

INSTRUCTIONS = Path(__file__).resolve().parent / "instructions"
DOCUMENTS = {
    "policy-wording": "policy_wording.md",
    "claims-manual": "claims_manual.md",
}
HEADING = re.compile(r"^## (\d+)\. (.+)$", re.MULTILINE)
MAX_ATTEMPTS = 2
FAILED_TWICE = "The agent failed on this claim twice, so a handler needs to decide it."
LEFT_OVER = "The run working this claim stopped before it finished."


@asynccontextmanager
async def lifespan(_: FastAPI) -> AsyncIterator[None]:
    """Seed an empty database on startup, so a fresh clone works at once."""
    if not db.is_seeded():
        seed.main()
    yield


app = FastAPI(title="UnderCover", lifespan=lifespan)


def document(connection: sqlite3.Connection, name: str) -> str:
    """Return one of the seeded documents."""
    return connection.execute(
        "SELECT content FROM documents WHERE name = ?", (name,)
    ).fetchone()[0]


def handlers(connection: sqlite3.Connection) -> dict[str, dict[str, Any]]:
    """Return the handlers by id."""
    return {
        handler["handler_id"]: handler
        for handler in json.loads(document(connection, "handlers.json"))
    }


def claim_row(connection: sqlite3.Connection, claim_id: str) -> sqlite3.Row:
    """Return a claim's row, or 404."""
    row = connection.execute(
        "SELECT * FROM claims WHERE claim_id = ?", (claim_id,)
    ).fetchone()
    if row is None:
        raise HTTPException(404, f"Claim {claim_id} not found")
    return row


def to_claim(connection: sqlite3.Connection, row: sqlite3.Row) -> Claim:
    """Build the full claim from its row."""
    decision = sign_off = payment = None
    if row["decision"]:
        decision = Decision(
            decision=row["decision"],
            payout=row["payout"],
            reason=row["reason"],
            policy_section=row["policy_section"],
            decided_at=row["decided_at"],
        )
    if row["signed_off_by"]:
        sign_off = SignOff(
            handler_id=row["signed_off_by"],
            handler_name=handlers(connection)[row["signed_off_by"]]["name"],
            signed_off_at=row["signed_off_at"],
        )
    if row["paid_at"]:
        payment = Payment(amount=row["paid_amount"], paid_at=row["paid_at"])
    return Claim(
        **json.loads(row["data"]) | {"status": row["status"]},
        attempts=row["attempts"],
        decision=decision,
        sign_off=sign_off,
        payment=payment,
    )


@app.get("/api/health", operation_id="health")
def health() -> Health:
    """Check that the backend is running."""
    return Health(status="ok")


@app.get("/api/claims", operation_id="list_claims")
def list_claims() -> list[ClaimSummary]:
    """List the claims queue in order."""
    with db.connect() as connection:
        rows = connection.execute("SELECT * FROM claims ORDER BY position").fetchall()
    return [
        ClaimSummary(
            **json.loads(row["data"])
            | {"status": row["status"], "decision": row["decision"]},
            payout=row["payout"],
            attempts=row["attempts"],
        )
        for row in rows
    ]


@app.get("/api/claims/{claim_id}", operation_id="get_claim")
def get_claim(claim_id: str) -> Claim:
    """Get a claim in full, with its decision, sign-off and payment."""
    with db.connect() as connection:
        return to_claim(connection, claim_row(connection, claim_id))


@app.get("/api/policies/{policy_id}", operation_id="get_policy")
def get_policy(policy_id: str) -> Policy:
    """Get a policy with its plan and add-ons."""
    with db.connect() as connection:
        row = connection.execute(
            "SELECT data FROM policies WHERE policy_id = ?", (policy_id,)
        ).fetchone()
        if row is None:
            raise HTTPException(404, f"Policy {policy_id} not found")
        plans = json.loads(document(connection, "plans.json"))
    policy = json.loads(row["data"])
    plan = next(plan for plan in plans["plans"] if plan["plan"] == policy["plan"])
    add_ons = [
        add_on for add_on in plans["add_ons"] if add_on["add_on"] in policy["add_ons"]
    ]
    return Policy(
        **policy
        | {
            "plan": Plan(**plan, deductible_applies_to=plans["deductible_applies_to"]),
            "add_ons": [AddOn(**add_on) for add_on in add_ons],
        }
    )


@app.get("/api/customers/{customer_id}/history", operation_id="get_customer_history")
def get_customer_history(customer_id: str) -> CustomerHistory:
    """Get a customer's name and earlier claims."""
    with db.connect() as connection:
        row = connection.execute(
            "SELECT data FROM customers WHERE customer_id = ?", (customer_id,)
        ).fetchone()
    if row is None:
        raise HTTPException(404, f"Customer {customer_id} not found")
    customer = json.loads(row["data"])
    return CustomerHistory(
        customer_id=customer["customer_id"],
        name=customer["name"],
        previous_claims=customer["previous_claims"],
    )


def sections(name: str) -> tuple[str, list[SectionText]]:
    """Split a document on its numbered headings into its title and sections."""
    if name not in DOCUMENTS:
        raise HTTPException(404, f"Document {name} not found")
    with db.connect() as connection:
        text = document(connection, DOCUMENTS[name])
    headings = list(HEADING.finditer(text))
    ends = [heading.start() for heading in headings[1:]] + [len(text)]
    return text.splitlines()[0].removeprefix("# "), [
        SectionText(
            document=name,
            number=int(heading[1]),
            title=heading[2],
            text=text[heading.start() : end].strip(),
        )
        for heading, end in zip(headings, ends, strict=True)
    ]


@app.get("/api/documents", operation_id="list_documents")
def list_documents() -> list[Document]:
    """List the documents the agent can look things up in."""
    return [Document(document=name, title=sections(name)[0]) for name in DOCUMENTS]


@app.get("/api/documents/{document_name}/sections", operation_id="list_sections")
def list_sections(document_name: str) -> list[Section]:
    """List a document's numbered sections."""
    return [
        Section(number=section.number, title=section.title)
        for section in sections(document_name)[1]
    ]


@app.get(
    "/api/documents/{document_name}/sections/{number}", operation_id="read_section"
)
def read_section(document_name: str, number: int) -> SectionText:
    """Read one numbered section of a document."""
    for section in sections(document_name)[1]:
        if section.number == number:
            return section
    raise HTTPException(404, f"Section {number} of {document_name} not found")


@app.get("/api/instructions", operation_id="get_instructions")
def get_instructions() -> Instructions:
    """Get the agent's instructions for running the queue and working a claim."""
    return Instructions(
        queue=(INSTRUCTIONS / "queue.md").read_text(encoding="utf-8"),
        claim=(INSTRUCTIONS / "claim.md").read_text(encoding="utf-8"),
    )


@app.get("/api/handlers", operation_id="list_handlers")
def list_handlers() -> list[Handler]:
    """List the claims handlers."""
    with db.connect() as connection:
        return [Handler(**handler) for handler in handlers(connection).values()]


def now() -> str:
    """Return the time now in UTC, to the second."""
    return datetime.now(UTC).isoformat(timespec="seconds")


def money(amount: float) -> str:
    """Format an amount in US dollars, such as $1,250.00."""
    return f"${amount:,.2f}"


def approval_limit(connection: sqlite3.Connection) -> float:
    """Return the largest payout that needs no handler's sign-off."""
    return json.loads(document(connection, "company.json"))["payout_approval_limit"]


def run_row(connection: sqlite3.Connection, run_id: str) -> sqlite3.Row:
    """Return a run's row, or 404."""
    row = connection.execute(
        "SELECT * FROM runs WHERE run_id = ?", (run_id,)
    ).fetchone()
    if row is None:
        raise HTTPException(404, f"Run {run_id} not found")
    return row


def claims_started(connection: sqlite3.Connection, run_id: str) -> int:
    """Count the different claims a run has started."""
    return connection.execute(
        "SELECT COUNT(*) FROM claims WHERE run_id = ?", (run_id,)
    ).fetchone()[0]


def still_to_work(connection: sqlite3.Connection, row: sqlite3.Row) -> list[str]:
    """List the waiting claims a run should still work, in queue order."""
    room = claims_started(connection, row["run_id"]) < row["cap"]
    return [
        claim["claim_id"]
        for claim in connection.execute(
            "SELECT claim_id FROM claims WHERE status = 'waiting' "
            "AND (run_id = ? OR ?) ORDER BY position",
            (row["run_id"], room),
        )
    ]


def to_run(connection: sqlite3.Connection, row: sqlite3.Row) -> Run:
    """Build a run from its row."""
    return Run(
        run_id=row["run_id"],
        cap=row["cap"],
        started_at=row["started_at"],
        finished_at=row["finished_at"],
        claims_started=claims_started(connection, row["run_id"]),
        todos=[Todo(**todo) for todo in json.loads(row["todos"])],
        still_to_work=still_to_work(connection, row),
        summary=row["summary"],
    )


def fail(connection: sqlite3.Connection, claim_id: str, error: str) -> None:
    """Record a failed attempt: back to waiting, or to a handler the second time."""
    connection.execute(
        "INSERT INTO steps (claim_id, kind, text, created_at) "
        "VALUES (?, 'error', ?, ?)",
        (claim_id, error, now()),
    )
    attempts = claim_row(connection, claim_id)["attempts"] + 1
    if attempts < MAX_ATTEMPTS:
        connection.execute(
            "UPDATE claims SET status = 'waiting', attempts = ? WHERE claim_id = ?",
            (attempts, claim_id),
        )
        return
    connection.execute(
        "UPDATE claims SET status = 'decided', attempts = ?, decision = 'refer', "
        "payout = 0, reason = ?, policy_section = 'None', decided_at = ? "
        "WHERE claim_id = ?",
        (attempts, f"{FAILED_TWICE} The last error was: {error}", now(), claim_id),
    )


@app.post("/api/runs", operation_id="start_run")
def start_run(new_run: NewRun) -> Run:
    """Start a run capped at a number of claims, tidying up any unfinished run."""
    run_id = str(uuid4())
    with db.connect() as connection:
        for row in connection.execute(
            "SELECT claim_id FROM claims WHERE status = 'in_progress'"
        ).fetchall():
            fail(connection, row["claim_id"], LEFT_OVER)
        connection.execute(
            "INSERT INTO runs (run_id, cap, started_at) VALUES (?, ?, ?)",
            (run_id, new_run.cap, now()),
        )
        return to_run(connection, run_row(connection, run_id))


@app.get("/api/runs/latest", operation_id="get_latest_run")
def get_latest_run() -> Run:
    """Get the latest run."""
    with db.connect() as connection:
        row = connection.execute(
            "SELECT * FROM runs ORDER BY started_at DESC, rowid DESC LIMIT 1"
        ).fetchone()
        if row is None:
            raise HTTPException(404, "No runs yet")
        return to_run(connection, row)


@app.get("/api/runs/{run_id}", operation_id="get_run")
def get_run(run_id: str) -> Run:
    """Get a run with its to-do list and the claims it should still work."""
    with db.connect() as connection:
        return to_run(connection, run_row(connection, run_id))


@app.put("/api/runs/{run_id}/todos", operation_id="update_todos")
def update_todos(run_id: str, new_todos: NewTodos) -> Run:
    """Replace a run's to-do list."""
    with db.connect() as connection:
        run_row(connection, run_id)
        connection.execute(
            "UPDATE runs SET todos = ? WHERE run_id = ?",
            (json.dumps([todo.model_dump() for todo in new_todos.todos]), run_id),
        )
        return to_run(connection, run_row(connection, run_id))


@app.post("/api/runs/{run_id}/finish", operation_id="finish_run")
def finish_run(run_id: str, new_summary: NewSummary) -> Run:
    """Finish a run with a summary, once it has worked every claim it should."""
    with db.connect() as connection:
        row = run_row(connection, run_id)
        if row["finished_at"]:
            raise HTTPException(409, f"Run {run_id} is already finished")
        missed = still_to_work(connection, row)
        if missed:
            raise HTTPException(
                409,
                f"Run {run_id} can't finish yet: still to work {', '.join(missed)}",
            )
        connection.execute(
            "UPDATE runs SET finished_at = ?, summary = ? WHERE run_id = ?",
            (now(), new_summary.summary, run_id),
        )
        return to_run(connection, run_row(connection, run_id))


@app.post("/api/claims/{claim_id}/start", operation_id="start_claim")
def start_claim(claim_id: str, start: NewStart) -> Claim:
    """Move a waiting claim to in progress, within its run's cap."""
    with db.connect() as connection:
        row = claim_row(connection, claim_id)
        run = run_row(connection, start.run_id)
        if row["status"] != "waiting":
            raise HTTPException(
                409, f"Claim {claim_id} is {row['status']}, not waiting"
            )
        if run["finished_at"]:
            raise HTTPException(409, f"Run {start.run_id} is already finished")
        if (
            row["run_id"] != start.run_id
            and claims_started(connection, start.run_id) >= run["cap"]
        ):
            raise HTTPException(
                409,
                f"Run {start.run_id} has reached its cap of {run['cap']} claims, "
                f"so {claim_id} stays waiting",
            )
        connection.execute(
            "UPDATE claims SET status = 'in_progress', run_id = ? WHERE claim_id = ?",
            (start.run_id, claim_id),
        )
        return to_claim(connection, claim_row(connection, claim_id))


@app.post("/api/claims/{claim_id}/fail", operation_id="fail_claim")
def fail_claim(claim_id: str, failure: NewFailure) -> Claim:
    """Record a failed attempt on a claim in progress."""
    with db.connect() as connection:
        row = claim_row(connection, claim_id)
        if row["status"] != "in_progress":
            raise HTTPException(
                409, f"Claim {claim_id} is {row['status']}, not in_progress"
            )
        fail(connection, claim_id, failure.error)
        return to_claim(connection, claim_row(connection, claim_id))


@app.post("/api/claims/{claim_id}/steps", operation_id="add_step")
def add_step(claim_id: str, step: NewStep) -> Step:
    """Record one step the agent took on a claim."""
    with db.connect() as connection:
        claim_row(connection, claim_id)
        created_at = now()
        cursor = connection.execute(
            "INSERT INTO steps (claim_id, kind, text, created_at) VALUES (?, ?, ?, ?)",
            (claim_id, step.kind, step.text, created_at),
        )
    return Step(
        step_id=cursor.lastrowid or 0,
        claim_id=claim_id,
        kind=step.kind,
        text=step.text,
        created_at=created_at,
    )


@app.get("/api/claims/{claim_id}/steps", operation_id="list_steps")
def list_steps(claim_id: str) -> list[Step]:
    """List the agent's steps on a claim in order."""
    with db.connect() as connection:
        claim_row(connection, claim_id)
        rows = connection.execute(
            "SELECT * FROM steps WHERE claim_id = ? ORDER BY step_id", (claim_id,)
        ).fetchall()
    return [Step(**dict(row)) for row in rows]


@app.post("/api/claims/{claim_id}/decision", operation_id="record_decision")
def record_decision(claim_id: str, decision: NewDecision) -> Claim:
    """Record the agent's decision on a claim in progress."""
    payout = round(decision.payout, 2)
    if decision.decision == "approve" and payout <= 0:
        raise HTTPException(422, "An approval needs a payout over $0.00")
    if decision.decision != "approve" and payout != 0:
        raise HTTPException(422, f"A {decision.decision} has a payout of $0.00")
    with db.connect() as connection:
        row = claim_row(connection, claim_id)
        if row["status"] != "in_progress":
            raise HTTPException(
                409, f"Claim {claim_id} is {row['status']}, not in_progress"
            )
        over_limit = payout > approval_limit(connection)
        connection.execute(
            "UPDATE claims SET status = ?, decision = ?, payout = ?, reason = ?, "
            "policy_section = ?, decided_at = ? WHERE claim_id = ?",
            (
                "waiting_for_signoff" if over_limit else "decided",
                decision.decision,
                payout,
                decision.reason,
                decision.policy_section,
                now(),
                claim_id,
            ),
        )
        return to_claim(connection, claim_row(connection, claim_id))


@app.post("/api/claims/{claim_id}/payments", operation_id="pay_claim")
def pay_claim(claim_id: str, payment: NewPayment) -> Claim:
    """Pay the approved payout on a claim, once, after any sign-off it needs."""
    amount = round(payment.amount, 2)
    with db.connect() as connection:
        row = claim_row(connection, claim_id)
        if row["decision"] != "approve":
            raise HTTPException(409, f"Claim {claim_id} is not approved")
        if row["paid_at"]:
            raise HTTPException(
                409, f"Claim {claim_id} is already paid ({money(row['paid_amount'])})"
            )
        if amount != row["payout"]:
            raise HTTPException(
                409,
                f"The approved payout on {claim_id} is {money(row['payout'])}, "
                f"not {money(amount)}",
            )
        limit = approval_limit(connection)
        if row["payout"] > limit and not row["signed_off_by"]:
            raise HTTPException(
                403,
                f"Payment of {money(amount)} on {claim_id} is blocked: a payout over "
                f"{money(limit)} needs a handler's sign-off. "
                "The claim is waiting for sign-off.",
            )
        connection.execute(
            "UPDATE claims SET paid_amount = ?, paid_at = ? WHERE claim_id = ?",
            (amount, now(), claim_id),
        )
        return to_claim(connection, claim_row(connection, claim_id))


@app.post("/api/claims/{claim_id}/sign-off", operation_id="sign_off")
def sign_off(claim_id: str, sign_off: NewSignOff) -> Claim:
    """Sign off a claim waiting for sign-off, which pays it and marks it decided."""
    with db.connect() as connection:
        row = claim_row(connection, claim_id)
        if row["status"] != "waiting_for_signoff":
            raise HTTPException(
                409, f"Claim {claim_id} is {row['status']}, not waiting_for_signoff"
            )
        if sign_off.handler_id not in handlers(connection):
            raise HTTPException(404, f"Handler {sign_off.handler_id} not found")
        signed_off_at = now()
        connection.execute(
            "UPDATE claims SET status = 'decided', signed_off_by = ?, "
            "signed_off_at = ?, paid_amount = payout, paid_at = ? WHERE claim_id = ?",
            (sign_off.handler_id, signed_off_at, signed_off_at, claim_id),
        )
        return to_claim(connection, claim_row(connection, claim_id))
