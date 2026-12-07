"""The claim agent: works one claim from a clean start and reports back in a line."""

import json
from typing import Any, Literal

from langchain.agents import create_agent
from langchain_core.language_models import BaseChatModel
from langchain_core.messages import AIMessage, BaseMessage, ToolMessage
from langchain_core.tools import tool

from agent import main

CALL_LIMIT = 30
UNDECIDED = "The agent stopped without recording a decision."
DOCUMENT_NAMES = {"policy-wording": "Policy wording", "claims-manual": "Claims manual"}
Document = Literal["policy-wording", "claims-manual"]


@tool
def get_claim(claim_id: str) -> str:
    """Get a claim in full: the story, the items claimed and the documents."""
    return main.get(f"/api/claims/{claim_id}")


@tool
def get_policy(policy_id: str) -> str:
    """Get a policy with its plan's limits, waiting periods, deductible and add-ons."""
    return main.get(f"/api/policies/{policy_id}")


@tool
def get_customer_history(customer_id: str) -> str:
    """Get a customer's name and earlier claims."""
    return main.get(f"/api/customers/{customer_id}/history")


@tool
def list_sections(document: Document) -> str:
    """List the numbered sections of the policy wording or the claims manual."""
    return main.get(f"/api/documents/{document}/sections")


@tool
def read_section(document: Document, number: int) -> str:
    """Read one numbered section of the policy wording or the claims manual."""
    return main.get(f"/api/documents/{document}/sections/{number}")


@tool
def record_decision(
    claim_id: str,
    decision: Literal["approve", "decline", "refer"],
    payout: float,
    reason: str,
    policy_section: str,
) -> str:
    """Record your decision on a claim. The payout is 0 on a decline or a referral."""
    return main.post(
        f"/api/claims/{claim_id}/decision",
        {
            "decision": decision,
            "payout": payout,
            "reason": reason,
            "policy_section": policy_section,
        },
    )


@tool
def pay_claim(claim_id: str, amount: float) -> str:
    """Pay the approved payout on a claim. Over $1,000 it waits for a sign-off."""
    return main.post(f"/api/claims/{claim_id}/payments", {"amount": amount})


TOOLS = [
    get_claim,
    get_policy,
    get_customer_history,
    list_sections,
    read_section,
    record_decision,
    pay_claim,
]


def system_prompt() -> str:
    """Return the instructions for working a claim."""
    with main.backend() as client:
        return client.get("/api/instructions").raise_for_status().json()["claim"]


def reading(message: ToolMessage) -> list[tuple[str, str]]:
    """Name the section a read_section call returned, for the claim page."""
    if message.name != "read_section" or message.text.startswith("Refused"):
        return []
    section = json.loads(message.text)
    name = DOCUMENT_NAMES[section["document"]]
    return [("reading", f"{name}, {section['number']}. {section['title']}")]


def steps(message: BaseMessage) -> list[tuple[str, str]]:
    """Turn one message from the agent into the steps the dashboard shows."""
    if isinstance(message, ToolMessage):
        return [("tool_result", f"{message.name}: {message.text}"), *reading(message)]
    found = [("message", str(message.text))] if message.text else []
    if isinstance(message, AIMessage):
        found += [
            (
                "tool_call",
                f"{call['name']}({json.dumps(call['args'], ensure_ascii=False)})",
            )
            for call in message.tool_calls
        ]
    return found


def work(claim_id: str, llm: BaseChatModel) -> None:
    """Stream a fresh claim agent on a claim, recording each step on the claim."""
    agent = create_agent(
        llm,
        tools=TOOLS,
        system_prompt=system_prompt(),
        middleware=main.middleware(CALL_LIMIT, "error"),
    )
    for update in agent.stream(
        {"messages": [{"role": "user", "content": f"Please decide claim {claim_id}."}]},
        stream_mode="updates",
    ):
        for node in update.values():
            for message in (node or {}).get("messages", []):
                for kind, text in steps(message):
                    main.post(
                        f"/api/claims/{claim_id}/steps", {"kind": kind, "text": text}
                    )


def outcome(claim: dict[str, Any]) -> str:
    """Describe a decided claim in one line."""
    decision = claim["decision"]
    return (
        f"{claim['claim_id']}: {decision['decision']}, "
        f"${decision['payout']:,.2f}, {claim['status']}"
    )


def failed(claim_id: str, error: str) -> str:
    """Record a failed attempt and say where the claim went."""
    with main.backend() as client:
        claim = (
            client.post(f"/api/claims/{claim_id}/fail", json={"error": error})
            .raise_for_status()
            .json()
        )
    if claim["status"] == "waiting":
        return f"{claim_id}: failed ({error}), back in the queue to try again"
    return f"{claim_id}: failed twice ({error}), left for a handler"


def work_claim(claim_id: str, run_id: str, llm: BaseChatModel | None = None) -> str:
    """Work one claim in a run with a fresh claim agent, and report back in a line."""
    with main.backend() as client:
        started = client.post(f"/api/claims/{claim_id}/start", json={"run_id": run_id})
    if started.is_error:
        return f"{claim_id}: not started. {main.reply(started)}"
    problem = UNDECIDED
    try:
        work(claim_id, llm or main.model())
    except Exception as error:  # any failure fails the attempt, and the run goes on
        problem = f"{type(error).__name__}: {str(error)[:200]}"
    with main.backend() as client:
        claim = client.get(f"/api/claims/{claim_id}").raise_for_status().json()
    if claim["status"] == "in_progress":
        return failed(claim_id, problem)
    return outcome(claim)
