"""
Creates the FastAPI application and runs database maintenance.
Where it fits       : backend entry point.
Used by             : the ASGI server and backend tests.
Key rules           : startup creates the schema and cleanup runs daily.
"""

import asyncio
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from sqlalchemy import text

from backend.auth import delete_expired_tokens, delete_old_eval_users
from backend.config import FRONTEND_URL
from backend.database import SessionFactory, engine
from backend.mcp_server import mcp, mcp_http_app
from backend.models import Base
from backend.orders import run_order_simulator, wake_order_simulator
from backend.routes import router


async def cleanup_loop() -> None:
    """Removes expired tokens and old evaluation users once per day."""
    while True:
        await asyncio.sleep(24 * 60 * 60)
        async with SessionFactory() as session:
            await delete_expired_tokens(session)
            await delete_old_eval_users(session)


@asynccontextmanager
async def lifespan(_: FastAPI) -> AsyncIterator[None]:
    """Creates tables, cleans stale auth data, and closes resources on shutdown."""
    async with engine.begin() as connection:
        await connection.run_sync(Base.metadata.create_all)
        # Extend existing installations that predate conversation metadata.
        await connection.execute(
            text(
                "ALTER TABLE conversations ADD COLUMN IF NOT EXISTS title "
                "VARCHAR(120) NOT NULL DEFAULT 'New chat'"
            )
        )
        await connection.execute(
            text(
                "ALTER TABLE conversations ADD COLUMN IF NOT EXISTS created_at "
                "TIMESTAMPTZ NOT NULL DEFAULT now()"
            )
        )
    async with SessionFactory() as session:
        await delete_expired_tokens(session)
        await delete_old_eval_users(session)
    cleanup_task = asyncio.create_task(cleanup_loop())
    wake_order_simulator()
    simulator_task = asyncio.create_task(run_order_simulator())
    try:
        async with mcp.session_manager.run():
            yield
    finally:
        cleanup_task.cancel()
        simulator_task.cancel()
        try:
            await cleanup_task
        except asyncio.CancelledError:
            pass
        try:
            await simulator_task
        except asyncio.CancelledError:
            pass
        await engine.dispose()


app = FastAPI(title="Twiggy Genie", lifespan=lifespan)
app.add_middleware(
    CORSMiddleware,
    allow_origins=[FRONTEND_URL],
    allow_methods=["GET", "POST", "PATCH", "PUT", "DELETE", "OPTIONS"],
    allow_headers=["Authorization", "Content-Type"],
)
app.include_router(router)


@app.get("/health")
async def health() -> dict[str, str]:
    """Returns the process health status."""
    return {"status": "ok"}


@app.get("/ready")
async def ready() -> dict[str, str]:
    """Returns readiness after confirming the database accepts a query."""
    async with engine.connect() as connection:
        await connection.execute(text("SELECT 1"))
    return {"status": "ready"}


app.mount("/", mcp_http_app)
