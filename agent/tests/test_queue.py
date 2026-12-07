import pytest
from fastapi.testclient import TestClient
from langchain_core.messages import AIMessage
from pydantic import ValidationError

from agent import __main__ as cli
from agent import queue
from agent.tests.stubs import call, deciding, failing, stub
from backend.main import app

client = TestClient(app)


def todos(*statuses):
    return call(
        "write_todos",
        todos=[
            {"content": f"Work CLM-{1001 + number}", "status": status}
            for number, status in enumerate(statuses)
        ],
    )


def claims_by(models):
    """Give each claim agent the next stub model scripted for its claim."""
    return lambda claim_id: models[claim_id].pop(0)


def deciders(*claim_ids):
    return {claim_id: [stub(*deciding(claim_id, 100.0))] for claim_id in claim_ids}


def statuses():
    return [claim["status"] for claim in client.get("/api/claims").json()]


def latest():
    return client.get("/api/runs/latest").json()


def test_a_run_plans_works_and_sums_up(capsys):
    llm = stub(
        call("list_waiting_claims"),
        todos("todo", "todo", "todo"),
        todos("in_progress", "todo", "todo"),
        call("work_claim", claim_id="CLM-1001"),
        todos("done", "in_progress", "todo"),
        call("work_claim", claim_id="CLM-1002"),
        call("work_claim", claim_id="CLM-1003"),
        todos("done", "done", "done"),
        call("finish_run", summary="Three claims approved."),
        AIMessage("Finished."),
    )
    summary = queue.run_queue(
        3, llm, claims_by(deciders("CLM-1001", "CLM-1002", "CLM-1003"))
    )
    assert summary == "Three claims approved."
    run = latest()
    assert [todo["status"] for todo in run["todos"]] == ["done"] * 3
    assert run["todos"][0]["content"] == "Work CLM-1001"
    assert run["finished_at"] is not None
    assert statuses()[:3] == ["decided"] * 3
    assert statuses().count("waiting") == 22
    assert (
        capsys.readouterr().out.splitlines()[0] == "CLM-1001: approve, $100.00, decided"
    )


def test_list_waiting_claims_and_the_todo_states():
    run_id = client.post("/api/runs", json={"cap": 1}).json()["run_id"]
    tools = {tool.name: tool for tool in queue.tools(run_id, claims_by({}))}
    listed = tools["list_waiting_claims"].invoke({})
    assert '"claim_id": "CLM-1001"' in listed
    assert '"attempts": 0' in listed
    assert '"story"' not in listed
    with pytest.raises(ValidationError, match="todo"):
        tools["write_todos"].invoke(
            {"todos": [{"content": "Work CLM-1001", "status": "maybe"}]}
        )


def test_a_claim_past_the_cap_is_refused(capsys):
    llm = stub(
        call("work_claim", claim_id="CLM-1001"),
        call("work_claim", claim_id="CLM-1002"),
        call("finish_run", summary="One claim approved."),
        AIMessage("Finished."),
    )
    queue.run_queue(1, llm, claims_by(deciders("CLM-1001", "CLM-1002")))
    lines = capsys.readouterr().out.splitlines()
    assert lines[1].startswith("CLM-1002: not started. Refused with HTTP 409")
    assert statuses()[1] == "waiting"


def test_a_failed_claim_does_not_stop_the_run_and_is_tried_again(capsys):
    models = deciders("CLM-1002")
    models["CLM-1001"] = [failing(), stub(*deciding("CLM-1001", 100.0))]
    llm = stub(
        call("work_claim", claim_id="CLM-1001"),
        call("work_claim", claim_id="CLM-1002"),
        call("work_claim", claim_id="CLM-1001"),
        call("finish_run", summary="Two claims approved."),
        AIMessage("Finished."),
    )
    assert queue.run_queue(2, llm, claims_by(models)) == "Two claims approved."
    lines = capsys.readouterr().out.splitlines()
    assert "back in the queue" in lines[0]
    assert lines[1:] == [
        "CLM-1002: approve, $100.00, decided",
        "CLM-1001: approve, $100.00, decided",
    ]
    assert client.get("/api/claims/CLM-1001").json()["attempts"] == 1


def test_a_claim_that_fails_twice_is_left_for_a_handler():
    models = {"CLM-1001": [failing(), failing()]}
    llm = stub(
        todos("in_progress"),
        call("work_claim", claim_id="CLM-1001"),
        call("work_claim", claim_id="CLM-1001"),
        todos("left_for_handler"),
        call("finish_run", summary="One claim left for a handler."),
        AIMessage("Finished."),
    )
    queue.run_queue(1, llm, claims_by(models))
    left = client.get("/api/claims/CLM-1001").json()
    assert (left["status"], left["decision"]["decision"]) == ("decided", "refer")
    assert latest()["todos"][0]["status"] == "left_for_handler"


def test_finishing_too_early_is_refused(capsys):
    llm = stub(
        call("work_claim", claim_id="CLM-1001"),
        call("finish_run", summary="Done."),
        call("work_claim", claim_id="CLM-1002"),
        call("finish_run", summary="Two claims approved."),
        AIMessage("Finished."),
    )
    summary = queue.run_queue(2, llm, claims_by(deciders("CLM-1001", "CLM-1002")))
    assert summary == "Two claims approved."
    assert statuses()[:2] == ["decided", "decided"]


def test_a_queue_agent_that_stops_is_resumed():
    llm = stub(
        call("work_claim", claim_id="CLM-1001"),
        AIMessage("I'll stop here."),
        call("work_claim", claim_id="CLM-1002"),
        call("finish_run", summary="Two claims approved."),
        AIMessage("Finished."),
    )
    summary = queue.run_queue(2, llm, claims_by(deciders("CLM-1001", "CLM-1002")))
    assert summary == "Two claims approved."


def test_the_harness_finishes_for_a_queue_agent_that_keeps_stopping(capsys):
    llm = stub(*[AIMessage("I'll stop here.")] * (queue.RESUMES + 1))
    summary = queue.run_queue(2, llm, claims_by(deciders("CLM-1001", "CLM-1002")))
    assert summary.startswith("The queue agent stopped before it finished the run")
    assert "CLM-1001: approve, $100.00, decided" in summary
    assert "CLM-1002: approve, $100.00, decided" in summary
    assert latest()["summary"] == summary
    assert statuses()[2] == "waiting"


def test_a_failing_queue_model_is_resumed_then_finished_for(capsys):
    summary = queue.run_queue(1, failing(), claims_by(deciders("CLM-1001")))
    assert "CLM-1001: approve" in summary
    assert statuses()[0] == "decided"


def test_nudge():
    assert "Still to work: CLM-1001, CLM-1002" in queue.nudge(["CLM-1001", "CLM-1002"])
    assert queue.nudge([]).startswith("Every claim is worked")


def test_cli_with_a_cap(monkeypatch):
    caps = []
    monkeypatch.setattr(cli, "run_queue", lambda cap: caps.append(cap) or "Done.")
    cli.cli(["--cap", "5"])
    cli.cli([])
    assert caps == [5, 25]


def test_cli_with_no_waiting_claims(monkeypatch, capsys):
    monkeypatch.setattr(cli, "waiting_count", lambda: 0)
    cli.cli([])
    assert capsys.readouterr().out == "No claims are waiting.\n"


def test_cli_with_one_claim(monkeypatch, capsys):
    monkeypatch.setattr(
        cli,
        "work_claim",
        lambda claim_id, run_id: (
            f"{claim_id}: in run {client.get(f'/api/runs/{run_id}').json()['cap']}"
        ),
    )
    cli.cli(["CLM-1001"])
    assert capsys.readouterr().out == "CLM-1001: in run 1\n"


def test_a_queue_agent_over_its_call_limit_is_stopped_and_finished_for(capsys):
    llm = stub(*[call("list_waiting_claims")] * 100)
    summary = queue.run_queue(1, llm, claims_by(deciders("CLM-1001")))
    out = capsys.readouterr().out
    assert "The queue agent stopped: ModelCallLimitExceededError" in out
    assert "CLM-1001: approve" in summary
