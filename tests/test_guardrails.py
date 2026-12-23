"""
Tests ordering eligibility rules.
Where it fits       : backend test suite.
Used by             : pytest.
Key rules           : diets, allergens, availability, and ETA are covered.
"""

import asyncio
from collections.abc import Callable, Coroutine, Iterator
from datetime import datetime, timedelta, timezone
from decimal import Decimal
from typing import cast
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import delete
from sqlalchemy.ext.asyncio import AsyncSession, create_async_engine
from sqlalchemy.pool import NullPool

from backend import guardrails
from backend.config import DATABASE_URL
from backend.models import Dish, Restaurant
from backend.schemas import Diet

IST = timezone(timedelta(hours=5, minutes=30), name="IST")


def make_restaurant(
    restaurant_id: str = "RTEST1",
    is_open: bool = True,
    open_hours: str = "00:00-23:59",
    cuisine: str = "Cafe",
) -> Restaurant:
    """Creates an unsaved restaurant for isolated rule tests."""
    return Restaurant(
        id=restaurant_id,
        name="Test Cafe",
        city="Bengaluru",
        cuisine=cuisine,
        description="test description",
        lat=12.97,
        lng=77.59,
        rating=4.5,
        open_hours=open_hours,
        is_open=is_open,
        price_band=2,
    )


def make_dish(
    veg_type: str = "veg",
    jain_friendly: bool = True,
    allergens: list[str] | None = None,
    price: Decimal = Decimal("250.00"),
) -> Dish:
    """Creates an unsaved dish for isolated rule tests."""
    return Dish(
        id="DTEST01",
        restaurant_id="RTEST1",
        name="Test dish",
        veg_type=veg_type,
        jain_friendly=jain_friendly,
        spice_level=2,
        allergens=allergens or [],
        price=price,
        prep_minutes=12,
        rating=4.5,
    )


@pytest.mark.parametrize(
    ("diet", "veg_type", "jain_friendly", "allowed"),
    [
        ("veg", "veg", True, True),
        ("veg", "egg", True, False),
        ("veg", "nonveg", True, False),
        ("eggetarian", "egg", False, True),
        ("eggetarian", "nonveg", True, False),
        ("nonveg", "nonveg", False, True),
        ("jain", "veg", True, True),
        ("jain", "veg", False, False),
        ("jain", "egg", True, False),
    ],
)
def test_diet_rules(
    diet: str,
    veg_type: str,
    jain_friendly: bool,
    allowed: bool,
) -> None:
    """Applies each supported diet to the matching dish types."""
    result, _ = guardrails.check_dish_eligibility(
        make_dish(veg_type, jain_friendly), make_restaurant(), cast(Diet, diet), []
    )
    assert result is allowed


def test_request_diet_cannot_loosen_saved_diet() -> None:
    """Keeps a stricter saved diet when the request asks for a looser one."""
    allowed, reason = guardrails.check_dish_eligibility(
        make_dish("egg"), make_restaurant(), "veg", [], requested_diet="nonveg"
    )
    assert not allowed
    assert reason == "dish does not meet the veg diet"


def test_allergens_normalize_aliases_and_accumulate() -> None:
    """Normalizes aliases and combines saved and requested allergens."""
    dish = make_dish(allergens=["tree_nut"])
    allowed, reason = guardrails.check_dish_eligibility(
        dish,
        make_restaurant(),
        "nonveg",
        ["peanuts"],
        requested_allergens=["tree nuts"],
    )
    assert not allowed
    assert reason == "dish contains excluded allergen: tree_nut"


def test_unknown_allergen_is_rejected() -> None:
    """Refuses an allergen name the app does not support."""
    with pytest.raises(ValueError, match="Unknown allergen"):
        guardrails.check_dish_eligibility(make_dish(), make_restaurant(), "nonveg", ["mystery"])


def test_egg_allergy_blocks_egg_type_even_without_dish_metadata() -> None:
    """Treats every egg-type dish as unsafe for an egg allergy."""
    allowed, reason = guardrails.check_dish_eligibility(
        make_dish("egg", allergens=[]), make_restaurant(), "nonveg", ["egg"]
    )
    assert not allowed
    assert reason == "egg allergy excludes egg dishes"


def test_closed_restaurant_is_blocked_when_hours_check_is_disabled(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Keeps explicit closures in force regardless of the hours setting."""
    monkeypatch.setattr(guardrails, "OPENING_HOURS_CHECK_ENABLED", False)
    allowed, reason = guardrails.check_dish_eligibility(
        make_dish(), make_restaurant(is_open=False), "nonveg", []
    )
    assert not allowed
    assert reason == "restaurant is closed"


def test_overnight_opening_hours_use_ist() -> None:
    """Accepts an overnight window before its close and rejects after it."""
    restaurant = make_restaurant(open_hours="18:00-02:00")
    assert guardrails.opening_hours_allow_order(restaurant, datetime(2026, 1, 1, 1, 59, tzinfo=IST))
    assert not guardrails.opening_hours_allow_order(
        restaurant, datetime(2026, 1, 1, 2, 0, tzinfo=IST)
    )
    assert not guardrails.opening_hours_allow_order(
        restaurant, datetime(2026, 1, 1, 17, 59, tzinfo=IST)
    )


def test_price_limit_is_strict() -> None:
    """Blocks a dish priced above a request limit without adding fees."""
    allowed, reason = guardrails.check_dish_eligibility(
        make_dish(price=Decimal("300.01")),
        make_restaurant(),
        "nonveg",
        [],
        max_price=Decimal("300.00"),
    )
    assert not allowed
    assert reason == "dish exceeds the requested price limit"


def test_eta_uses_city_average_when_coordinates_are_missing() -> None:
    """Labels city-average travel as estimated and adds prep time."""
    estimate = guardrails.estimate_eta(12, 12.97, 77.59, None, None, 12.97, 77.59)
    exact = guardrails.estimate_eta(12, 12.97, 77.59, 12.97, 77.59, 12.97, 77.59)
    assert estimate == (12, True)
    assert exact == (12, False)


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
def catalog_data(client: TestClient) -> Iterator[dict[str, str]]:
    """Adds a tiny catalog fixture and removes it after route tests."""
    suffix = uuid4().hex[:6].upper()
    restaurant_id = f"R{suffix}"
    closed_id = f"C{suffix}"
    chennai_id = f"N{suffix}"
    veg_id = f"V{suffix}"
    egg_id = f"E{suffix}"
    peanut_id = f"P{suffix}"
    closed_dish_id = f"X{suffix}"
    chennai_dish_id = f"A{suffix}"

    async def insert_rows(session: AsyncSession) -> None:
        session.add_all(
            [
                make_restaurant(restaurant_id, cuisine="South Indian"),
                Restaurant(
                    id=closed_id,
                    name="Closed Cafe",
                    city="Bengaluru",
                    cuisine="Italian",
                    description="not returned",
                    lat=12.98,
                    lng=77.60,
                    rating=3.5,
                    open_hours="00:00-23:59",
                    is_open=False,
                    price_band=4,
                ),
                Restaurant(
                    id=chennai_id,
                    name="Chennai Tiffin House",
                    city="Chennai",
                    cuisine="North Indian",
                    description="not returned",
                    lat=13.08,
                    lng=80.27,
                    rating=4.2,
                    open_hours="00:00-23:59",
                    is_open=True,
                    price_band=2,
                ),
            ]
        )
        await session.flush()
        session.add_all(
            [
                Dish(
                    id=veg_id,
                    restaurant_id=restaurant_id,
                    name="Special Veg Dosa",
                    veg_type="veg",
                    jain_friendly=True,
                    spice_level=4,
                    allergens=[],
                    price=Decimal("200.00"),
                    prep_minutes=10,
                    rating=4.9,
                ),
                Dish(
                    id=egg_id,
                    restaurant_id=restaurant_id,
                    name="Special Egg Dosa",
                    veg_type="egg",
                    jain_friendly=False,
                    spice_level=5,
                    allergens=["egg"],
                    price=Decimal("100.00"),
                    prep_minutes=8,
                    rating=4.8,
                ),
                Dish(
                    id=peanut_id,
                    restaurant_id=restaurant_id,
                    name="Special Peanut Curry",
                    veg_type="nonveg",
                    jain_friendly=False,
                    spice_level=2,
                    allergens=["peanut"],
                    price=Decimal("500.00"),
                    prep_minutes=20,
                    rating=4.5,
                ),
                Dish(
                    id=closed_dish_id,
                    restaurant_id=closed_id,
                    name="Closed Cafe Soup",
                    veg_type="veg",
                    jain_friendly=True,
                    spice_level=1,
                    allergens=[],
                    price=Decimal("150.00"),
                    prep_minutes=10,
                    rating=4.0,
                ),
                Dish(
                    id=chennai_dish_id,
                    restaurant_id=chennai_id,
                    name="City Aloo Paratha",
                    veg_type="veg",
                    jain_friendly=True,
                    spice_level=1,
                    allergens=[],
                    price=Decimal("180.00"),
                    prep_minutes=15,
                    rating=4.3,
                ),
            ]
        )
        await session.commit()

    run_database_action(insert_rows)
    token = client.post("/api/eval/token", json={"city": "Bengaluru"}).json()["token"]
    yield {
        "restaurant_id": restaurant_id,
        "closed_id": closed_id,
        "chennai_id": chennai_id,
        "chennai_dish_id": chennai_dish_id,
        "veg_id": veg_id,
        "egg_id": egg_id,
        "peanut_id": peanut_id,
        "token": token,
    }

    async def remove_rows(session: AsyncSession) -> None:
        dish_ids = [veg_id, egg_id, peanut_id, closed_dish_id, chennai_dish_id]
        await session.execute(delete(Dish).where(Dish.id.in_(dish_ids)))
        restaurant_ids = [restaurant_id, closed_id, chennai_id]
        await session.execute(delete(Restaurant).where(Restaurant.id.in_(restaurant_ids)))
        await session.commit()

    run_database_action(remove_rows)


def test_catalog_routes_apply_each_search_filter_and_hide_descriptions(
    client: TestClient,
    catalog_data: dict[str, str],
) -> None:
    """Applies text, cuisine, price, rating, ETA, diet, allergen, and spice filters."""
    headers = {"Authorization": f"Bearer {catalog_data['token']}"}
    base = "/api/restaurants"
    text_result = client.get(f"{base}?text=Special%20Veg%20Dosa", headers=headers).json()
    assert text_result[0]["id"] == catalog_data["restaurant_id"]
    assert client.get(f"{base}?cuisine=South", headers=headers).json()
    assert client.get(f"{base}?price_band=2", headers=headers).json()
    cheap = client.get(f"{base}?max_price=150", headers=headers).json()
    assert all(
        Decimal(dish["price"]) <= Decimal("150")
        for restaurant in cheap
        for dish in restaurant["dishes"]
    )
    rated = client.get(f"{base}?min_rating=4.7", headers=headers).json()
    assert all(restaurant["rating"] >= 4.7 for restaurant in rated)
    assert client.get(f"{base}?max_eta=1", headers=headers).json() == []
    vegetarian = client.get(f"{base}?diet=veg", headers=headers).json()
    assert all(
        dish["veg_type"] == "veg" for restaurant in vegetarian for dish in restaurant["dishes"]
    )
    peanut_free = client.get(f"{base}?excluded_allergens=peanuts", headers=headers).json()
    assert all(
        "peanut" not in dish["allergens"]
        for restaurant in peanut_free
        for dish in restaurant["dishes"]
    )
    spicy = client.get(f"{base}?min_spice=5", headers=headers).json()
    assert all(dish["spice_level"] >= 5 for restaurant in spicy for dish in restaurant["dishes"])
    city_result = client.get(
        f"{base}?city=Chennai&text=City%20Aloo%20Paratha", headers=headers
    ).json()
    assert city_result[0]["id"] == catalog_data["chennai_id"]
    alias_response = client.get(
        f"{base}?city=Bangalore&text=Special%20Veg%20Dosa", headers=headers
    )
    assert alias_response.status_code == 200, alias_response.text
    alias_result = alias_response.json()
    assert alias_result[0]["id"] == catalog_data["restaurant_id"]
    no_city_results = client.get(f"{base}?city=NotARealCity", headers=headers)
    assert no_city_results.status_code == 422
    unavailable = client.get(
        f"{base}?text=Closed%20Cafe%20Soup&include_unavailable=true", headers=headers
    ).json()
    assert unavailable[0]["dishes"][0]["allowed"] is False
    assert unavailable[0]["dishes"][0]["reason"] == "restaurant is closed"
    assert "description" not in client.get(base, headers=headers).text


def test_menu_marks_diet_allergen_and_closed_blocks_without_description(
    client: TestClient,
    catalog_data: dict[str, str],
) -> None:
    """Explains blocked dishes and never returns restaurant descriptions."""
    token = client.post(
        "/api/eval/token",
        json={"city": "Bengaluru", "diet": "nonveg", "allergens": ["peanut"]},
    ).json()["token"]
    headers = {"Authorization": f"Bearer {token}"}
    menu = client.get(f"/api/restaurants/{catalog_data['restaurant_id']}/menu", headers=headers)
    assert menu.status_code == 200
    dishes = {dish["id"]: dish for dish in menu.json()["dishes"]}
    assert dishes[catalog_data["veg_id"]]["allowed"] is True
    assert dishes[catalog_data["peanut_id"]]["reason"] == "dish contains excluded allergen: peanut"
    closed_menu = client.get(f"/api/restaurants/{catalog_data['closed_id']}/menu", headers=headers)
    assert closed_menu.json()["dishes"][0]["reason"] == "restaurant is closed"
    assert "description" not in menu.text


def test_catalog_routes_require_a_rest_token(client: TestClient) -> None:
    """Protects catalog search and menu routes with the REST token policy."""
    assert client.get("/api/restaurants").status_code == 401
    assert client.get("/api/restaurants/missing/menu").status_code == 401
