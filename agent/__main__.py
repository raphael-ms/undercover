"""Run the UnderCover Agent.

`uv run -m agent` works every waiting claim, `uv run -m agent --cap 5` at most five,
and `uv run -m agent CLM-1001` one named claim.
"""

import argparse
import sys

from agent import main
from agent.claim import work_claim
from agent.queue import run_queue


def waiting_count() -> int:
    """Count the waiting claims."""
    with main.backend() as client:
        claims = client.get("/api/claims").raise_for_status().json()
    return sum(claim["status"] == "waiting" for claim in claims)


def cli(args: list[str]) -> None:
    """Work one named claim, or run the queue agent up to a cap."""
    parser = argparse.ArgumentParser(prog="uv run -m agent")
    parser.add_argument("claim_id", nargs="?", help="work one claim, such as CLM-1001")
    parser.add_argument("--cap", type=int, help="work at most this many claims")
    chosen = parser.parse_args(args)
    if chosen.claim_id:
        with main.backend() as client:
            run = client.post("/api/runs", json={"cap": 1}).raise_for_status().json()
        print(work_claim(chosen.claim_id, run["run_id"]), flush=True)
        return
    cap = chosen.cap or waiting_count()
    if cap == 0:
        print("No claims are waiting.")
        return
    print(run_queue(cap))


if __name__ == "__main__":
    cli(sys.argv[1:])
