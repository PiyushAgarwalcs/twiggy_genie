"""
Creates the FastAPI application and exposes health checks.
Where it fits       : backend entry point.
Used by             : the ASGI server and backend tests.
Key rules           : readiness includes a live database check.
"""

from fastapi import FastAPI
from sqlalchemy import text
from sqlalchemy.ext.asyncio import create_async_engine

from backend.config import DATABASE_URL

app = FastAPI(title="Twiggy Genie")
engine = create_async_engine(DATABASE_URL, pool_pre_ping=True)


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
