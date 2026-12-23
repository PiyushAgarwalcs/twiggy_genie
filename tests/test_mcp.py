"""
Tests the starter MCP endpoint and per-request bearer authentication.
Where it fits       : backend test suite.
Used by             : pytest.
Key rules           : MCP requests require a valid non-web token each time.
"""

from uuid import uuid4

from fastapi.testclient import TestClient


def test_mcp_endpoint_rejects_missing_and_bad_tokens(client: TestClient) -> None:
    """Rejects MCP protocol requests without a valid bearer token."""
    payload = {
        "jsonrpc": "2.0",
        "id": 1,
        "method": "initialize",
        "params": {
            "protocolVersion": "2025-03-26",
            "capabilities": {},
            "clientInfo": {"name": "step-three-test", "version": "1.0"},
        },
    }
    no_token = client.post(
        "/mcp",
        json=payload,
        headers={"Accept": "application/json", "Host": "testserver.local"},
    )
    bad_token = client.post(
        "/mcp",
        json=payload,
        headers={
            "Accept": "application/json",
            "Authorization": "Bearer invalid-token",
            "Host": "testserver.local",
        },
    )
    assert no_token.status_code == 401
    assert bad_token.status_code == 401


def test_web_token_is_forbidden_from_mcp(client: TestClient) -> None:
    """Refuses web tokens at the MCP endpoint with HTTP 403."""
    signup = client.post(
        "/api/auth/signup",
        json={"email": f"{uuid4()}@example.test", "password": "correct-horse-battery"},
    )
    response = client.post(
        "/mcp",
        json={"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {}},
        headers={
            "Accept": "application/json",
            "Authorization": f"Bearer {signup.json()['token']}",
            "Host": "testserver.local",
        },
    )
    assert response.status_code == 403


def test_mcp_host_check_and_trailing_slash_redirect(client: TestClient) -> None:
    """Keeps DNS-rebinding protection and exposes the SDK path redirect."""
    token = client.post("/api/eval/token", json={"city": "Pune"}).json()["token"]
    base_headers = {"Authorization": f"Bearer {token}"}
    slash_response = client.get(
        "/mcp/",
        headers={**base_headers, "Host": "testserver.local"},
        follow_redirects=False,
    )
    invalid_host = client.get(
        "/mcp",
        headers={**base_headers, "Host": "untrusted.example"},
        follow_redirects=False,
    )
    assert slash_response.status_code == 307
    assert slash_response.headers["location"].endswith("/mcp")
    assert invalid_host.status_code == 421


def test_eval_token_lists_and_calls_the_empty_cart_tool(client: TestClient) -> None:
    """Uses an eval token to initialize, list, and call view_cart over MCP."""
    token_response = client.post("/api/eval/token", json={"city": "Bengaluru"})
    token = token_response.json()["token"]
    headers = {
        "Accept": "application/json",
        "Authorization": f"Bearer {token}",
        "Host": "testserver.local",
    }
    initialized = client.post(
        "/mcp",
        json={
            "jsonrpc": "2.0",
            "id": 1,
            "method": "initialize",
            "params": {
                "protocolVersion": "2025-03-26",
                "capabilities": {},
                "clientInfo": {"name": "step-three-test", "version": "1.0"},
            },
        },
        headers=headers,
    )
    assert initialized.status_code == 200
    assert initialized.json()["result"]["protocolVersion"] == "2025-03-26"
    client.post(
        "/mcp",
        json={"jsonrpc": "2.0", "method": "notifications/initialized"},
        headers=headers,
    )
    tools = client.post(
        "/mcp",
        json={"jsonrpc": "2.0", "id": 2, "method": "tools/list", "params": {}},
        headers=headers,
    )
    assert [tool["name"] for tool in tools.json()["result"]["tools"]] == ["view_cart"]
    cart = client.post(
        "/mcp",
        json={
            "jsonrpc": "2.0",
            "id": 3,
            "method": "tools/call",
            "params": {"name": "view_cart", "arguments": {}},
        },
        headers=headers,
    )
    assert cart.status_code == 200
    assert cart.json()["result"]["structuredContent"] == {
        "items": [],
        "total": "0.00",
        "restaurant": None,
        "limits": {},
    }
