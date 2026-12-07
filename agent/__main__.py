"""Work the claims queue: `uv run -m agent`, or `uv run -m agent CLM-1001`."""

import sys

from agent import main
from agent.claim import work_claim


def waiting_claims() -> list[str]:
    """Return the waiting claims in queue order."""
    with main.backend() as client:
        claims = client.get("/api/claims").raise_for_status().json()
    return [claim["claim_id"] for claim in claims if claim["status"] == "waiting"]


def cli(claim_ids: list[str]) -> None:
    """Run the agent on the claims given, or on every waiting claim."""
    claim_ids = claim_ids or waiting_claims()
    with main.backend() as client:
        run = client.post("/api/runs", json={"cap": len(claim_ids)}).json()
    for claim_id in claim_ids:
        print(work_claim(claim_id, run["run_id"]), flush=True)


if __name__ == "__main__":
    cli(sys.argv[1:])
