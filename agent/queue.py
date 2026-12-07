"""The queue agent: plans a run, hands each claim to a claim agent and sums up."""

import json
from collections.abc import Callable
from typing import Any, Literal, TypedDict

from langchain.agents import create_agent
from langchain_core.language_models import BaseChatModel
from langchain_core.messages import ToolMessage
from langchain_core.tools import BaseTool, tool
from langgraph.checkpoint.memory import InMemorySaver

from agent import main
from agent.claim import work_claim

RESUMES = 3
ClaimModel = Callable[[str], BaseChatModel]


class TodoItem(TypedDict):
    content: str
    status: Literal["todo", "in_progress", "done", "left_for_handler"]


def tools(run_id: str, claim_model: ClaimModel) -> list[BaseTool]:
    """Make the queue agent's tools for one run."""

    @tool
    def list_waiting_claims() -> str:
        """List the waiting claims in queue order, with how often each has failed."""
        with main.backend() as client:
            claims = client.get("/api/claims").raise_for_status().json()
        return json.dumps(
            [
                {
                    key: claim[key]
                    for key in (
                        "claim_id",
                        "claim_type",
                        "summary",
                        "amount_claimed",
                        "attempts",
                    )
                }
                for claim in claims
                if claim["status"] == "waiting"
            ]
        )

    @tool
    def write_todos(todos: list[TodoItem]) -> str:
        """Replace the run's to-do list, which the claims team watches."""
        with main.backend() as client:
            client.put(
                f"/api/runs/{run_id}/todos", json={"todos": todos}
            ).raise_for_status()
        return f"To-do list updated with {len(todos)} items."

    @tool(name_or_callable="work_claim")
    def work(claim_id: str) -> str:
        """Hand one claim to a fresh claim agent, which replies in one line."""
        return work_claim(claim_id, run_id, claim_model(claim_id))

    @tool
    def finish_run(summary: str) -> str:
        """Finish the run with a summary for the claims handlers."""
        result = main.post(f"/api/runs/{run_id}/finish", {"summary": summary})
        return result if result.startswith("Refused") else "The run is finished."

    return [list_waiting_claims, write_todos, work, finish_run]


def get_run(run_id: str) -> dict[str, Any]:
    """Read a run from the backend."""
    with main.backend() as client:
        return client.get(f"/api/runs/{run_id}").raise_for_status().json()


def nudge(still_to_work: list[str]) -> str:
    """Tell a queue agent that stopped early what is left."""
    if still_to_work:
        return (
            f"The run isn't finished. Still to work: {', '.join(still_to_work)}. "
            "Work them, keep the to-do list up to date, then call finish_run."
        )
    return "Every claim is worked. Call finish_run with your summary."


def run_queue(
    cap: int,
    llm: BaseChatModel | None = None,
    claim_model: ClaimModel | None = None,
) -> str:
    """Run the queue agent on a run capped at a number of claims; return its summary."""
    with main.backend() as client:
        run = client.post("/api/runs", json={"cap": cap}).raise_for_status().json()
        instructions = client.get("/api/instructions").raise_for_status().json()
    run_id = run["run_id"]
    claim_model = claim_model or (lambda _: main.model())
    agent = create_agent(
        llm or main.model(),
        tools=tools(run_id, claim_model),
        system_prompt=instructions["queue"],
        middleware=main.middleware(4 * cap + 10, "continue"),
        checkpointer=InMemorySaver(),
    )
    message = f"Please run the queue. This run is capped at {cap} claims."
    for _ in range(RESUMES + 1):
        try:
            for update in agent.stream(
                {"messages": [{"role": "user", "content": message}]},
                config={"configurable": {"thread_id": run_id}},
                stream_mode="updates",
            ):
                print_claim_lines(update)
        except Exception as error:  # the queue agent stopped; resume it below
            print(f"The queue agent stopped: {type(error).__name__}: {error}")
        run = get_run(run_id)
        if run["finished_at"]:
            return run["summary"]
        message = nudge(run["still_to_work"])
    return finish_for_the_agent(run_id, claim_model)


def print_claim_lines(update: dict[str, Any]) -> None:
    """Print the line each claim agent reported back, as the run goes."""
    for node in update.values():
        for message in (node or {}).get("messages", []):
            if isinstance(message, ToolMessage) and message.name == "work_claim":
                print(message.text, flush=True)


def finish_for_the_agent(run_id: str, claim_model: ClaimModel) -> str:
    """Work what a queue agent left, then finish the run with a summary that says so."""
    lines = []
    while still_to_work := get_run(run_id)["still_to_work"]:
        line = work_claim(still_to_work[0], run_id, claim_model(still_to_work[0]))
        print(line, flush=True)
        lines.append(line)
    summary = "The queue agent stopped before it finished the run" + (
        f", so the harness worked what it left: {'; '.join(lines)}." if lines else "."
    )
    with main.backend() as client:
        client.post(
            f"/api/runs/{run_id}/finish", json={"summary": summary}
        ).raise_for_status()
    return summary
