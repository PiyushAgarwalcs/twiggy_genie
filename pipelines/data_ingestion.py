"""
Loads the project dataset into the database.
Where it fits       : data ingestion stage.
Used by             : command line invocation.
Key rules           : preserves source IDs and can be run more than once.
"""

import asyncio
import json
from pathlib import Path

from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncConnection

from backend.database import engine
from backend.models import Base, Dish, Restaurant

DATA_DIRECTORY = Path(__file__).resolve().parents[1] / "data"
CHUNK_SIZE = 500


def load_records(file_name: str) -> list[dict[str, object]]:
    """Loads a JSON array of row objects from the data directory."""
    path = DATA_DIRECTORY / file_name
    with path.open(encoding="utf-8") as file:
        payload = json.load(file)
    if not isinstance(payload, list):
        raise ValueError(f"{file_name} must contain a JSON array")
    records: list[dict[str, object]] = []
    for record in payload:
        if not isinstance(record, dict):
            raise ValueError(f"{file_name} contains a non-object row")
        records.append(record)
    return records


async def upsert_restaurants(connection: AsyncConnection, rows: list[dict[str, object]]) -> None:
    """Inserts or updates restaurants in bounded batches."""
    for offset in range(0, len(rows), CHUNK_SIZE):
        statement = insert(Restaurant).values(rows[offset : offset + CHUNK_SIZE])
        await connection.execute(
            statement.on_conflict_do_update(
                index_elements=[Restaurant.id],
                set_={
                    "name": statement.excluded.name,
                    "city": statement.excluded.city,
                    "cuisine": statement.excluded.cuisine,
                    "description": statement.excluded.description,
                    "lat": statement.excluded.lat,
                    "lng": statement.excluded.lng,
                    "rating": statement.excluded.rating,
                    "open_hours": statement.excluded.open_hours,
                    "is_open": statement.excluded.is_open,
                    "price_band": statement.excluded.price_band,
                },
            )
        )


async def upsert_dishes(connection: AsyncConnection, rows: list[dict[str, object]]) -> None:
    """Inserts or updates dishes in bounded batches."""
    for offset in range(0, len(rows), CHUNK_SIZE):
        statement = insert(Dish).values(rows[offset : offset + CHUNK_SIZE])
        await connection.execute(
            statement.on_conflict_do_update(
                index_elements=[Dish.id],
                set_={
                    "restaurant_id": statement.excluded.restaurant_id,
                    "name": statement.excluded.name,
                    "veg_type": statement.excluded.veg_type,
                    "jain_friendly": statement.excluded.jain_friendly,
                    "spice_level": statement.excluded.spice_level,
                    "allergens": statement.excluded.allergens,
                    "price": statement.excluded.price,
                    "prep_minutes": statement.excluded.prep_minutes,
                    "rating": statement.excluded.rating,
                },
            )
        )


async def ingest_data() -> None:
    """Loads restaurants before dishes in one transaction."""
    restaurants = load_records("restaurants.json")
    dishes = load_records("dishes.json")
    async with engine.begin() as connection:
        await connection.run_sync(Base.metadata.create_all)
        await upsert_restaurants(connection, restaurants)
        await upsert_dishes(connection, dishes)
    print(f"Loaded {len(restaurants)} restaurants and {len(dishes)} dishes.")


def main() -> None:
    """Runs the asynchronous ingestion pipeline."""
    asyncio.run(ingest_data())


if __name__ == "__main__":
    main()
