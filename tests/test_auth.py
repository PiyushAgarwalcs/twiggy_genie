"""
Tests auth routes, token permissions, profile values, and cleanup.
Where it fits       : backend test suite.
Used by             : pytest.
Key rules           : invalid identities fail and token kinds limit route access.
"""

import asyncio
from collections.abc import Callable, Coroutine
from datetime import UTC, datetime, timedelta
from typing import cast
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient
from limits import parse
from sqlalchemy import update
from sqlalchemy.ext.asyncio import AsyncSession, create_async_engine
from sqlalchemy.pool import NullPool

from backend import auth, routes
from backend.auth import delete_expired_tokens, delete_old_eval_users, hash_token
from backend.config import DATABASE_URL
from backend.models import AuthToken, User

PASSWORD = "correct-horse-battery"


def create_account(client: TestClient) -> dict[str, str]:
    """Creates an account with a unique email and returns its token response."""
    response = client.post(
        "/api/auth/signup",
        json={"email": f"{uuid4()}@example.test", "password": PASSWORD},
    )
    assert response.status_code == 201
    return cast(dict[str, str], response.json())


def bearer(token: str) -> dict[str, str]:
    """Builds an authorization header for a bearer token."""
    return {"Authorization": f"Bearer {token}"}


def test_token_kind_route_policy_matches_the_access_table() -> None:
    """Keeps web, eval, MCP, and Genie token access in the auth policy."""
    assert auth.TOKEN_ACCESS == {
        "rest": frozenset({"web", "eval"}),
        "profile_update": frozenset({"web"}),
        "mcp_token_create": frozenset({"web"}),
        "mcp": frozenset({"eval", "mcp", "genie"}),
    }


def run_database_action[ResultType](
    action: Callable[[AsyncSession], Coroutine[object, object, ResultType]],
) -> ResultType:
    """Runs a database mutation in a separate short-lived async pool."""

    async def run() -> ResultType:
        engine = create_async_engine(DATABASE_URL, poolclass=NullPool)
        try:
            async with AsyncSession(engine, expire_on_commit=False) as session:
                return await action(session)
        finally:
            await engine.dispose()

    return asyncio.run(run())


@pytest.mark.parametrize("diet", ["veg", "eggetarian", "nonveg", "jain"])
def test_eval_token_accepts_each_diet(client: TestClient, diet: str) -> None:
    """Creates evaluation profiles for every supported diet."""
    response = client.post(
        "/api/eval/token",
        json={"diet": diet, "city": "Bengaluru", "allergens": ["peanuts"]},
    )
    assert response.status_code == 201
    assert response.json()["kind"] == "eval"
    profile = client.get("/api/users/me", headers=bearer(response.json()["token"])).json()
    assert profile == {
        "id": profile["id"],
        "email": profile["email"],
        "address": None,
        "city": "Bengaluru",
        "lat": None,
        "lng": None,
        "diet": diet,
        "allergens": ["peanut"],
        "budget": None,
    }


def test_options_match_supported_profile_values(client: TestClient) -> None:
    """Returns all supported diets, allergens, and dataset cities."""
    result = client.get("/api/options")
    assert result.status_code == 200
    assert result.json() == {
        "diets": ["veg", "eggetarian", "nonveg", "jain"],
        "allergens": ["dairy", "egg", "gluten", "peanut", "shellfish", "soy", "tree_nut"],
        "cities": ["Bengaluru", "Mumbai", "Delhi", "Hyderabad", "Chennai", "Pune"],
    }


def test_bad_login_uses_the_same_error_for_unknown_user_and_password(client: TestClient) -> None:
    """Does not reveal whether an email address belongs to an account."""
    unknown = client.post(
        "/api/auth/login", json={"email": "missing@example.test", "password": PASSWORD}
    )
    account = create_account(client)
    wrong_password = client.post(
        "/api/auth/login",
        json={
            "email": client.get("/api/users/me", headers=bearer(account["token"])).json()["email"],
            "password": "wrong-password",
        },
    )
    assert unknown.status_code == wrong_password.status_code == 401
    assert unknown.json() == wrong_password.json()


def test_signup_login_and_profile_round_trip(client: TestClient) -> None:
    """Authenticates a user and saves normalized profile values."""
    account = create_account(client)
    profile = client.patch(
        "/api/users/me",
        headers=bearer(account["token"]),
        json={
            "address": "10 Example Road",
            "city": "Pune",
            "diet": "veg",
            "allergens": ["tree nuts", "peanuts"],
            "budget": 550,
        },
    )
    assert profile.status_code == 200
    assert profile.json()["allergens"] == ["tree_nut", "peanut"]
    login = client.post(
        "/api/auth/login", json={"email": profile.json()["email"], "password": PASSWORD}
    )
    assert login.status_code == 200
    logged_in_profile = client.get("/api/users/me", headers=bearer(login.json()["token"]))
    assert logged_in_profile.json() == profile.json()


@pytest.mark.parametrize(
    ("route", "method", "expected"),
    [
        ("/api/users/me", "get", 200),
        ("/api/users/me", "patch", 200),
        ("/api/auth/tokens", "post", 201),
    ],
)
def test_web_token_permissions(
    client: TestClient, route: str, method: str, expected: int
) -> None:
    """Allows a web token to use every authentication route."""
    account = create_account(client)
    result = client.request(
        method,
        route,
        headers=bearer(account["token"]),
        json={"diet": "veg"} if method == "patch" else None,
    )
    assert result.status_code == expected


@pytest.mark.parametrize("kind", ["eval", "mcp", "genie"])
def test_non_web_token_permissions(client: TestClient, kind: str) -> None:
    """Applies the web-only profile update and token minting restrictions."""
    if kind == "eval":
        token = client.post("/api/eval/token", json={"city": "Delhi"}).json()["token"]
        profile_status = 200
    else:
        account = create_account(client)
        if kind == "mcp":
            token = client.post("/api/auth/tokens", headers=bearer(account["token"])).json()[
                "token"
            ]
        else:
            token = ""
            eval_token = client.post("/api/eval/token", json={"city": "Delhi"}).json()["token"]
            account_user = client.get("/api/users/me", headers=bearer(eval_token)).json()

            async def issue_genie(session: AsyncSession) -> str:
                user_id = cast(int, account_user["id"])
                token_value = (await auth.issue_token(session, user_id, "genie"))[0]
                await session.commit()
                return token_value

            token = run_database_action(issue_genie)
        profile_status = 403
    headers = bearer(token)
    assert client.get("/api/users/me", headers=headers).status_code == profile_status
    assert client.patch("/api/users/me", headers=headers, json={"diet": "veg"}).status_code == 403
    assert client.post("/api/auth/tokens", headers=headers).status_code == 403


def test_eval_tokens_are_fresh_and_expire_after_24_hours(client: TestClient) -> None:
    """Issues a separate evaluation user with a one-day token lifetime."""
    first = client.post("/api/eval/token", json={"diet": "jain", "city": "Mumbai"}).json()
    second = client.post("/api/eval/token", json={"diet": "jain", "city": "Mumbai"}).json()
    first_profile = client.get("/api/users/me", headers=bearer(first["token"])).json()
    second_profile = client.get("/api/users/me", headers=bearer(second["token"])).json()
    expiry = datetime.fromisoformat(first["expires_at"])
    assert first["kind"] == "eval"
    assert first_profile["id"] != second_profile["id"]
    remaining = expiry - datetime.now(UTC)
    assert timedelta(hours=23, minutes=59) < remaining < timedelta(hours=24, seconds=2)


def test_bad_and_expired_tokens_are_rejected(client: TestClient) -> None:
    """Rejects arbitrary tokens and valid tokens after their expiry."""
    account = create_account(client)
    assert client.get("/api/users/me", headers=bearer("not-a-token")).status_code == 401

    async def expire(session: AsyncSession) -> None:
        await session.execute(
            update(AuthToken)
            .where(AuthToken.token_hash == hash_token(account["token"]))
            .values(expires_at=datetime.now(UTC) - timedelta(seconds=1))
        )
        await session.commit()

    run_database_action(expire)
    assert client.get("/api/users/me", headers=bearer(account["token"])).status_code == 401
    assert run_database_action(delete_expired_tokens) >= 1


def test_old_eval_users_are_deleted_but_recent_users_remain(client: TestClient) -> None:
    """Removes evaluation users older than seven days without touching new ones."""
    old = client.post("/api/eval/token", json={"city": "Chennai"}).json()
    recent = client.post("/api/eval/token", json={"city": "Chennai"}).json()
    old_user_id = client.get("/api/users/me", headers=bearer(old["token"])).json()["id"]

    async def age_user(session: AsyncSession) -> None:
        await session.execute(
            update(User)
            .where(User.id == old_user_id)
            .values(created_at=datetime.now(UTC) - timedelta(days=8))
        )
        await session.commit()

    run_database_action(age_user)
    assert run_database_action(delete_old_eval_users) == 1
    assert client.get("/api/users/me", headers=bearer(old["token"])).status_code == 401
    assert client.get("/api/users/me", headers=bearer(recent["token"])).status_code == 200


def test_eval_profile_is_read_only_and_user_identity_is_isolated(client: TestClient) -> None:
    """Keeps eval profiles read-only and derives each identity from its token."""
    first = client.post("/api/eval/token", json={"city": "Pune", "diet": "veg"}).json()
    second = client.post("/api/eval/token", json={"city": "Delhi", "diet": "jain"}).json()
    first_headers = bearer(first["token"])
    second_headers = bearer(second["token"])
    first_profile = client.get("/api/users/me", headers=first_headers).json()
    second_profile = client.get("/api/users/me", headers=second_headers).json()
    assert first_profile["id"] != second_profile["id"]
    assert first_profile["city"] == "Pune"
    assert second_profile["city"] == "Delhi"
    profile_update = client.patch(
        "/api/users/me", headers=first_headers, json={"city": "Mumbai"}
    )
    assert profile_update.status_code == 403


@pytest.mark.parametrize("route_name", ["signup", "login", "eval"])
def test_auth_routes_apply_per_ip_rate_limits(
    client: TestClient, monkeypatch: pytest.MonkeyPatch, route_name: str
) -> None:
    """Refuses another auth request after the configured IP limit is reached."""
    auth.RATE_STORAGE.reset()
    if route_name == "eval":
        monkeypatch.setattr(routes, "EVAL_RATE", parse("1 per minute"))
        endpoint = "/api/eval/token"
        request_body = {"city": "Delhi"}
        expected_status = 201
    elif route_name == "login":
        account = create_account(client)
        email = client.get("/api/users/me", headers=bearer(account["token"])).json()["email"]
        monkeypatch.setattr(routes, "AUTH_RATE", parse("1 per minute"))
        endpoint = "/api/auth/login"
        request_body = {"email": email, "password": PASSWORD}
        expected_status = 200
    else:
        monkeypatch.setattr(routes, "AUTH_RATE", parse("1 per minute"))
        endpoint = "/api/auth/signup"
        request_body = {"email": f"{uuid4()}@example.test", "password": PASSWORD}
        expected_status = 201
    first = client.post(endpoint, json=request_body)
    second = client.post(endpoint, json=request_body)
    assert first.status_code == expected_status
    assert second.status_code == 429


def test_eval_token_rejects_unknown_allergens_and_cities(client: TestClient) -> None:
    """Rejects profile values outside the options shown by the API."""
    bad_allergen = client.post(
        "/api/eval/token", json={"city": "Delhi", "allergens": ["made-up"]}
    )
    bad_city = client.post("/api/eval/token", json={"city": "Somewhere"})
    assert bad_allergen.status_code == 422
    assert bad_city.status_code == 422
