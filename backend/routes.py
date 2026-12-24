"""
Defines the REST API routes.
Where it fits       : API boundary.
Used by             : backend.main.
Key rules           : routes validate input and delegate business rules.
"""

import asyncio
import json
from collections.abc import AsyncIterator
from decimal import Decimal
from secrets import token_hex
from typing import Annotated, cast

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from fastapi.responses import StreamingResponse
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from backend.agent import CONVERSATION_LOCKS, chat_events
from backend.auth import (
    AUTH_RATE,
    EVAL_RATE,
    authenticate_token,
    enforce_rate_limit,
    hash_password,
    issue_token,
    verify_password,
)
from backend.cart import add_to_cart, get_cart
from backend.catalog import get_restaurant_menu
from backend.catalog import search_restaurants as search_catalog
from backend.checkout import place_order as place_checkout_order
from backend.checkout import preview_order as make_order_preview
from backend.conversations import (
    clear_conversation,
    conversation_detail,
    conversation_summary,
    owned_conversation,
)
from backend.conversations import (
    latest_conversation as find_latest_conversation,
)
from backend.database import SessionFactory, get_session
from backend.models import Conversation, Message, User
from backend.orders import cancel_order as cancel_user_order
from backend.orders import get_order as get_user_order
from backend.orders import list_orders as list_user_orders
from backend.schemas import (
    ALLOWED_ALLERGENS,
    ALLOWED_CITIES,
    CartItemRequest,
    CartResponse,
    ChatRequest,
    CheckoutPreview,
    Diet,
    EvalTokenRequest,
    LoginRequest,
    OptionsResponse,
    OrderDetail,
    OrderResponse,
    OrderSummary,
    PlaceOrderRequest,
    ProfileUpdate,
    RestaurantCatalog,
    SignupRequest,
    TokenResponse,
    UserResponse,
)

router = APIRouter()
COMMON_AUTH_FAILURE = "Invalid email or password"


@router.post("/api/chat")
async def chat(
    body: ChatRequest,
    request: Request,
    session: Annotated[AsyncSession, Depends(get_session)],
) -> StreamingResponse:
    """Streams a Genie response for the authenticated user."""
    user = await request_user(request, session, "rest")
    if body.conversation_id is not None:
        conversation = await owned_conversation(session, user.id, body.conversation_id)
        if conversation is None:
            raise HTTPException(status_code=404, detail="Chat not found")
    else:
        conversation = await find_latest_conversation(session, user.id)
        if conversation is None:
            conversation = Conversation(user_id=user.id, state={})
            session.add(conversation)
            await session.flush()
    conversation_id = conversation.id
    await session.commit()
    await session.close()
    lock = CONVERSATION_LOCKS.get((user.id, conversation_id))
    if lock is not None and lock.locked():
        raise HTTPException(status_code=409, detail={"code": "conversation_busy"})
    return StreamingResponse(
        chat_events(user, body.message, conversation_id),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )


@router.get("/api/conversations/latest")
async def latest_conversation(
    request: Request,
    session: Annotated[AsyncSession, Depends(get_session)],
) -> dict[str, object]:
    """Returns the signed-in user's saved conversation and visible messages."""
    user = await request_user(request, session, "rest")
    conversation = await find_latest_conversation(session, user.id)
    if conversation is None:
        return {"conversation_id": None, "messages": []}
    messages = await session.scalars(
        select(Message).where(Message.conversation_id == conversation.id).order_by(Message.id)
    )
    return {
        "conversation_id": conversation.id,
        "messages": [
            {"role": row.role, "content": row.content, "tool_trace": row.tool_trace}
            for row in messages
            if row.role in {"user", "assistant"}
        ],
    }


@router.post("/api/conversations", status_code=201)
async def create_conversation(
    request: Request, session: Annotated[AsyncSession, Depends(get_session)]
) -> dict[str, object]:
    """Create an empty chat for the signed-in user."""
    user = await request_user(request, session, "rest")
    conversation = Conversation(user_id=user.id, state={})
    session.add(conversation)
    await session.commit()
    return conversation_summary(conversation)


@router.get("/api/conversations")
async def list_conversations(
    request: Request, session: Annotated[AsyncSession, Depends(get_session)]
) -> list[dict[str, object]]:
    """List the user's chats in most recently updated order."""
    user = await request_user(request, session, "rest")
    conversations = await session.scalars(
        select(Conversation)
        .where(Conversation.user_id == user.id)
        .order_by(Conversation.updated_at.desc(), Conversation.id.desc())
    )
    return [conversation_summary(item) for item in conversations]


@router.get("/api/conversations/{conversation_id}")
async def read_conversation(
    conversation_id: int,
    request: Request,
    session: Annotated[AsyncSession, Depends(get_session)],
) -> dict[str, object]:
    """Read a chat owned by the signed-in user."""
    user = await request_user(request, session, "rest")
    conversation = await owned_conversation(session, user.id, conversation_id)
    if conversation is None:
        raise HTTPException(status_code=404, detail="Chat not found")
    return await conversation_detail(session, conversation)


@router.post("/api/conversations/{conversation_id}/clear")
async def clear_chat(
    conversation_id: int,
    request: Request,
    session: Annotated[AsyncSession, Depends(get_session)],
) -> dict[str, object]:
    """Clear one chat's messages and context."""
    user = await request_user(request, session, "rest")
    conversation = await owned_conversation(session, user.id, conversation_id)
    if conversation is None:
        raise HTTPException(status_code=404, detail="Chat not found")
    lock = CONVERSATION_LOCKS.setdefault((user.id, conversation_id), asyncio.Lock())
    if lock.locked():
        raise HTTPException(status_code=409, detail="Chat is generating a response")
    async with lock:
        await clear_conversation(session, conversation)
    return conversation_summary(conversation)


@router.delete("/api/conversations/{conversation_id}", status_code=204)
async def delete_conversation(
    conversation_id: int,
    request: Request,
    session: Annotated[AsyncSession, Depends(get_session)],
) -> None:
    """Delete one owned chat and its messages."""
    user = await request_user(request, session, "rest")
    conversation = await owned_conversation(session, user.id, conversation_id)
    if conversation is None:
        raise HTTPException(status_code=404, detail="Chat not found")
    lock = CONVERSATION_LOCKS.setdefault((user.id, conversation_id), asyncio.Lock())
    if lock.locked():
        raise HTTPException(status_code=409, detail="Chat is generating a response")
    async with lock:
        await session.delete(conversation)
        await session.commit()


def public_user(user: User) -> UserResponse:
    """Builds a response containing only public profile fields."""
    return UserResponse(
        id=user.id,
        email=user.email,
        address=user.address,
        city=user.city,
        lat=user.lat,
        lng=user.lng,
        diet=cast(Diet, user.diet),
        allergens=user.allergens,
        budget=user.budget,
    )


async def request_user(
    request: Request,
    session: AsyncSession,
    access_point: str,
) -> User:
    """Authenticates the bearer token for the kinds allowed by a route."""
    authorization = request.headers.get("authorization", "")
    scheme, _, raw_token = authorization.partition(" ")
    if scheme.lower() != "bearer" or not raw_token:
        raise HTTPException(status_code=401, detail="Bearer token required")
    user, _ = await authenticate_token(session, raw_token, access_point)
    return user


@router.post("/api/auth/signup", response_model=TokenResponse, status_code=201)
async def signup(
    body: SignupRequest,
    request: Request,
    session: Annotated[AsyncSession, Depends(get_session)],
) -> TokenResponse:
    """Creates an account and returns its web token."""
    enforce_rate_limit(request, "signup", AUTH_RATE)
    existing = await session.scalar(select(User.id).where(User.email == body.email))
    if existing is not None:
        raise HTTPException(status_code=409, detail="An account with this email already exists")
    user = User(email=body.email, password_hash=hash_password(body.password))
    session.add(user)
    await session.flush()
    token, expires_at = await issue_token(session, user.id, "web")
    await session.commit()
    return TokenResponse(token=token, kind="web", expires_at=expires_at.isoformat())


@router.post("/api/auth/login", response_model=TokenResponse)
async def login(
    body: LoginRequest,
    request: Request,
    session: Annotated[AsyncSession, Depends(get_session)],
) -> TokenResponse:
    """Checks credentials and returns a new web token."""
    enforce_rate_limit(request, "login", AUTH_RATE)
    user = await session.scalar(select(User).where(User.email == body.email))
    if user is None or not verify_password(body.password, user.password_hash):
        raise HTTPException(status_code=401, detail=COMMON_AUTH_FAILURE)
    token, expires_at = await issue_token(session, user.id, "web")
    await session.commit()
    return TokenResponse(token=token, kind="web", expires_at=expires_at.isoformat())


@router.get("/api/users/me", response_model=UserResponse)
async def get_profile(
    request: Request,
    session: Annotated[AsyncSession, Depends(get_session)],
) -> UserResponse:
    """Returns the profile for the authenticated web or eval user."""
    user = await request_user(request, session, "rest")
    return public_user(user)


@router.patch("/api/users/me", response_model=UserResponse)
async def update_profile(
    body: ProfileUpdate,
    request: Request,
    session: Annotated[AsyncSession, Depends(get_session)],
) -> UserResponse:
    """Updates only the signed-in web user's supplied profile fields."""
    user = await request_user(request, session, "profile_update")
    changes = body.model_dump(exclude_unset=True)
    for field_name, value in changes.items():
        setattr(user, field_name, value)
    await session.commit()
    await session.refresh(user)
    return public_user(user)


@router.post("/api/auth/tokens", response_model=TokenResponse, status_code=201)
async def create_mcp_token(
    request: Request,
    session: Annotated[AsyncSession, Depends(get_session)],
) -> TokenResponse:
    """Creates a 30-day MCP token for a signed-in web user."""
    user = await request_user(request, session, "mcp_token_create")
    token, expires_at = await issue_token(session, user.id, "mcp")
    await session.commit()
    return TokenResponse(token=token, kind="mcp", expires_at=expires_at.isoformat())


@router.get("/api/options", response_model=OptionsResponse)
async def options() -> OptionsResponse:
    """Returns the supported profile values used by the web forms."""
    return OptionsResponse(
        diets=["veg", "eggetarian", "nonveg", "jain"],
        allergens=list(ALLOWED_ALLERGENS),
        cities=list(ALLOWED_CITIES),
    )


@router.get("/api/restaurants", response_model=list[RestaurantCatalog])
async def search_restaurants(
    request: Request,
    session: Annotated[AsyncSession, Depends(get_session)],
    text: str | None = None,
    cuisine: str | None = None,
    price_band: Annotated[int | None, Query(ge=1, le=4)] = None,
    max_price: Annotated[Decimal | None, Query(ge=0)] = None,
    min_rating: Annotated[float | None, Query(ge=0, le=5)] = None,
    max_eta: Annotated[int | None, Query(ge=0)] = None,
    diet: Diet | None = None,
    excluded_allergens: Annotated[list[str] | None, Query()] = None,
    min_spice: Annotated[int | None, Query(ge=0, le=5)] = None,
    city: str | None = None,
    include_unavailable: bool = False,
) -> list[RestaurantCatalog]:
    """Searches one city and can include matching dishes with blocking reasons."""
    user = await request_user(request, session, "rest")
    try:
        return await search_catalog(
            session,
            user,
            city=city,
            text=text,
            cuisine=cuisine,
            price_band=price_band,
            max_price=max_price,
            min_rating=min_rating,
            max_eta=max_eta,
            diet=diet,
            excluded_allergens=excluded_allergens,
            min_spice=min_spice,
            include_unavailable=include_unavailable,
        )
    except ValueError as error:
        raise HTTPException(status_code=422, detail=str(error)) from error


@router.get("/api/restaurants/{restaurant_id}/menu", response_model=RestaurantCatalog)
async def get_menu(
    restaurant_id: str,
    request: Request,
    session: Annotated[AsyncSession, Depends(get_session)],
) -> RestaurantCatalog:
    """Returns a restaurant menu with blocked dishes marked and explained."""
    user = await request_user(request, session, "rest")
    menu = await get_restaurant_menu(session, user, restaurant_id)
    if menu is None:
        raise HTTPException(status_code=404, detail="Restaurant not found")
    return menu


@router.get("/api/cart", response_model=CartResponse)
async def read_cart(
    request: Request,
    session: Annotated[AsyncSession, Depends(get_session)],
) -> CartResponse:
    """Returns the authenticated user's open cart."""
    user = await request_user(request, session, "rest")
    return await get_cart(session, user)


@router.put("/api/cart/items", response_model=CartResponse)
async def update_cart_item(
    body: CartItemRequest,
    request: Request,
    session: Annotated[AsyncSession, Depends(get_session)],
) -> CartResponse:
    """Sets, increments, or removes a dish while enforcing saved limits."""
    user = await request_user(request, session, "rest")
    try:
        return await add_to_cart(session, user, body)
    except ValueError as error:
        await session.rollback()
        raise HTTPException(status_code=409, detail=str(error)) from error


@router.post("/api/orders/preview", response_model=CheckoutPreview)
async def preview_checkout(
    request: Request,
    session: Annotated[AsyncSession, Depends(get_session)],
) -> CheckoutPreview:
    """Rechecks a cart and returns its short-lived confirmation preview."""
    user = await request_user(request, session, "rest")
    try:
        return await make_order_preview(session, user)
    except ValueError as error:
        await session.rollback()
        raise HTTPException(status_code=409, detail=str(error)) from error


@router.post("/api/orders", response_model=OrderResponse, status_code=201)
async def place_checkout(
    body: PlaceOrderRequest,
    request: Request,
    session: Annotated[AsyncSession, Depends(get_session)],
) -> OrderResponse:
    """Consumes a confirmation and creates one order after all rechecks."""
    user = await request_user(request, session, "rest")
    try:
        return await place_checkout_order(
            session,
            user,
            body.confirmation_id,
            body.high_value_confirmed,
            body.budget_override_confirmed,
        )
    except ValueError as error:
        await session.rollback()
        raise HTTPException(status_code=409, detail=str(error)) from error


@router.get("/api/orders", response_model=list[OrderSummary])
async def read_orders(
    request: Request,
    session: Annotated[AsyncSession, Depends(get_session)],
) -> list[OrderSummary]:
    """Lists the authenticated user's recent orders."""
    user = await request_user(request, session, "rest")
    return await list_user_orders(session, user)


@router.get("/api/orders/events")
async def order_events(
    request: Request,
    session: Annotated[AsyncSession, Depends(get_session)],
) -> StreamingResponse:
    """Streams authenticated order status changes without holding a DB session."""
    user = await request_user(request, session, "rest")
    user_id = user.id
    await session.close()

    async def events() -> AsyncIterator[str]:
        last: dict[int, str] = {}
        while not await request.is_disconnected():
            async with SessionFactory() as poll_session:
                poll_user = await poll_session.get(User, user_id)
                orders = await list_user_orders(poll_session, poll_user) if poll_user else []
            for order in reversed(orders):
                if last.get(order.id) != order.status:
                    last[order.id] = order.status
                    detail = (
                        await get_user_order(poll_session, poll_user, order.id)
                        if poll_user
                        else None
                    )
                    if detail is not None:
                        payload = json.dumps(detail.model_dump(mode="json"))
                        yield f"event: order_status\ndata: {payload}\n\n"
            yield ": keep-alive\n\n"
            await asyncio.sleep(0.2)

    return StreamingResponse(
        events(),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )


@router.get("/api/orders/{order_id}", response_model=OrderDetail)
async def read_order(
    order_id: int,
    request: Request,
    session: Annotated[AsyncSession, Depends(get_session)],
) -> OrderDetail:
    """Returns a single order owned by the authenticated user."""
    user = await request_user(request, session, "rest")
    result = await get_user_order(session, user, order_id)
    if result is None:
        raise HTTPException(status_code=404, detail="Order not found")
    return result


@router.post("/api/orders/{order_id}/cancel", response_model=OrderDetail)
async def cancel_checkout(
    order_id: int,
    request: Request,
    session: Annotated[AsyncSession, Depends(get_session)],
) -> OrderDetail:
    """Cancels an order while it is placed or accepted."""
    user = await request_user(request, session, "rest")
    try:
        return await cancel_user_order(session, user, order_id)
    except ValueError as error:
        await session.rollback()
        raise HTTPException(status_code=409, detail=str(error)) from error


@router.post("/api/eval/token", response_model=TokenResponse, status_code=201)
async def create_eval_token(
    body: EvalTokenRequest,
    request: Request,
    session: Annotated[AsyncSession, Depends(get_session)],
) -> TokenResponse:
    """Creates a fresh evaluation user and 24-hour eval token."""
    enforce_rate_limit(request, "eval", EVAL_RATE)
    email = f"eval-{token_hex(16)}@twiggy.invalid"
    user = User(
        email=email,
        password_hash=None,
        city=body.city,
        diet=body.diet,
        allergens=body.allergens,
        budget=body.budget,
        is_eval=True,
    )
    session.add(user)
    await session.flush()
    token, expires_at = await issue_token(session, user.id, "eval")
    await session.commit()
    return TokenResponse(token=token, kind="eval", expires_at=expires_at.isoformat())
