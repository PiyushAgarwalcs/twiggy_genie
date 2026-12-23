"""Tests order ownership, cancellation, status simulation, and idle behavior."""

import asyncio
from collections.abc import Callable, Coroutine, Iterator
from decimal import Decimal
from typing import cast
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncSession, create_async_engine
from sqlalchemy.pool import NullPool

from backend import orders
from backend.auth import hash_token
from backend.config import DATABASE_URL
from backend.models import AuthToken, Dish, Order, Restaurant, User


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
def order_data(client: TestClient) -> Iterator[dict[str, str]]:
    """Creates a small orderable catalog and isolated test users."""
    suffix = uuid4().hex[:6].upper()
    restaurant_id, dish_id = f"R{suffix}", f"D{suffix}"

    async def insert_rows(session: AsyncSession) -> None:
        session.add(
            Restaurant(
                id=restaurant_id,
                name="Order Cafe",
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
        session.add(
            Dish(
                id=dish_id,
                restaurant_id=restaurant_id,
                name="Order meal",
                veg_type="veg",
                jain_friendly=True,
                spice_level=2,
                allergens=[],
                price=Decimal("120.00"),
                prep_minutes=12,
                rating=4.5,
            )
        )
        await session.commit()

    run_database_action(insert_rows)
    token = client.post("/api/eval/token", json={"city": "Bengaluru"}).json()["token"]
    other_token = client.post("/api/eval/token", json={"city": "Bengaluru"}).json()["token"]
    yield {
        "restaurant": restaurant_id,
        "dish": dish_id,
        "token": token,
        "other_token": other_token,
    }

    async def remove_rows(session: AsyncSession) -> None:
        await session.execute(delete(Dish).where(Dish.id == dish_id))
        await session.execute(delete(Restaurant).where(Restaurant.id == restaurant_id))
        await session.commit()

    run_database_action(remove_rows)


def auth(token: str) -> dict[str, str]:
    """Builds a bearer header for a test user."""
    return {"Authorization": f"Bearer {token}"}


def create_order(client: TestClient, data: dict[str, str]) -> dict[str, object]:
    """Adds a dish and places it through the real REST checkout routes."""
    token = data["token"]
    add_response = client.put(
        "/api/cart/items",
        headers=auth(token),
        json={"dish_id": data["dish"]},
    )
    assert add_response.status_code == 200
    preview = client.post("/api/orders/preview", headers=auth(token)).json()
    response = client.post(
        "/api/orders",
        headers=auth(token),
        json={"confirmation_id": preview["confirmation_id"]},
    )
    assert response.status_code == 201
    return cast(dict[str, object], response.json())


def test_list_detail_and_owner_access(client: TestClient, order_data: dict[str, str]) -> None:
    """Lists recent orders while hiding another user's order details."""
    placed = create_order(client, order_data)
    own = auth(order_data["token"])
    other = auth(order_data["other_token"])
    assert client.get("/api/orders", headers=own).json()[0]["id"] == placed["id"]
    assert client.get(f"/api/orders/{placed['id']}", headers=own).status_code == 200
    assert client.get(f"/api/orders/{placed['id']}", headers=other).status_code == 404


def test_cancel_stops_order_and_late_cancel_fails(
    client: TestClient, order_data: dict[str, str]
) -> None:
    """Cancels an early order and refuses cancellation after preparation starts."""
    token = order_data["token"]
    placed = create_order(client, order_data)
    cancelled = client.post(f"/api/orders/{placed['id']}/cancel", headers=auth(token))
    assert cancelled.status_code == 200
    assert cancelled.json()["status"] == "CANCELLED"

    second = create_order(client, order_data)
    order_id = cast(int, second["id"])

    async def prepare_order(session: AsyncSession) -> None:
        order = await session.get(Order, order_id)
        assert order is not None
        order.status = "PREPARING"
        await session.commit()

    run_database_action(prepare_order)
    late = client.post(f"/api/orders/{order_id}/cancel", headers=auth(token))
    assert late.status_code == 409


def test_cancelled_order_never_advances(client: TestClient, order_data: dict[str, str]) -> None:
    """Keeps a cancelled order terminal when the simulator runs later."""
    placed = create_order(client, order_data)
    token = order_data["token"]
    assert client.post(
        f"/api/orders/{placed['id']}/cancel", headers=auth(token)
    ).json()["status"] == "CANCELLED"

    async def advance(session: AsyncSession) -> None:
        await orders.advance_active_orders(session)

    run_database_action(advance)
    detail = client.get(f"/api/orders/{placed['id']}", headers=auth(token))
    assert detail.json()["status"] == "CANCELLED"


def test_cancel_racing_simulator_never_resurrects_cancelled_order(
    client: TestClient, order_data: dict[str, str]
) -> None:
    """Races a cancellation and state update, then verifies terminal cancellation."""
    placed = create_order(client, order_data)
    order_id = cast(int, placed["id"])
    token = order_data["token"]

    async def race(session: AsyncSession) -> str:
        token_record = await session.scalar(
            select(AuthToken).where(AuthToken.token_hash == hash_token(token))
        )
        assert token_record is not None
        user_id = token_record.user_id

        async def advance() -> None:
            engine = create_async_engine(DATABASE_URL, poolclass=NullPool)
            try:
                async with AsyncSession(engine, expire_on_commit=False) as other_session:
                    await orders.advance_active_orders(other_session)
            finally:
                await engine.dispose()

        async def cancel() -> None:
            engine = create_async_engine(DATABASE_URL, poolclass=NullPool)
            try:
                async with AsyncSession(engine, expire_on_commit=False) as other_session:
                    user = await other_session.get(User, user_id)
                    assert user is not None
                    try:
                        await orders.cancel_order(other_session, user, order_id)
                    except ValueError:
                        await other_session.rollback()
            finally:
                await engine.dispose()

        await asyncio.gather(advance(), cancel())
        order = await session.get(Order, order_id)
        assert order is not None
        return order.status

    final_status = run_database_action(race)
    if final_status == "CANCELLED":
        async def advance_again(session: AsyncSession) -> None:
            await orders.advance_active_orders(session)

        run_database_action(advance_again)
        detail = client.get(f"/api/orders/{order_id}", headers=auth(token))
        assert detail.json()["status"] == "CANCELLED"


def test_simulator_advances_through_the_statuses(
    client: TestClient, order_data: dict[str, str]
) -> None:
    """Moves an active order one legal lifecycle state per simulator tick."""
    placed = create_order(client, order_data)
    order_id = cast(int, placed["id"])

    async def advance_all(session: AsyncSession) -> list[str]:
        states: list[str] = []
        for index in range(4):
            has_more = await orders.advance_active_orders(session)
            assert has_more is (index < 3)
            order = await session.get(Order, order_id)
            assert order is not None
            states.append(order.status)
        return states

    states = run_database_action(advance_all)
    assert states == ["ACCEPTED", "PREPARING", "OUT_FOR_DELIVERY", "DELIVERED"]


@pytest.mark.asyncio
async def test_idle_simulator_does_not_repeat_database_queries(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Queries once after a wake and then sleeps while the system is idle."""
    calls = 0

    class FakeSession:
        async def scalar(self, statement: object) -> None:
            nonlocal calls
            calls += 1
            return None

    class FakeSessionContext:
        async def __aenter__(self) -> FakeSession:
            return FakeSession()

        async def __aexit__(self, *_: object) -> None:
            return None

    fake_wake = asyncio.Event()
    monkeypatch.setattr(orders, "ORDER_WAKE", fake_wake)
    monkeypatch.setattr(orders, "SessionFactory", FakeSessionContext)
    monkeypatch.setattr(orders, "ORDER_STATUS_INTERVAL_SECONDS", 0.01)
    task = asyncio.create_task(orders.run_order_simulator())
    fake_wake.set()
    try:
        await asyncio.sleep(0.05)
        assert calls == 1
    finally:
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task


@pytest.mark.asyncio
async def test_new_order_wakes_simulator(monkeypatch: pytest.MonkeyPatch) -> None:
    """Runs a database check after a newly placed order wakes the idle loop."""
    scalar_calls = 0
    execute_calls = 0

    class FakeResult:
        def all(self) -> list[object]:
            return []

    class FakeSession:
        async def scalar(self, statement: object) -> int | None:
            nonlocal scalar_calls
            scalar_calls += 1
            return 1

        async def execute(self, statement: object) -> FakeResult:
            nonlocal execute_calls
            execute_calls += 1
            return FakeResult()

        async def commit(self) -> None:
            return None

    class FakeSessionContext:
        async def __aenter__(self) -> FakeSession:
            return FakeSession()

        async def __aexit__(self, *_: object) -> None:
            return None

    event = asyncio.Event()
    monkeypatch.setattr(orders, "ORDER_WAKE", event)
    monkeypatch.setattr(orders, "SessionFactory", FakeSessionContext)
    monkeypatch.setattr(orders, "ORDER_STATUS_INTERVAL_SECONDS", 0.01)
    task = asyncio.create_task(orders.run_order_simulator())
    try:
        await asyncio.sleep(0.02)
        assert scalar_calls == 0
        orders.wake_order_simulator()
        await asyncio.sleep(0.05)
        assert scalar_calls == 1
        assert execute_calls == 1
    finally:
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task
