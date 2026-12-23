"""
Applies item changes and request limits to a user's cart.
Where it fits       : cart stage.
Used by             : backend.routes, backend.mcp_server, and backend.checkout.
Key rules           : each cart belongs to one user and one restaurant.
"""

from decimal import Decimal
from typing import cast

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from backend.catalog import city_average
from backend.guardrails import (
    check_dish_eligibility,
    estimate_eta,
    normalize_allergens,
    stricter_diet,
)
from backend.models import Cart, CartItem, Dish, Restaurant, User
from backend.schemas import CartItemRequest, CartLine, CartResponse, Diet

MAX_QUANTITY = 20


def saved_diet(limits: dict[str, object]) -> Diet | None:
    """Reads a previously saved request diet."""
    value = limits.get("diet")
    return cast(Diet, value) if isinstance(value, str) else None


def saved_allergens(limits: dict[str, object]) -> list[str]:
    """Reads previously saved request allergens."""
    value = limits.get("excluded_allergens", [])
    if isinstance(value, list) and all(isinstance(item, str) for item in value):
        return value
    return []


def saved_max_total(limits: dict[str, object]) -> Decimal | None:
    """Reads a saved strict cart total limit."""
    value = limits.get("max_total")
    return Decimal(str(value)) if value is not None else None


def saved_max_eta(limits: dict[str, object]) -> int | None:
    """Reads a saved maximum delivery time."""
    value = limits.get("max_eta")
    return int(value) if isinstance(value, int) else None


async def load_cart_items(
    session: AsyncSession,
    cart_id: int,
) -> list[tuple[CartItem, Dish, Restaurant]]:
    """Loads one cart's lines together with their dish and restaurant."""
    statement = (
        select(CartItem, Dish, Restaurant)
        .join(Dish, CartItem.dish_id == Dish.id)
        .join(Restaurant, Dish.restaurant_id == Restaurant.id)
        .where(CartItem.cart_id == cart_id)
        .order_by(Dish.id)
    )
    return list((await session.execute(statement)).tuples().all())


async def cart_response(
    session: AsyncSession,
    user: User,
    cart: Cart,
) -> CartResponse:
    """Builds a priced cart response without restaurant descriptions."""
    rows = await load_cart_items(session, cart.id)
    lines: list[CartLine] = []
    total = Decimal("0.00")
    for cart_item, dish, restaurant in rows:
        average_lat, average_lng = await city_average(session, restaurant.city)
        eta, estimated = estimate_eta(
            dish.prep_minutes,
            restaurant.lat,
            restaurant.lng,
            user.lat,
            user.lng,
            average_lat,
            average_lng,
        )
        line_total = dish.price * cart_item.quantity
        total += line_total
        lines.append(
            CartLine(
                dish_id=dish.id,
                restaurant_id=restaurant.id,
                name=dish.name,
                quantity=cart_item.quantity,
                unit_price=dish.price,
                line_total=line_total,
                eta_minutes=eta,
                eta_is_estimate=estimated,
            )
        )
    return CartResponse(
        restaurant_id=cart.restaurant_id,
        items=lines,
        total=total,
        eta_minutes=max((line.eta_minutes for line in lines), default=None),
        eta_is_estimate=any(line.eta_is_estimate for line in lines),
        request_limits=dict(cart.request_limits),
        version=cart.version,
    )


async def get_cart(session: AsyncSession, user: User) -> CartResponse:
    """Returns the user's current cart, creating an empty one if needed."""
    cart = await session.scalar(select(Cart).where(Cart.user_id == user.id))
    if cart is None:
        cart = Cart(user_id=user.id, request_limits={})
        session.add(cart)
        await session.flush()
    return await cart_response(session, user, cart)


def updated_limits(cart: Cart, body: CartItemRequest) -> dict[str, object]:
    """Merges new limits while keeping saved diets and allergens strict."""
    limits = dict(cart.request_limits)
    if "max_total" in body.model_fields_set:
        limits["max_total"] = str(body.max_total) if body.max_total is not None else None
    if "max_eta" in body.model_fields_set:
        limits["max_eta"] = body.max_eta
    if body.diet is not None:
        limits["diet"] = stricter_diet(saved_diet(limits), body.diet)
    excluded = normalize_allergens(saved_allergens(limits))
    excluded.update(normalize_allergens(body.excluded_allergens))
    if excluded:
        limits["excluded_allergens"] = sorted(excluded)
    return limits


async def check_proposed_cart(
    session: AsyncSession,
    user: User,
    item_quantities: dict[str, int],
    limits: dict[str, object],
) -> dict[str, tuple[Dish, Restaurant]]:
    """Checks every proposed line against user, restaurant, and request rules."""
    rows: dict[str, tuple[Dish, Restaurant]] = {}
    total = Decimal("0.00")
    eta_values: list[int] = []
    for dish_id, quantity in item_quantities.items():
        result = await session.execute(
            select(Dish, Restaurant)
            .join(Restaurant, Dish.restaurant_id == Restaurant.id)
            .where(Dish.id == dish_id)
        )
        row = result.one_or_none()
        if row is None:
            raise ValueError(f"Dish {dish_id} no longer exists")
        dish, restaurant = row
        allowed, reason = check_dish_eligibility(
            dish,
            restaurant,
            cast(Diet, user.diet),
            user.allergens,
            requested_diet=saved_diet(limits),
            requested_allergens=saved_allergens(limits),
        )
        if not allowed:
            raise ValueError(reason or "Dish cannot be added")
        average_lat, average_lng = await city_average(session, restaurant.city)
        eta, _ = estimate_eta(
            dish.prep_minutes,
            restaurant.lat,
            restaurant.lng,
            user.lat,
            user.lng,
            average_lat,
            average_lng,
        )
        eta_values.append(eta)
        total += dish.price * quantity
        rows[dish_id] = (dish, restaurant)
    max_total = saved_max_total(limits)
    if max_total is not None and total > max_total:
        raise ValueError(f"Cart total exceeds the requested limit of {max_total}")
    max_eta = saved_max_eta(limits)
    if max_eta is not None and eta_values and max(eta_values) > max_eta:
        raise ValueError(f"Cart ETA exceeds the requested limit of {max_eta} minutes")
    return rows


async def add_to_cart(
    session: AsyncSession,
    user: User,
    body: CartItemRequest,
) -> CartResponse:
    """Applies one cart operation and persists the new version and limits."""
    if body.replace_cart and body.mode == "remove":
        raise ValueError("replace_cart cannot be used when removing a dish")
    cart = await session.scalar(select(Cart).where(Cart.user_id == user.id).with_for_update())
    existing_rows = await load_cart_items(session, cart.id) if cart is not None else []
    line_by_dish = {
        dish.id: (cart_item, dish, restaurant)
        for cart_item, dish, restaurant in existing_rows
    }
    if body.mode == "remove" and body.dish_id not in line_by_dish:
        raise ValueError("Dish is not in the cart")

    if body.mode != "remove":
        result = await session.execute(
            select(Dish, Restaurant)
            .join(Restaurant, Dish.restaurant_id == Restaurant.id)
            .where(Dish.id == body.dish_id)
        )
        target = result.one_or_none()
        if target is None:
            raise ValueError("Dish not found")
        _, target_restaurant = target
        if (
            cart is not None
            and cart.restaurant_id is not None
            and cart.restaurant_id != target_restaurant.id
            and not body.replace_cart
        ):
            raise ValueError("Cart has another restaurant; confirm replacing it to switch")

    if cart is None:
        cart = Cart(user_id=user.id, request_limits={})
        session.add(cart)
        await session.flush()
    limits = updated_limits(cart, body)
    item_quantities = (
        {}
        if body.replace_cart
        else {dish_id: row[0].quantity for dish_id, row in line_by_dish.items()}
    )
    if body.mode == "remove":
        item_quantities.pop(body.dish_id)
    elif body.mode == "set":
        item_quantities[body.dish_id] = body.quantity
    else:
        item_quantities[body.dish_id] = item_quantities.get(body.dish_id, 0) + body.quantity
    if any(quantity > MAX_QUANTITY for quantity in item_quantities.values()):
        raise ValueError(f"A dish quantity cannot exceed {MAX_QUANTITY}")

    rows = await check_proposed_cart(session, user, item_quantities, limits)
    old_quantities = {dish_id: row[0].quantity for dish_id, row in line_by_dish.items()}
    changed = item_quantities != old_quantities or limits != cart.request_limits
    for cart_item, _, _ in existing_rows:
        await session.delete(cart_item)
    cart.restaurant_id = next(iter(rows.values()))[1].id if rows else None
    cart.request_limits = limits
    if changed:
        cart.version += 1
    for dish_id, quantity in item_quantities.items():
        session.add(CartItem(cart_id=cart.id, dish_id=dish_id, quantity=quantity))
    await session.commit()
    await session.refresh(cart)
    return await cart_response(session, user, cart)
