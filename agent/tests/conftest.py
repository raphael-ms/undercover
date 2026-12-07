import pytest
from fastapi.testclient import TestClient

from agent import main
from backend import seed
from backend.main import app


@pytest.fixture(autouse=True)
def database(tmp_path, monkeypatch):
    """Give each test a freshly seeded database of its own."""
    monkeypatch.setenv("UNDERCOVER_DB", str(tmp_path / "test.db"))
    seed.seed()


@pytest.fixture(autouse=True)
def backend(monkeypatch):
    """Send the agent's calls to the test backend, and retry without waiting."""
    monkeypatch.setattr(main, "backend", lambda: TestClient(app))
    monkeypatch.setattr(main, "RETRY_DELAY", 0)
