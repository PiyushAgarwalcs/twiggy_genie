"""
Tests the Genie tool gate and chat API boundary.
Where it fits       : agent stage.
Used by             : pytest.
Key rules           : ungrounded dishes and placing orders are refused before MCP execution.
"""

import asyncio
from concurrent.futures import ThreadPoolExecutor
from types import SimpleNamespace

import httpx
import pytest
from fastapi.testclient import TestClient
from groq import RateLimitError

from backend import agent
from backend.agent import _text_tool_request, _update_state
from backend.agent_rules import tool_gate


def test_tool_gate_requires_a_seen_dish_and_blocks_orders() -> None:
    """Allows only a dish returned by search or already present in the cart."""
    state: dict[str, object] = {"recent_results": [{"id": "d-1"}]}
    allowed, _ = tool_gate("add_to_cart", {"dish_id": "d-1"}, state, 0)
    assert allowed
    allowed, result = tool_gate("add_to_cart", {"dish_id": "invented"}, state, 0)
    assert not allowed
    assert result["code"] == "dish_not_seen"
    allowed, result = tool_gate("place_order", {"confirmation_id": "x"}, state, 0)
    assert not allowed
    assert result["code"] == "approval_required"


def test_tool_gate_caps_calls_and_rejects_unknown_tools() -> None:
    """Keeps model output within the tool set and per-turn call limit."""
    allowed, result = tool_gate("view_cart", {}, {}, 8)
    assert not allowed
    assert result["code"] == "tool_limit"
    allowed, result = tool_gate("drop_database", {}, {}, 0)
    assert not allowed
    assert result["code"] == "unknown_tool"


def test_text_tool_request_parser_accepts_only_named_json_shape() -> None:
    """Supports JSON-shaped function requests without evaluating model code."""
    parsed = _text_tool_request(
        '```json\n{"tool":"search_restaurants","arguments":{"text":"dosa"}}\n```'
    )
    assert parsed == ("search_restaurants", {"text": "dosa"})
    assert _text_tool_request("I can help you search.") is None


def test_search_results_ground_future_cart_calls() -> None:
    """Stores only returned dish IDs for the later add-to-cart gate."""
    state: dict[str, object] = {}
    _update_state(
        state,
        "search_restaurants",
        [{"id": "r1", "dishes": [{"id": "d1", "name": "Dosa"}]}],
    )
    allowed, _ = tool_gate("add_to_cart", {"dish_id": "d1"}, state, 0)
    assert allowed


def test_missing_groq_key_returns_a_clear_chat_error(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Leaves the server available when model credentials are not configured."""
    monkeypatch.setattr(agent, "GROQ_API_KEY", "")
    token = client.post(
        "/api/eval/token",
        json={"city": "Bengaluru", "diet": "veg", "allergens": [], "budget": None},
    ).json()["token"]
    response = client.post(
        "/api/chat",
        json={"message": "Find dinner"},
        headers={"Authorization": f"Bearer {token}"},
    )
    assert response.status_code == 200
    assert "model_not_configured" in response.text


def test_model_failure_returns_a_clear_stream_error(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Turns a failed model request into a stable error event."""

    class BrokenCompletions:
        async def create(self, **_: object) -> object:
            raise RuntimeError("simulated model failure")

    fake_client = SimpleNamespace(chat=SimpleNamespace(completions=BrokenCompletions()))
    monkeypatch.setattr(agent, "AsyncGroq", lambda **_: fake_client)
    token = client.post(
        "/api/eval/token",
        json={"city": "Bengaluru", "diet": "veg", "allergens": [], "budget": None},
    ).json()["token"]
    response = client.post(
        "/api/chat",
        json={"message": "hello"},
        headers={"Authorization": f"Bearer {token}"},
    )
    assert response.status_code == 200
    assert "model_error" in response.text


def test_rate_limit_returns_a_clear_stream_error(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Reports a simulated free-tier rate limit without exposing provider details."""

    class LimitedCompletions:
        async def create(self, **_: object) -> object:
            response = httpx.Response(
                429,
                headers={"retry-after": "0"},
                request=httpx.Request("POST", "https://api.groq.com"),
            )
            raise RateLimitError("limited", response=response, body=None)

    fake_client = SimpleNamespace(chat=SimpleNamespace(completions=LimitedCompletions()))
    monkeypatch.setattr(agent, "AsyncGroq", lambda **_: fake_client)
    token = client.post(
        "/api/eval/token",
        json={"city": "Bengaluru", "diet": "veg", "allergens": [], "budget": None},
    ).json()["token"]
    response = client.post(
        "/api/chat",
        json={"message": "hello"},
        headers={"Authorization": f"Bearer {token}"},
    )
    assert response.status_code == 200
    assert "model_rate_limited" in response.text


def test_latest_conversation_is_empty_for_new_user(client: TestClient) -> None:
    """Returns a stable empty shape before the first chat turn."""
    token = client.post(
        "/api/eval/token",
        json={"city": "Bengaluru", "diet": "veg", "allergens": [], "budget": None},
    ).json()["token"]
    response = client.get("/api/conversations/latest", headers={"Authorization": f"Bearer {token}"})
    assert response.status_code == 200
    assert response.json() == {"conversation_id": None, "messages": []}


def test_running_conversation_returns_conflict(client: TestClient) -> None:
    """Refuses a second message while the same user's first turn is active."""
    token = client.post(
        "/api/eval/token",
        json={"city": "Bengaluru", "diet": "veg", "allergens": [], "budget": None},
    ).json()["token"]
    profile = client.get("/api/users/me", headers={"Authorization": f"Bearer {token}"}).json()
    user_id = profile["id"]
    lock = asyncio.Lock()
    asyncio.run(lock.acquire())
    agent.CONVERSATION_LOCKS[user_id] = lock
    try:
        response = client.post(
            "/api/chat",
            json={"message": "hello"},
            headers={"Authorization": f"Bearer {token}"},
        )
    finally:
        lock.release()
        agent.CONVERSATION_LOCKS.pop(user_id, None)
    assert response.status_code == 409
    assert response.json()["detail"]["code"] == "conversation_busy"


def test_ten_parallel_chats_use_real_mcp_without_pool_deadlock(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Exercises ten concurrent fake-model chats and real internal MCP searches."""

    class FakeCompletions:
        async def create(self, **_: object) -> SimpleNamespace:
            return SimpleNamespace(
                choices=[
                    SimpleNamespace(
                        message=SimpleNamespace(
                            content="I found safe restaurant options.", tool_calls=None
                        )
                    )
                ],
                usage=SimpleNamespace(prompt_tokens=20, completion_tokens=8),
            )

    fake_client = SimpleNamespace(chat=SimpleNamespace(completions=FakeCompletions()))
    monkeypatch.setattr(agent, "AsyncGroq", lambda **_: fake_client)
    tokens: list[str] = []
    for _ in range(10):
        response = client.post(
            "/api/eval/token",
            json={"city": "Bengaluru", "diet": "veg", "allergens": [], "budget": None},
        )
        tokens.append(response.json()["token"])

    def send_chat(token: str) -> str:
        response = client.post(
            "/api/chat",
            json={"message": "Find dinner restaurants"},
            headers={"Authorization": f"Bearer {token}"},
        )
        assert response.status_code == 200
        return response.text

    with ThreadPoolExecutor(max_workers=10) as executor:
        responses = list(executor.map(send_chat, tokens, timeout=30))
    assert all("event: tool" in response and "event: done" in response for response in responses)
    saved = client.get(
        "/api/conversations/latest", headers={"Authorization": f"Bearer {tokens[0]}"}
    )
    assert saved.status_code == 200
    assert [item["role"] for item in saved.json()["messages"]] == ["user", "assistant"]
