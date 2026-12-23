"""
Hosts the stateless Streamable HTTP MCP server and its starter tool.
Where it fits       : MCP stage.
Used by             : backend.main and MCP clients.
Key rules           : every MCP request needs an allowed bearer token.
"""

from fastapi import HTTPException
from mcp.server.mcpserver import MCPServer
from mcp.server.transport_security import TransportSecuritySettings
from starlette.datastructures import Headers
from starlette.responses import JSONResponse
from starlette.types import ASGIApp, Receive, Scope, Send

from backend.auth import authenticate_token
from backend.config import MCP_ALLOWED_HOSTS
from backend.database import SessionFactory

mcp = MCPServer("Twiggy Genie")


@mcp.tool(
    name="view_cart",
    description="Show the signed-in user's current cart.",
)
async def view_cart() -> dict[str, object]:
    """Returns the empty cart until commerce storage is added in Step 6."""
    return {"items": [], "total": "0.00", "restaurant": None, "limits": {}}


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
