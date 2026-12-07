import pytest
from fastapi.testclient import TestClient

from backend.main import app

client = TestClient(app)

QUEUE = [f"CLM-{number}" for number in range(1001, 1026)]


def new_run(cap):
    return client.post("/api/runs", json={"cap": cap}).json()["run_id"]


def start(claim_id, run_id):
    return client.post(f"/api/claims/{claim_id}/start", json={"run_id": run_id})


def fail(claim_id, error="The model timed out."):
    return client.post(f"/api/claims/{claim_id}/fail", json={"error": error})


def decide(claim_id):
    return client.post(
        f"/api/claims/{claim_id}/decision",
        json={
            "decision": "decline",
            "payout": 0,
            "reason": "Not covered.",
            "policy_section": "Section 9, General exclusions",
        },
    )


def run(run_id):
    return client.get(f"/api/runs/{run_id}").json()


def finish(run_id):
    return client.post(f"/api/runs/{run_id}/finish", json={"summary": "All done."})


def claim(claim_id):
    return client.get(f"/api/claims/{claim_id}").json()


def test_start_run():
    run_id = new_run(2)
    started = run(run_id)
    assert started["cap"] == 2
    assert started["todos"] == []
    assert started["claims_started"] == 0
    assert started["still_to_work"] == QUEUE
    assert started["finished_at"] is None


def test_cap_must_be_positive():
    assert client.post("/api/runs", json={"cap": 0}).status_code == 422


def test_cap_on_a_run():
    run_id = new_run(2)
    assert start("CLM-1001", run_id).status_code == 200
    assert start("CLM-1002", run_id).status_code == 200
    response = start("CLM-1003", run_id)
    assert response.status_code == 409
    assert "reached its cap of 2 claims" in response.json()["detail"]
    assert run(run_id)["claims_started"] == 2
    assert run(run_id)["still_to_work"] == []
    statuses = [item["status"] for item in client.get("/api/claims").json()]
    assert statuses.count("waiting") == 23


def test_start_claim_needs_a_known_run():
    assert client.post("/api/claims/CLM-1001/start", json={}).status_code == 422
    assert start("CLM-1001", "no-such-run").status_code == 404


def test_start_claim_in_a_finished_run():
    run_id = new_run(25)
    for claim_id in QUEUE:
        start(claim_id, run_id)
        decide(claim_id)
    finish(run_id)
    assert start("CLM-1001", new_run(1)).status_code == 409


def test_todos():
    run_id = new_run(2)
    todos = [
        {"content": "Work CLM-1001", "status": "done"},
        {"content": "Work CLM-1002", "status": "in_progress"},
        {"content": "Work CLM-1003", "status": "todo"},
        {"content": "Work CLM-1004", "status": "left_for_handler"},
    ]
    response = client.put(f"/api/runs/{run_id}/todos", json={"todos": todos})
    assert response.json()["todos"] == todos
    assert run(run_id)["todos"] == todos
    assert client.get("/api/runs/latest").json()["todos"] == todos


def test_todo_status_is_checked():
    run_id = new_run(2)
    response = client.put(
        f"/api/runs/{run_id}/todos",
        json={"todos": [{"content": "Work CLM-1001", "status": "maybe"}]},
    )
    assert response.status_code == 422


def test_latest_run():
    assert client.get("/api/runs/latest").status_code == 404
    new_run(1)
    second = new_run(3)
    assert client.get("/api/runs/latest").json()["run_id"] == second


def test_unknown_run():
    assert client.get("/api/runs/no-such-run").status_code == 404


def test_failed_claim_goes_back_in_the_queue():
    run_id = new_run(1)
    start("CLM-1001", run_id)
    failed = fail("CLM-1001").json()
    assert failed["status"] == "waiting"
    assert failed["attempts"] == 1
    steps = client.get("/api/claims/CLM-1001/steps").json()
    assert (steps[-1]["kind"], steps[-1]["text"]) == ("error", "The model timed out.")
    assert run(run_id)["still_to_work"] == ["CLM-1001"]
    assert start("CLM-1001", run_id).status_code == 200
    assert run(run_id)["claims_started"] == 1


def test_claim_that_fails_twice_is_left_for_a_handler():
    run_id = new_run(1)
    start("CLM-1001", run_id)
    fail("CLM-1001")
    start("CLM-1001", run_id)
    failed = fail("CLM-1001", "The provider returned an error.").json()
    assert failed["status"] == "decided"
    assert failed["attempts"] == 2
    assert failed["decision"]["decision"] == "refer"
    assert failed["decision"]["payout"] == 0
    assert "failed on this claim twice" in failed["decision"]["reason"]
    assert "The provider returned an error." in failed["decision"]["reason"]
    assert client.get("/api/claims").json()[0]["attempts"] == 2


@pytest.mark.parametrize("payout", [420.0, 1150.0])
def test_decided_claim_is_never_put_back(payout):
    run_id = new_run(1)
    start("CLM-1001", run_id)
    client.post(
        "/api/claims/CLM-1001/decision",
        json={
            "decision": "approve",
            "payout": payout,
            "reason": "Covered.",
            "policy_section": "Section 3, Trip Delay",
        },
    )
    before = claim("CLM-1001")
    assert fail("CLM-1001").status_code == 409
    assert claim("CLM-1001") == before


def test_finish_refuses_while_claims_are_owed():
    run_id = new_run(2)
    start("CLM-1001", run_id)
    decide("CLM-1001")
    response = finish(run_id)
    assert response.status_code == 409
    assert "still to work CLM-1002" in response.json()["detail"]
    start("CLM-1002", run_id)
    fail("CLM-1002")
    response = finish(run_id)
    assert response.status_code == 409
    assert response.json()["detail"].endswith("still to work CLM-1002")
    start("CLM-1002", run_id)
    decide("CLM-1002")
    finished = finish(run_id).json()
    assert finished["summary"] == "All done."
    assert finished["finished_at"] is not None
    assert finish(run_id).status_code == 409


def test_new_run_tidies_up_claims_left_in_progress():
    run_id = new_run(2)
    start("CLM-1001", run_id)
    start("CLM-1002", run_id)
    fail("CLM-1002")
    start("CLM-1002", run_id)
    new_run(1)
    assert (claim("CLM-1001")["status"], claim("CLM-1001")["attempts"]) == (
        "waiting",
        1,
    )
    left = claim("CLM-1002")
    assert (left["status"], left["attempts"]) == ("decided", 2)
    assert left["decision"]["decision"] == "refer"
