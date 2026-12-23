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

from backend.main import app


def test_health_returns_ok() -> None:
    """Checks that the process health endpoint responds successfully."""
    with TestClient(app) as client:
        response = client.get("/health")
    assert response.status_code == 200
    assert response.json() == {"status": "ok"}


def test_ready_checks_database() -> None:
    """Checks that readiness attempts a database connection."""
    with TestClient(app) as client:
        response = client.get("/ready")
    assert response.status_code == 200
