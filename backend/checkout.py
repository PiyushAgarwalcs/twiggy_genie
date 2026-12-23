"""
Previews orders and places confirmed orders.
Where it fits       : checkout stage.
Used by             : backend.routes and backend.mcp_server.
Key rules           : order placement rechecks eligibility and consumes confirmation once.
"""

from datetime import UTC, datetime, timedelta
from decimal import Decimal
from secrets import token_urlsafe

from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession

from backend.cart import (
    cart_response,
    check_proposed_cart,
    load_cart_items,
)
from backend.models import Cart, Confirmation, Order, OrderItem, User
from backend.schemas import CheckoutPreview, OrderResponse

CONFIRMATION_LIFETIME = timedelta(minutes=10)
HIGH_VALUE_LIMIT = 2000


def required_approvals(user: User, total: Decimal) -> list[str]:
    """Returns the explicit approvals required by the current total and budget."""
    required: list[str] = []
    if user.budget is not None and total > user.budget:
        required.append("budget_override_confirmed")
    if total > HIGH_VALUE_LIMIT:
        required.append("high_value_confirmed")
    return required


async def preview_order(session: AsyncSession, user: User) -> CheckoutPreview:
    """Rechecks the cart and creates a short-lived one-use confirmation."""
    cart = await session.scalar(
        select(Cart).where(Cart.user_id == user.id).with_for_update()
    )
    if cart is None:
        raise ValueError("Cart is empty")
    rows = await load_cart_items(session, cart.id)
    if not rows:
        raise ValueError("Cart is empty")
    quantities = {dish.id: item.quantity for item, dish, _ in rows}
    await check_proposed_cart(session, user, quantities, cart.request_limits)
    response = await cart_response(session, user, cart)
    if response.eta_minutes is None:
        raise ValueError("Cart ETA is unavailable")
    now = datetime.now(UTC)
    confirmation_id = token_urlsafe(32)
    expires_at = now + CONFIRMATION_LIFETIME
    session.add(
        Confirmation(
            id=confirmation_id,
            user_id=user.id,
            cart_id=cart.id,
            cart_version=cart.version,
            total=response.total,
            eta_minutes=response.eta_minutes,
            expires_at=expires_at,
        )
    )
    await session.commit()
    return CheckoutPreview(
        items=response.items,
        total=response.total,
        eta_minutes=response.eta_minutes,
        eta_is_estimate=response.eta_is_estimate,
        expires_at=expires_at.isoformat(),
        confirmation_id=confirmation_id,
        required_flags=required_approvals(user, response.total),
    )


async def place_order(
    session: AsyncSession,
    user: User,
    confirmation_id: str,
    high_value_confirmed: bool,
    budget_override_confirmed: bool,
) -> OrderResponse:
    """Atomically consumes a confirmation, rechecks rules, and stores an order."""
    cart = await session.scalar(
        select(Cart).where(Cart.user_id == user.id).with_for_update()
    )
    confirmation = await session.scalar(
        select(Confirmation).where(
            Confirmation.id == confirmation_id,
            Confirmation.user_id == user.id,
        )
    )
    if cart is None or confirmation is None:
        raise ValueError("Confirmation not found")
    now = datetime.now(UTC)
    if confirmation.used_at is not None:
        raise ValueError("Confirmation has already been used")
    if confirmation.expires_at <= now:
        raise ValueError("Confirmation has expired")
    if confirmation.cart_id != cart.id or confirmation.cart_version != cart.version:
        raise ValueError("Cart changed after preview; review it and preview again")

    rows = await load_cart_items(session, cart.id)
    if not rows:
        raise ValueError("Cart is empty")
    quantities = {dish.id: item.quantity for item, dish, _ in rows}
    await check_proposed_cart(session, user, quantities, cart.request_limits)
    response = await cart_response(session, user, cart)
    if response.total != confirmation.total or response.eta_minutes != confirmation.eta_minutes:
        raise ValueError("Cart changed after preview; review it and preview again")
    required = required_approvals(user, response.total)
    if "budget_override_confirmed" in required and not budget_override_confirmed:
        raise ValueError("Budget override approval is required")
    if "high_value_confirmed" in required and not high_value_confirmed:
        raise ValueError("High-value approval is required")

    consumed_id = await session.scalar(
        update(Confirmation)
        .where(
            Confirmation.id == confirmation_id,
            Confirmation.user_id == user.id,
            Confirmation.used_at.is_(None),
            Confirmation.expires_at > now,
            Confirmation.cart_version == cart.version,
        )
        .values(used_at=now)
        .returning(Confirmation.id)
    )
    if consumed_id is None:
        raise ValueError("Confirmation has already been used or expired")

    order = Order(
        user_id=user.id,
        status="PLACED",
        total=response.total,
        address=user.address or "",
    )
    session.add(order)
    await session.flush()
    for item, dish, _ in rows:
        session.add(
            OrderItem(
                order_id=order.id,
                dish_id=dish.id,
                dish_name=dish.name,
                quantity=item.quantity,
                unit_price=dish.price,
            )
        )
        await session.delete(item)
    cart.restaurant_id = None
    cart.request_limits = {}
    cart.version += 1
    await session.commit()
    from backend.orders import wake_order_simulator

    wake_order_simulator()
    return OrderResponse(
        id=order.id,
        status=order.status,
        total=order.total,
        eta_minutes=response.eta_minutes,
        items=response.items,
    )
