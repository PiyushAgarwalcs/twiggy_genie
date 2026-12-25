"""
Tracks, cancels, and advances placed orders.
Where it fits       : order lifecycle stage.
Used by             : backend.routes and backend.main.
Key rules           : cancelled orders cannot advance; idle simulator sleeps without queries.
"""

import asyncio
from collections.abc import Callable
from contextlib import AbstractAsyncContextManager
from typing import cast

from sqlalchemy import func, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from backend.catalog import catalog_dish, city_average, restaurant_result
from backend.config import ORDER_STATUS_INTERVAL_SECONDS
from backend.database import SessionFactory
from backend.guardrails import check_dish_eligibility, estimate_eta
from backend.models import Dish, Order, OrderItem, Restaurant, User
from backend.schemas import (
    CatalogDish,
    Diet,
    OrderDetail,
    OrderItemView,
    OrderSummary,
    RestaurantCatalog,
)

ORDER_WAKE = asyncio.Event()
NEXT_STATUS = {
    "PLACED": "ACCEPTED",
    "ACCEPTED": "PREPARING",
    "PREPARING": "OUT_FOR_DELIVERY",
    "OUT_FOR_DELIVERY": "DELIVERED",
}
ACTIVE_STATUSES = tuple(NEXT_STATUS)


def wake_order_simulator() -> None:
    """Wakes the simulator after a newly placed order commits."""
    ORDER_WAKE.set()


async def active_order_exists(session: AsyncSession) -> bool:
    """Returns whether at least one order is waiting for a status update."""
    order_id = await session.scalar(
        select(Order.id).where(Order.status.in_(ACTIVE_STATUSES)).limit(1)
    )
    return order_id is not None


async def advance_active_orders(session: AsyncSession) -> bool:
    """Moves every active order one state forward using conditional updates."""
    records = (
        await session.execute(
            select(Order.id, Order.status).where(Order.status.in_(ACTIVE_STATUSES))
        )
    ).all()
    has_more = False
    for order_id, current_status in records:
        next_status = NEXT_STATUS[current_status]
        changed_id = await session.scalar(
            update(Order)
            .where(Order.id == order_id, Order.status == current_status)
            .values(status=next_status)
            .returning(Order.id)
        )
        if changed_id is not None and next_status != "DELIVERED":
            has_more = True
    await session.commit()
    return has_more


async def run_order_simulator(
    wake_event: asyncio.Event | None = None,
    session_factory: Callable[[], AbstractAsyncContextManager[AsyncSession]] = SessionFactory,
    status_interval_seconds: float = ORDER_STATUS_INTERVAL_SECONDS,
) -> None:
    """Sleeps while idle and advances active orders at the configured interval."""
    simulator_wake = wake_event or ORDER_WAKE
    while True:
        await simulator_wake.wait()
        simulator_wake.clear()
        async with session_factory() as session:
            active = await active_order_exists(session)
        while active:
            await asyncio.sleep(status_interval_seconds)
            async with session_factory() as session:
                active = await advance_active_orders(session)


async def order_eta(
    session: AsyncSession,
    user: User,
    items: list[tuple[OrderItem, Dish, Restaurant]],
) -> int | None:
    """Calculates a current ETA from the saved order lines and catalog prep times."""
    estimates: list[int] = []
    for _, dish, restaurant in items:
        average_latitude, average_longitude = await city_average(session, restaurant.city)
        eta, _ = estimate_eta(
            dish.prep_minutes,
            restaurant.lat,
            restaurant.lng,
            user.lat,
            user.lng,
            average_latitude,
            average_longitude,
        )
        estimates.append(eta)
    return max(estimates, default=None)


async def load_order_items(
    session: AsyncSession,
    order_id: int,
) -> list[tuple[OrderItem, Dish, Restaurant]]:
    """Loads purchased snapshots with catalog coordinates for ETA calculation."""
    statement = (
        select(OrderItem, Dish, Restaurant)
        .join(Dish, OrderItem.dish_id == Dish.id)
        .join(Restaurant, Dish.restaurant_id == Restaurant.id)
        .where(OrderItem.order_id == order_id)
        .order_by(OrderItem.id)
    )
    return list((await session.execute(statement)).tuples().all())


async def order_detail(session: AsyncSession, user: User, order: Order) -> OrderDetail:
    """Builds a private order response with purchased item snapshots."""
    rows = await load_order_items(session, order.id)
    item_views = [
        OrderItemView(
            dish_id=item.dish_id,
            name=item.dish_name,
            quantity=item.quantity,
            unit_price=item.unit_price,
            line_total=item.unit_price * item.quantity,
        )
        for item, _, _ in rows
    ]
    return OrderDetail(
        id=order.id,
        status=order.status,
        total=order.total,
        eta_minutes=await order_eta(session, user, rows),
        created_at=order.created_at.isoformat(),
        items=item_views,
    )


async def list_orders(session: AsyncSession, user: User) -> list[OrderSummary]:
    """Lists the signed-in user's recent orders, newest first."""
    orders = (
        await session.scalars(
            select(Order)
            .where(Order.user_id == user.id)
            .order_by(Order.created_at.desc(), Order.id.desc())
            .limit(50)
        )
    ).all()
    return [
        OrderSummary(
            id=order.id,
            status=order.status,
            total=order.total,
            created_at=order.created_at.isoformat(),
        )
        for order in orders
    ]


async def usual_order(session: AsyncSession, user: User) -> list[RestaurantCatalog]:
    """Returns up to three most frequently ordered dishes that remain eligible today."""
    if not user.city:
        return []
    purchase_count = func.count(func.distinct(Order.id))
    last_ordered = func.max(Order.created_at)
    statement = (
        select(Dish, Restaurant, purchase_count, last_ordered)
        .join(Restaurant, Dish.restaurant_id == Restaurant.id)
        .join(OrderItem, OrderItem.dish_id == Dish.id)
        .join(Order, Order.id == OrderItem.order_id)
        .where(
            Order.user_id == user.id,
            Order.status != "CANCELLED",
            Restaurant.city == user.city,
        )
        .group_by(Dish.id, Restaurant.id)
        .order_by(purchase_count.desc(), last_ordered.desc(), Dish.id)
    )
    rows = (await session.execute(statement)).all()
    selected: list[tuple[Dish, Restaurant]] = []
    seen: set[str] = set()
    for dish, restaurant, _, _ in rows:
        if dish.id in seen:
            continue
        allowed, _ = check_dish_eligibility(
            dish, restaurant, cast(Diet, user.diet), user.allergens
        )
        if allowed:
            selected.append((dish, restaurant))
            seen.add(dish.id)
        if len(selected) == 3:
            break
    grouped: dict[str, tuple[Restaurant, list[CatalogDish]]] = {}
    for dish, restaurant in selected:
        average_latitude, average_longitude = await city_average(session, restaurant.city)
        allowed, reason = check_dish_eligibility(
            dish, restaurant, cast(Diet, user.diet), user.allergens
        )
        item = catalog_dish(
            dish, restaurant, user, average_latitude, average_longitude, allowed, reason
        )
        grouped.setdefault(restaurant.id, (restaurant, []))[1].append(item)
    return [restaurant_result(restaurant, dishes) for restaurant, dishes in grouped.values()]


async def get_order(session: AsyncSession, user: User, order_id: int) -> OrderDetail | None:
    """Returns one order only when it belongs to the signed-in user."""
    order = await session.scalar(
        select(Order).where(Order.id == order_id, Order.user_id == user.id)
    )
    if order is None:
        return None
    return await order_detail(session, user, order)


async def cancel_order(session: AsyncSession, user: User, order_id: int) -> OrderDetail:
    """Cancels an order only while it is placed or accepted."""
    changed_id = await session.scalar(
        update(Order)
        .where(
            Order.id == order_id,
            Order.user_id == user.id,
            Order.status.in_(("PLACED", "ACCEPTED")),
        )
        .values(status="CANCELLED")
        .returning(Order.id)
    )
    if changed_id is None:
        raise ValueError("Order not found or can no longer be cancelled")
    await session.commit()
    order = await session.get(Order, changed_id)
    if order is None:
        raise ValueError("Order not found")
    return await order_detail(session, user, order)
