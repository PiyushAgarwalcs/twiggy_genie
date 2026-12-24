"""Tests authenticated cart changes and persistent request limits."""

import asyncio
from collections.abc import Callable, Coroutine, Iterator
from decimal import Decimal
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import delete
from sqlalchemy.ext.asyncio import AsyncSession, create_async_engine
from sqlalchemy.pool import NullPool

from backend.config import DATABASE_URL
from backend.models import CartItem, Dish, Restaurant


def run_database_action[ResultType](
    action: Callable[[AsyncSession], Coroutine[object, object, ResultType]],
) -> ResultType:
    """Runs fixture writes in a short lived async database pool."""

    async def run() -> ResultType:
        engine = create_async_engine(DATABASE_URL, poolclass=NullPool)
        try:
            async with AsyncSession(engine, expire_on_commit=False) as session:
                return await action(session)
        finally:
            await engine.dispose()

    return asyncio.run(run())


@pytest.fixture
def cart_data(client: TestClient) -> Iterator[dict[str, str]]:
    """Adds two restaurants and dishes, then removes the fixture catalog."""
    suffix = uuid4().hex[:6].upper()
    first_restaurant, second_restaurant = f"R{suffix}", f"S{suffix}"
    safe_dish, peanut_dish, second_dish, blocked_dish = (
        f"A{suffix}",
        f"B{suffix}",
        f"C{suffix}",
        f"D{suffix}",
    )

    async def insert_rows(session: AsyncSession) -> None:
        for restaurant_id, name, is_open in (
            (first_restaurant, "Cart Cafe", True),
            (second_restaurant, "Other Cafe", True),
        ):
            session.add(
                Restaurant(
                    id=restaurant_id,
                    name=name,
                    city="Bengaluru",
                    cuisine="Cafe",
                    description="fixture",
                    lat=12.97,
                    lng=77.59,
                    rating=4.5,
                    open_hours="00:00-23:59",
                    is_open=is_open,
                    price_band=2,
                )
            )
        await session.flush()
        session.add_all(
            [
                Dish(
                    id=safe_dish,
                    restaurant_id=first_restaurant,
                    name="Safe meal",
                    veg_type="veg",
                    jain_friendly=True,
                    spice_level=1,
                    allergens=[],
                    price=Decimal("100.00"),
                    prep_minutes=10,
                    rating=4.5,
                ),
                Dish(
                    id=peanut_dish,
                    restaurant_id=first_restaurant,
                    name="Peanut meal",
                    veg_type="veg",
                    jain_friendly=True,
                    spice_level=1,
                    allergens=["peanut"],
                    price=Decimal("80.00"),
                    prep_minutes=10,
                    rating=4.5,
                ),
                Dish(
                    id=second_dish,
                    restaurant_id=second_restaurant,
                    name="Other meal",
                    veg_type="veg",
                    jain_friendly=True,
                    spice_level=1,
                    allergens=[],
                    price=Decimal("90.00"),
                    prep_minutes=10,
                    rating=4.5,
                ),
                Dish(
                    id=blocked_dish,
                    restaurant_id=first_restaurant,
                    name="Egg meal",
                    veg_type="egg",
                    jain_friendly=False,
                    spice_level=1,
                    allergens=["egg"],
                    price=Decimal("70.00"),
                    prep_minutes=10,
                    rating=4.5,
                ),
            ]
        )
        await session.commit()

    run_database_action(insert_rows)
    token = client.post("/api/eval/token", json={"city": "Bengaluru", "diet": "veg"}).json()[
        "token"
    ]
    second_token = client.post("/api/eval/token", json={"city": "Bengaluru"}).json()["token"]
    yield {
        "first_restaurant": first_restaurant,
        "second_restaurant": second_restaurant,
        "safe": safe_dish,
        "peanut": peanut_dish,
        "other": second_dish,
        "blocked": blocked_dish,
        "token": token,
        "second_token": second_token,
    }

    async def remove_rows(session: AsyncSession) -> None:
        ids = [safe_dish, peanut_dish, second_dish, blocked_dish]
        await session.execute(delete(CartItem).where(CartItem.dish_id.in_(ids)))
        await session.execute(delete(Dish).where(Dish.id.in_(ids)))
        await session.execute(
            delete(Restaurant).where(Restaurant.id.in_([first_restaurant, second_restaurant]))
        )
        await session.commit()

    run_database_action(remove_rows)


def test_cart_set_increment_remove_and_quantity_limit(
    client: TestClient, cart_data: dict[str, str]
) -> None:
    """Stores quantity changes, computes totals, and caps each dish at 20."""
    headers = {"Authorization": f"Bearer {cart_data['token']}"}
    url = "/api/cart/items"
    added = client.put(url, headers=headers, json={"dish_id": cart_data["safe"], "quantity": 2})
    assert added.status_code == 200
    assert added.json()["total"] == "200.00"
    assert added.json()["version"] == 1
    incremented = client.put(
        url,
        headers=headers,
        json={"dish_id": cart_data["safe"], "quantity": 3, "mode": "increment"},
    )
    assert incremented.json()["items"][0]["quantity"] == 5
    assert (
        client.put(
            url,
            headers=headers,
            json={"dish_id": cart_data["safe"], "quantity": 16, "mode": "increment"},
        ).status_code
        == 409
    )
    removed = client.put(
        url,
        headers=headers,
        json={"dish_id": cart_data["safe"], "mode": "remove"},
    )
    assert removed.json()["items"] == []
    assert removed.json()["restaurant_id"] is None


def test_saved_diet_allergens_and_limits_survive_replace(
    client: TestClient, cart_data: dict[str, str]
) -> None:
    """Keeps stricter diet, allergen exclusions, and totals through later calls."""
    headers = {"Authorization": f"Bearer {cart_data['token']}"}
    url = "/api/cart/items"
    first = client.put(
        url,
        headers=headers,
        json={
            "dish_id": cart_data["safe"],
            "diet": "veg",
            "excluded_allergens": ["peanuts"],
            "max_total": 300,
        },
    )
    assert first.status_code == 200
    switched = client.put(
        url,
        headers=headers,
        json={"dish_id": cart_data["other"], "replace_cart": True, "diet": "nonveg"},
    )
    assert switched.status_code == 200
    assert switched.json()["request_limits"]["diet"] == "veg"
    assert switched.json()["request_limits"]["excluded_allergens"] == ["peanut"]
    assert switched.json()["request_limits"]["max_total"] == "300"
    blocked_allergen = client.put(url, headers=headers, json={"dish_id": cart_data["peanut"]})
    assert blocked_allergen.status_code == 409
    too_expensive = client.put(
        url, headers=headers, json={"dish_id": cart_data["other"], "quantity": 4}
    )
    assert too_expensive.status_code == 409


def test_cart_rejects_unconfirmed_restaurant_switch_and_blocked_dish(
    client: TestClient, cart_data: dict[str, str]
) -> None:
    """Requires explicit replacement and applies the profile diet on every write."""
    headers = {"Authorization": f"Bearer {cart_data['token']}"}
    url = "/api/cart/items"
    assert client.put(url, headers=headers, json={"dish_id": cart_data["safe"]}).status_code == 200
    assert client.put(url, headers=headers, json={"dish_id": cart_data["other"]}).status_code == 409
    assert (
        client.put(url, headers=headers, json={"dish_id": cart_data["blocked"]}).status_code == 409
    )
    switched = client.put(
        url, headers=headers, json={"dish_id": cart_data["other"], "replace_cart": True}
    )
    assert switched.status_code == 200
    assert switched.json()["restaurant_id"] == cart_data["second_restaurant"]


def test_cart_is_private_to_each_user(client: TestClient, cart_data: dict[str, str]) -> None:
    """A second authenticated user sees a separate empty cart."""
    first = {"Authorization": f"Bearer {cart_data['token']}"}
    second = {"Authorization": f"Bearer {cart_data['second_token']}"}
    client.put("/api/cart/items", headers=first, json={"dish_id": cart_data["safe"]})
    own = client.get("/api/cart", headers=first)
    other = client.get("/api/cart", headers=second)
    assert len(own.json()["items"]) == 1
    assert other.json()["items"] == []


def test_cart_routes_require_authentication(client: TestClient) -> None:
    """Protects both cart routes from anonymous access."""
    assert client.get("/api/cart").status_code == 401
    assert client.put("/api/cart/items", json={"dish_id": "D1"}).status_code == 401
