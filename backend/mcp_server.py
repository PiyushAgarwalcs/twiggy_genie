"""
Hosts the stateless Streamable HTTP MCP server and its commerce tools.
Where it fits       : MCP stage.
Used by             : backend.main and MCP clients.
Key rules           : every request is bearer-authenticated and delegates to shared rules.
"""

import json
from decimal import Decimal
from typing import Annotated, Literal

from fastapi import HTTPException
from mcp.server.mcpserver import MCPServer
from mcp.server.mcpserver.context import Context
from mcp.server.mcpserver.exceptions import ToolError
from mcp.server.transport_security import TransportSecuritySettings
from pydantic import Field
from starlette.datastructures import Headers
from starlette.responses import JSONResponse
from starlette.types import ASGIApp, Receive, Scope, Send

from backend.auth import authenticate_token
from backend.cart import add_to_cart, get_cart
from backend.catalog import get_restaurant_menu, search_restaurants
from backend.checkout import place_order, preview_order
from backend.config import MCP_ALLOWED_HOSTS
from backend.database import SessionFactory
from backend.models import User
from backend.orders import cancel_order, get_order, usual_order
from backend.schemas import (
    CartItemRequest,
    CartResponse,
    CheckoutPreview,
    Diet,
    OrderDetail,
    OrderResponse,
    RestaurantCatalog,
)

mcp = MCPServer("Twiggy Genie")


def tool_failure(code: str, message: str, next_step: str) -> ToolError:
    """Builds a recoverable, structured error carried by an MCP error result."""
    payload = {"code": code, "message": message, "next_step": next_step}
    return ToolError(json.dumps(payload))


async def context_user(ctx: Context) -> User:
    """Loads the user authenticated by the HTTP bearer middleware."""
    request = ctx.request_context.request
    if request is None:
        raise tool_failure(
            "authentication_required",
            "User context is unavailable",
            "Reconnect with a bearer token.",
        )
    user_id = request.scope.get("state", {}).get("user_id")
    if not isinstance(user_id, int):
        raise tool_failure(
            "authentication_required",
            "User context is unavailable",
            "Reconnect with a bearer token.",
        )
    async with SessionFactory() as session:
        user = await session.get(User, user_id)
        if user is None:
            raise tool_failure(
                "user_not_found", "The signed-in user no longer exists", "Sign in again."
            )
        return user


@mcp.tool(
    name="search_restaurants",
    description=(
        "Find safe dishes in a requested or saved city. Set include_unavailable=true to learn "
        "why matching dishes are blocked. Use Bengaluru for Bangalore."
    ),
)
async def search_restaurants_tool(
    ctx: Context,
    city: str | None = None,
    text: str | None = None,
    cuisine: str | None = None,
    price_band: Annotated[int | None, Field(ge=1, le=4)] = None,
    max_price: Annotated[Decimal | None, Field(ge=0)] = None,
    min_rating: Annotated[float | None, Field(ge=0, le=5)] = None,
    max_eta: Annotated[int | None, Field(ge=0)] = None,
    diet: Diet | None = None,
    excluded_allergens: list[str] | None = None,
    min_spice: Annotated[int | None, Field(ge=0, le=5)] = None,
    include_unavailable: bool = False,
) -> list[RestaurantCatalog]:
    """Searches a requested or saved city and can explain blocked matches."""
    user = await context_user(ctx)
    try:
        async with SessionFactory() as session:
            return await search_restaurants(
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
        raise tool_failure("search_rejected", str(error), "Adjust the search filters.") from error


@mcp.tool(name="get_menu", description="Show a restaurant menu and explain blocked dishes.")
async def get_menu_tool(restaurant_id: str, ctx: Context) -> RestaurantCatalog:
    """Returns a restaurant menu with server-computed eligibility decisions."""
    user = await context_user(ctx)
    async with SessionFactory() as session:
        menu = await get_restaurant_menu(session, user, restaurant_id)
    if menu is None:
        raise tool_failure(
            "restaurant_not_found", "Restaurant was not found", "Search for a restaurant first."
        )
    return menu


@mcp.tool(
    name="add_to_cart",
    description="Change the cart; ask first before replacing another restaurant's cart.",
)
async def add_to_cart_tool(
    ctx: Context,
    dish_id: str,
    quantity: Annotated[int, Field(ge=1, le=20)] = 1,
    mode: Literal["set", "increment", "remove"] = "set",
    replace_cart: bool = False,
    max_total: Annotated[Decimal | None, Field(ge=0)] = None,
    max_eta: Annotated[int | None, Field(ge=0)] = None,
    diet: Diet | None = None,
    excluded_allergens: list[str] | None = None,
) -> CartResponse:
    """Applies one cart change through the shared cart and guardrail logic."""
    user = await context_user(ctx)
    body = CartItemRequest(
        dish_id=dish_id,
        quantity=quantity,
        mode=mode,
        replace_cart=replace_cart,
        max_total=max_total,
        max_eta=max_eta,
        diet=diet,
        excluded_allergens=excluded_allergens or [],
    )
    try:
        async with SessionFactory() as session:
            return await add_to_cart(session, user, body)
    except ValueError as error:
        raise tool_failure(
            "cart_rejected", str(error), "Review the cart rules and try again."
        ) from error


@mcp.tool(name="view_cart", description="Show the signed-in user's cart and saved limits.")
async def view_cart_tool(ctx: Context) -> CartResponse:
    """Returns the current cart through the shared cart service."""
    user = await context_user(ctx)
    async with SessionFactory() as session:
        return await get_cart(session, user)


@mcp.tool(
    name="preview_order",
    description="Preview totals and required approvals before asking to place an order.",
)
async def preview_order_tool(ctx: Context) -> CheckoutPreview:
    """Rechecks the cart and returns a time-limited order confirmation."""
    user = await context_user(ctx)
    try:
        async with SessionFactory() as session:
            return await preview_order(session, user)
    except ValueError as error:
        raise tool_failure(
            "preview_rejected", str(error), "Review the cart and make it orderable."
        ) from error


@mcp.tool(
    name="place_order",
    description="Place only after the user explicitly approves the shown preview.",
)
async def place_order_tool(
    ctx: Context,
    confirmation_id: str,
    high_value_confirmed: bool = False,
    budget_override_confirmed: bool = False,
) -> OrderResponse:
    """Places one rechecked order using the user's exact confirmation and approvals."""
    user = await context_user(ctx)
    try:
        async with SessionFactory() as session:
            return await place_order(
                session,
                user,
                confirmation_id,
                high_value_confirmed,
                budget_override_confirmed,
            )
    except ValueError as error:
        raise tool_failure(
            "order_rejected", str(error), "Show a fresh preview and request required approvals."
        ) from error


@mcp.tool(name="track_order", description="Check status and ETA for your order.")
async def track_order_tool(order_id: int, ctx: Context) -> OrderDetail:
    """Returns order status only to its owner."""
    user = await context_user(ctx)
    async with SessionFactory() as session:
        order = await get_order(session, user, order_id)
    if order is None:
        raise tool_failure(
            "order_not_found", "Order was not found", "Check the order ID and signed-in account."
        )
    return order


@mcp.tool(name="cancel_order", description="Cancel an order while it is placed or accepted.")
async def cancel_order_tool(order_id: int, ctx: Context) -> OrderDetail:
    """Cancels an eligible order through the shared order service."""
    user = await context_user(ctx)
    try:
        async with SessionFactory() as session:
            return await cancel_order(session, user, order_id)
    except ValueError as error:
        raise tool_failure(
            "cancel_rejected", str(error), "Track the order to see its current status."
        ) from error


@mcp.tool(
    name="get_usual_order",
    description=(
        "Find up to three safe dishes this user has ordered most often in their saved city. "
        "Use for 'my usual'; results respect today's profile and restaurant availability."
    ),
)
async def get_usual_order_tool(ctx: Context) -> list[RestaurantCatalog]:
    """Returns the signed-in user's eligible, frequently ordered dishes."""
    user = await context_user(ctx)
    async with SessionFactory() as session:
        return await usual_order(session, user)


class MCPBearerAuth:
    """Checks the database token policy on every MCP HTTP request."""

    def __init__(self, app: ASGIApp) -> None:
        """Stores the downstream Streamable HTTP application."""
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        """Authenticates MCP requests before they reach the protocol handler."""
        if scope["type"] != "http" or scope.get("path") not in {"/mcp", "/mcp/"}:
            await self.app(scope, receive, send)
            return
        authorization = Headers(scope=scope).get("authorization", "")
        scheme, _, raw_token = authorization.partition(" ")
        if scheme.lower() != "bearer" or not raw_token:
            response = JSONResponse({"detail": "Bearer token required"}, status_code=401)
            await response(scope, receive, send)
            return
        try:
            async with SessionFactory() as session:
                user, token_record = await authenticate_token(session, raw_token, "mcp")
        except HTTPException as error:
            response = JSONResponse({"detail": error.detail}, status_code=error.status_code)
            await response(scope, receive, send)
            return
        scope.setdefault("state", {})["user_id"] = user.id
        scope["state"]["token_kind"] = token_record.kind
        await self.app(scope, receive, send)


sdk_http_app = mcp.streamable_http_app(
    stateless_http=True,
    json_response=True,
    transport_security=TransportSecuritySettings(allowed_hosts=MCP_ALLOWED_HOSTS),
)
mcp_http_app = MCPBearerAuth(sdk_http_app)
