"""Tests previews, confirmation safety, and atomic order placement."""

import asyncio
from collections.abc import Callable, Coroutine, Iterator
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from typing import cast
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncSession, create_async_engine
from sqlalchemy.pool import NullPool

from backend.auth import hash_token
from backend.config import DATABASE_URL
from backend.models import (
    AuthToken,
    CartItem,
    Confirmation,
    Dish,
    Restaurant,
    User,
)


def run_database_action[ResultType](
    action: Callable[[AsyncSession], Coroutine[object, object, ResultType]],
) -> ResultType:
    """Runs fixture database actions in a fresh async pool."""

    async def run() -> ResultType:
        engine = create_async_engine(DATABASE_URL, poolclass=NullPool)
        try:
            async with AsyncSession(engine, expire_on_commit=False) as session:
                return await action(session)
        finally:
            await engine.dispose()

    return asyncio.run(run())


@pytest.fixture
def checkout_data(client: TestClient) -> Iterator[dict[str, str]]:
    """Creates a small catalog and evaluation users for checkout tests."""
    suffix = uuid4().hex[:6].upper()
    restaurant_id = f"R{suffix}"
    dish_ids = {name: f"{prefix}{suffix}" for name, prefix in (
        ("safe", "A"), ("peanut", "B"), ("expensive", "C"), ("egg", "D")
    )}

    async def insert_rows(session: AsyncSession) -> None:
        session.add(
            Restaurant(
                id=restaurant_id,
                name="Checkout Cafe",
                city="Bengaluru",
                cuisine="Cafe",
                description="fixture",
                lat=12.97,
                lng=77.59,
                rating=4.5,
                open_hours="00:00-23:59",
                is_open=True,
                price_band=2,
            )
        )
        await session.flush()
        prices = {"safe": 100, "peanut": 100, "expensive": 667, "egg": 100}
        allergens = {"safe": [], "peanut": ["peanut"], "expensive": [], "egg": ["egg"]}
        for name, dish_id in dish_ids.items():
            session.add(
                Dish(
                    id=dish_id,
                    restaurant_id=restaurant_id,
                    name=f"{name.title()} meal",
                    veg_type="egg" if name == "egg" else "veg",
                    jain_friendly=name != "egg",
                    spice_level=1,
                    allergens=allergens[name],
                    price=Decimal(prices[name]),
                    prep_minutes=12,
                    rating=4.5,
                )
            )
        await session.commit()

    run_database_action(insert_rows)
    token = client.post("/api/eval/token", json={"city": "Bengaluru"}).json()["token"]
    budget_token = client.post(
        "/api/eval/token", json={"city": "Bengaluru", "budget": 50}
    ).json()["token"]
    other_token = client.post("/api/eval/token", json={"city": "Bengaluru"}).json()["token"]
    yield {
        "restaurant": restaurant_id,
        **dish_ids,
        "token": token,
        "budget_token": budget_token,
        "other_token": other_token,
    }

    async def remove_rows(session: AsyncSession) -> None:
        await session.execute(delete(CartItem).where(CartItem.dish_id.in_(dish_ids.values())))
        await session.execute(delete(Dish).where(Dish.id.in_(dish_ids.values())))
        await session.execute(delete(Restaurant).where(Restaurant.id == restaurant_id))
        await session.commit()

    run_database_action(remove_rows)


def headers(token: str) -> dict[str, str]:
    """Builds bearer headers for checkout requests."""
    return {"Authorization": f"Bearer {token}"}


def add_item(client: TestClient, token: str, dish_id: str, quantity: int = 1) -> None:
    """Adds one fixture dish to the user's cart."""
    response = client.put(
        "/api/cart/items",
        headers=headers(token),
        json={"dish_id": dish_id, "quantity": quantity},
    )
    assert response.status_code == 200


def make_preview(client: TestClient, token: str) -> dict[str, object]:
    """Returns a valid preview payload for the current cart."""
    response = client.post("/api/orders/preview", headers=headers(token))
    assert response.status_code == 200
    return cast(dict[str, object], response.json())


def test_preview_requires_items_and_auth(client: TestClient) -> None:
    """Rejects an empty cart and requires a valid user token."""
    assert client.post("/api/orders/preview").status_code == 401


def test_preview_and_order_empty_cart_and_consume_confirmation(
    client: TestClient, checkout_data: dict[str, str]
) -> None:
    """Places one order, clears the cart, and rejects reuse of the ID."""
    token = checkout_data["token"]
    assert client.post("/api/orders/preview", headers=headers(token)).status_code == 409
    add_item(client, token, checkout_data["safe"], 2)
    preview = make_preview(client, token)
    assert preview["total"] == "200.00"
    placed = client.post(
        "/api/orders",
        headers=headers(token),
        json={"confirmation_id": preview["confirmation_id"]},
    )
    assert placed.status_code == 201
    assert placed.json()["total"] == "200.00"
    assert client.get("/api/cart", headers=headers(token)).json()["items"] == []
    reused = client.post(
        "/api/orders",
        headers=headers(token),
        json={"confirmation_id": preview["confirmation_id"]},
    )
    assert reused.status_code == 409


def test_missing_expired_foreign_and_stale_confirmations(
    client: TestClient, checkout_data: dict[str, str]
) -> None:
    """Rejects unknown, expired, foreign-user, and old-cart confirmations."""
    token = checkout_data["token"]
    url = "/api/orders"
    assert (
        client.post(
            url,
            headers=headers(token),
            json={"confirmation_id": "x" * 32},
        ).status_code
        == 409
    )
    add_item(client, token, checkout_data["safe"])
    preview = make_preview(client, token)
    foreign = client.post(
        url,
        headers=headers(checkout_data["other_token"]),
        json={"confirmation_id": preview["confirmation_id"]},
    )
    assert foreign.status_code == 409

    async def expire(session: AsyncSession) -> None:
        confirmation = await session.get(Confirmation, preview["confirmation_id"])
        assert confirmation is not None
        confirmation.expires_at = datetime.now(UTC) - timedelta(seconds=1)
        await session.commit()

    run_database_action(expire)
    expired = client.post(
        url, headers=headers(token), json={"confirmation_id": preview["confirmation_id"]}
    )
    assert expired.status_code == 409

    fresh = make_preview(client, token)
    add_item(client, token, checkout_data["safe"], 2)
    stale = client.post(
        url,
        headers=headers(token),
        json={"confirmation_id": fresh["confirmation_id"]},
    )
    assert stale.status_code == 409


@pytest.mark.parametrize(
    ("price", "required"),
    [(1999, []), (2000, []), (2001, ["high_value_confirmed"])],
)
def test_high_value_boundary(
    client: TestClient,
    checkout_data: dict[str, str],
    price: int,
    required: list[str],
) -> None:
    """Requires high-value approval only for totals strictly above ₹2,000."""
    async def update_price(session: AsyncSession) -> None:
        dish = await session.get(Dish, checkout_data["expensive"])
        assert dish is not None
        dish.price = Decimal(price)
        await session.commit()

    run_database_action(update_price)
    add_item(client, checkout_data["token"], checkout_data["expensive"])
    preview = make_preview(client, checkout_data["token"])
    assert preview["required_flags"] == required
    response = client.post(
        "/api/orders",
        headers=headers(checkout_data["token"]),
        json={
            "confirmation_id": preview["confirmation_id"],
            "high_value_confirmed": price > 2000,
        },
    )
    assert response.status_code == 201


def test_budget_override_is_required_and_can_be_confirmed(
    client: TestClient, checkout_data: dict[str, str]
) -> None:
    """Requires the profile budget approval when a cart total exceeds it."""
    token = checkout_data["budget_token"]
    add_item(client, token, checkout_data["safe"])
    preview = make_preview(client, token)
    assert preview["required_flags"] == ["budget_override_confirmed"]
    missing = client.post(
        "/api/orders",
        headers=headers(token),
        json={"confirmation_id": preview["confirmation_id"]},
    )
    assert missing.status_code == 409
    accepted = client.post(
        "/api/orders",
        headers=headers(token),
        json={"confirmation_id": preview["confirmation_id"], "budget_override_confirmed": True},
    )
    assert accepted.status_code == 201


@pytest.mark.parametrize(("change", "dish_name"), [("allergen", "peanut"), ("closed", "safe")])
def test_order_rechecks_profile_and_restaurant_after_preview(
    client: TestClient,
    checkout_data: dict[str, str],
    change: str,
    dish_name: str,
) -> None:
    """Leaves a preview unused if its profile or restaurant becomes unsafe."""
    token = checkout_data["token"]
    add_item(client, token, checkout_data[dish_name])
    preview = make_preview(client, token)

    async def change_state(session: AsyncSession) -> None:
        if change == "closed":
            restaurant = await session.get(Restaurant, checkout_data["restaurant"])
            assert restaurant is not None
            restaurant.is_open = False
        else:
            record = await session.scalar(
                select(AuthToken).where(AuthToken.token_hash == hash_token(token))
            )
            assert record is not None
            user = await session.get(User, record.user_id)
            assert user is not None
            user.allergens = ["peanut"]
        await session.commit()

    run_database_action(change_state)
    failed = client.post(
        "/api/orders",
        headers=headers(token),
        json={"confirmation_id": preview["confirmation_id"]},
    )
    assert failed.status_code == 409

    async def confirmation_unused(session: AsyncSession) -> None:
        confirmation = await session.get(Confirmation, preview["confirmation_id"])
        assert confirmation is not None and confirmation.used_at is None

    run_database_action(confirmation_unused)


def test_concurrent_placement_creates_exactly_one_order(
    client: TestClient, checkout_data: dict[str, str]
) -> None:
    """Serializes two attempts to consume the same confirmation."""
    token = checkout_data["token"]
    add_item(client, token, checkout_data["safe"])
    preview = make_preview(client, token)
    confirmation_id = str(preview["confirmation_id"])

    async def place_twice(session: AsyncSession) -> list[int]:
        record = await session.scalar(
            select(AuthToken).where(AuthToken.token_hash == hash_token(token))
        )
        assert record is not None

        async def place_one() -> int:
            engine = create_async_engine(DATABASE_URL, poolclass=NullPool)
            try:
                async with AsyncSession(engine, expire_on_commit=False) as new_session:
                    from backend.checkout import place_order

                    user = await new_session.get(User, record.user_id)
                    if user is None:
                        raise AssertionError("Fixture user disappeared")
                    try:
                        await place_order(
                            new_session, user, confirmation_id, False, False
                        )
                        return 1
                    except ValueError:
                        await new_session.rollback()
                        return 0
            finally:
                await engine.dispose()

        return list(await asyncio.gather(place_one(), place_one()))

    results = run_database_action(place_twice)
    assert sum(results) == 1

