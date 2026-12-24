"""
Provides the shared application client for backend tests.
Where it fits       : backend test suite.
Used by             : pytest fixtures and route tests.
Key rules           : each test session uses the real PostgreSQL-backed app.
"""

import os
from collections.abc import Iterator

import pytest
from fastapi.testclient import TestClient

os.environ.setdefault(
    "DATABASE_URL",
    "postgresql+asyncpg://twiggy_genie:local_development_only@127.0.0.1:5433/twiggy_genie",
)
os.environ.setdefault("GROQ_API_KEY", "test-key")
os.environ.setdefault("TOKEN_SECRET", "test-secret")
os.environ.setdefault("MCP_ALLOWED_HOSTS", "localhost:*,127.0.0.1:*,[::1]:*,testserver.local")


@pytest.fixture(scope="session")
def client() -> Iterator[TestClient]:
    """Starts the app once so its async connection pool stays on one event loop."""
    from backend.main import app

    with TestClient(app) as test_client:
        yield test_client
