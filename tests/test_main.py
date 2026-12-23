"""
Checks the health endpoints of the FastAPI application.
Where it fits       : backend test suite.
Used by             : pytest.
Key rules           : health is process-only and ready checks the database.
"""

import os

os.environ.setdefault(
    "DATABASE_URL",
    "postgresql+asyncpg://twiggy_genie:local_development_only@127.0.0.1:5433/twiggy_genie",
)
os.environ.setdefault("GROQ_API_KEY", "test-key")
os.environ.setdefault("TOKEN_SECRET", "test-secret")

from fastapi.testclient import TestClient

from backend.config import FRONTEND_URL


def test_health_returns_ok(client: TestClient) -> None:
    """Checks that the process health endpoint responds successfully."""
    response = client.get("/health")
    assert response.status_code == 200
    assert response.json() == {"status": "ok"}


def test_ready_checks_database(client: TestClient) -> None:
    """Checks that readiness attempts a database connection."""
    response = client.get("/ready")
    assert response.status_code == 200


def test_cors_allows_only_the_configured_frontend(client: TestClient) -> None:
    """Allows browser auth requests from the configured site and rejects other origins."""
    allowed = client.options(
        "/api/auth/login",
        headers={
            "Origin": FRONTEND_URL,
            "Access-Control-Request-Method": "POST",
            "Access-Control-Request-Headers": "authorization,content-type",
        },
    )
    assert allowed.headers.get("access-control-allow-origin") == FRONTEND_URL

    blocked = client.options(
        "/api/auth/login",
        headers={
            "Origin": "https://not-the-frontend.example",
            "Access-Control-Request-Method": "POST",
        },
    )
    assert blocked.headers.get("access-control-allow-origin") is None


def test_order_events_require_authentication(client: TestClient) -> None:
    """Requires an authenticated user before opening the status stream."""
    response = client.get("/api/orders/events")
    assert response.status_code == 401
