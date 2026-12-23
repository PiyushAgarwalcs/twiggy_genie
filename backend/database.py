"""
Creates the asynchronous database engine and session.
Where it fits       : database stage.
Used by             : backend modules that query PostgreSQL.
Key rules           : pooled connections check liveness before use.
"""

from collections.abc import AsyncIterator

from sqlalchemy.engine import make_url
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from backend.config import DATABASE_URL

database_url = make_url(DATABASE_URL)
database_query = {
    key: value
    for key, value in database_url.query.items()
    if key not in {"channel_binding", "sslmode"}
}
sslmode = database_url.query.get("sslmode")
if sslmode:
    database_query["ssl"] = sslmode
ASYNC_DATABASE_URL = database_url.set(
    drivername="postgresql+asyncpg",
    query=database_query,
)

engine = create_async_engine(
    ASYNC_DATABASE_URL,
    pool_pre_ping=True,
    pool_size=5,
    max_overflow=5,
)
SessionFactory = async_sessionmaker(engine, expire_on_commit=False)


async def get_session() -> AsyncIterator[AsyncSession]:
    """Yields one short-lived database session to a request."""
    async with SessionFactory() as session:
        yield session
