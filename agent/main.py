"""What the UnderCover Agent's two agents share: the backend, model and harness."""

import os
from typing import Any, Literal

import httpx
from dotenv import load_dotenv
from langchain.agents.middleware import (
    AgentMiddleware,
    ModelCallLimitMiddleware,
    ModelRetryMiddleware,
    ToolRetryMiddleware,
)
from langchain_openai import ChatOpenAI
from pydantic import SecretStr

load_dotenv(override=True)

BACKEND_URL = os.getenv("BACKEND_URL", "http://127.0.0.1:8000")
OPENROUTER_BASE_URL = "https://openrouter.ai/api/v1"
DEFAULT_MODEL = "deepseek/deepseek-v4.1-flash"
RETRY_DELAY = 1.0


def backend() -> httpx.Client:
    """Return a client for the UnderCover backend."""
    return httpx.Client(base_url=BACKEND_URL, timeout=30)


def reply(response: httpx.Response) -> str:
    """Return the backend's reply as text, or why it refused, for the model."""
    if response.is_error:
        return f"Refused with HTTP {response.status_code}: {response.json()['detail']}"
    return response.text


def get(path: str) -> str:
    """Read from the backend."""
    with backend() as client:
        return reply(client.get(path))


def post(path: str, body: dict[str, Any]) -> str:
    """Send to the backend."""
    with backend() as client:
        return reply(client.post(path, json=body))


def put(path: str, body: dict[str, Any]) -> str:
    """Replace something in the backend."""
    with backend() as client:
        return reply(client.put(path, json=body))


def model() -> ChatOpenAI:
    """Return the model named in MODEL_NAME, or DeepSeek V4.1 Flash by default."""
    name = os.getenv("MODEL_NAME")
    return ChatOpenAI(
        model=name or DEFAULT_MODEL,
        base_url=OPENROUTER_BASE_URL,
        api_key=SecretStr(os.environ["OPENROUTER_API_KEY"]),
        reasoning_effort=None if name else "low",
        timeout=120,
        max_retries=10,
    )


def middleware(
    call_limit: int, on_failure: Literal["error", "continue"]
) -> list[AgentMiddleware[Any, Any]]:
    """Retry failed model calls and unreachable tools, and cap the model calls."""
    return [
        ModelRetryMiddleware(
            max_retries=3,
            on_failure=on_failure,
            initial_delay=RETRY_DELAY,
        ),
        ToolRetryMiddleware(
            max_retries=3,
            retry_on=(httpx.TransportError,),
            on_failure="error",
            initial_delay=RETRY_DELAY,
        ),
        ModelCallLimitMiddleware(run_limit=call_limit, exit_behavior="error"),
    ]
