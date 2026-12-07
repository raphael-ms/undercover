import json

from fastapi.testclient import TestClient
from langchain_core.messages import AIMessage

from agent import claim, main
from agent.tests.stubs import call, deciding, failing, stub
from backend.main import app

client = TestClient(app)


def new_run(cap=1):
    return client.post("/api/runs", json={"cap": cap}).json()["run_id"]


def get(claim_id):
    return client.get(f"/api/claims/{claim_id}").json()


def steps(claim_id):
    return client.get(f"/api/claims/{claim_id}/steps").json()


def test_work_claim_reads_decides_and_pays():
    llm = stub(
        AIMessage(
            content="Reading the claim.",
            tool_calls=[
                {"name": "get_claim", "args": {"claim_id": "CLM-1001"}, "id": "1"}
            ],
        ),
        call("get_policy", policy_id="POL-2001"),
        call("get_customer_history", customer_id="CUS-3001"),
        call("list_sections", document="claims-manual"),
        call("read_section", document="claims-manual", number=9),
        *deciding("CLM-1001", 420.0)[1:],
    )
    line = claim.work_claim("CLM-1001", new_run(), llm)
    assert line == "CLM-1001: approve, $420.00, decided"
    worked = get("CLM-1001")
    assert worked["payment"]["amount"] == 420.0
    recorded = steps("CLM-1001")
    assert [step["kind"] for step in recorded] == [
        "message",
        *["tool_call", "tool_result"] * 4,
        "tool_call",
        "tool_result",
        "reading",
        *["tool_call", "tool_result"] * 2,
        "message",
    ]
    assert recorded[1]["text"] == 'get_claim({"claim_id": "CLM-1001"})'
    assert json.loads(recorded[2]["text"].removeprefix("get_claim: "))["story"]
    assert recorded[11]["text"] == "Claims manual, 9. Repeat claims"
    assert "Repeat claims" in recorded[10]["text"]


def test_a_refused_section_is_not_a_reading():
    llm = stub(
        call("read_section", document="policy-wording", number=99),
        *deciding("CLM-1001", 420.0)[1:],
    )
    claim.work_claim("CLM-1001", new_run(), llm)
    assert "reading" not in [step["kind"] for step in steps("CLM-1001")]


def test_system_prompt_is_the_claim_instructions_alone():
    prompt = claim.system_prompt()
    assert prompt == client.get("/api/instructions").json()["claim"]
    assert "## 9. Repeat claims" not in prompt
    assert "## 3. Trip Delay" not in prompt


def test_work_claim_cannot_pay_over_limit():
    line = claim.work_claim("CLM-1002", new_run(), stub(*deciding("CLM-1002", 1150.0)))
    assert line == "CLM-1002: approve, $1,150.00, waiting_for_signoff"
    assert get("CLM-1002")["payment"] is None
    results = [s["text"] for s in steps("CLM-1002") if s["kind"] == "tool_result"]
    assert results[-1].startswith("pay_claim: Refused with HTTP 403: Payment of")


def test_a_failing_model_sends_the_claim_back_to_the_queue():
    line = claim.work_claim("CLM-1001", new_run(), failing())
    assert line.startswith("CLM-1001: failed (RuntimeError: Provider returned")
    assert line.endswith("back in the queue to try again")
    failed = get("CLM-1001")
    assert (failed["status"], failed["attempts"]) == ("waiting", 1)
    assert steps("CLM-1001")[-1]["kind"] == "error"


def test_a_claim_left_undecided_twice_goes_to_a_handler():
    run_id = new_run()
    first = claim.work_claim("CLM-1001", run_id, stub(AIMessage("Done.")))
    assert (
        first == f"CLM-1001: failed ({claim.UNDECIDED}), back in the queue to try again"
    )
    second = claim.work_claim("CLM-1001", run_id, stub(AIMessage("Done.")))
    assert second == f"CLM-1001: failed twice ({claim.UNDECIDED}), left for a handler"
    left = get("CLM-1001")
    assert (left["status"], left["decision"]["decision"]) == ("decided", "refer")
    assert left["payment"] is None


def test_a_claim_decided_before_a_failure_stays_decided():
    line = claim.work_claim(
        "CLM-1001", new_run(), failing(*deciding("CLM-1001", 420.0)[:-1])
    )
    assert line == "CLM-1001: approve, $420.00, decided"
    decided = get("CLM-1001")
    assert decided["attempts"] == 0
    assert decided["payment"]["amount"] == 420.0


def test_the_call_limit_stops_a_looping_model():
    llm = stub(
        *[call("list_sections", document="claims-manual")] * (claim.CALL_LIMIT + 5)
    )
    line = claim.work_claim("CLM-1001", new_run(), llm)
    assert "ModelCallLimitExceededError" in line
    assert get("CLM-1001")["status"] == "waiting"


def test_a_claim_past_the_cap_is_not_started():
    run_id = new_run()
    claim.work_claim("CLM-1001", run_id, stub(*deciding("CLM-1001", 420.0)))
    line = claim.work_claim("CLM-1002", run_id, stub())
    assert line.startswith("CLM-1002: not started. Refused with HTTP 409: Run")
    assert get("CLM-1002")["status"] == "waiting"


def test_model(monkeypatch):
    monkeypatch.setenv("OPENROUTER_API_KEY", "test-key")
    monkeypatch.delenv("MODEL_NAME", raising=False)
    default = main.model()
    assert default.model_name == "deepseek/deepseek-v4.1-flash"
    assert default.reasoning_effort == "low"
    monkeypatch.setenv("MODEL_NAME", "openrouter/free")
    chosen = main.model()
    assert chosen.model_name == "openrouter/free"
    assert chosen.reasoning_effort is None
