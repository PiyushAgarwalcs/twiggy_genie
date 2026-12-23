"""
Checks ingested data counts, relationships, and source matches.
Where it fits       : data checks stage.
Used by             : command line invocation.
Key rules           : reports and fails on invalid dataset state.
"""

import asyncio
import csv
import json
from pathlib import Path

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from backend.database import SessionFactory
from backend.models import Dish, Restaurant

DATA_DIRECTORY = Path(__file__).resolve().parents[1] / "data"
EXPECTED_RESTAURANTS = 120
EXPECTED_DISHES = 3000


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


def csv_value(value: str, reference: object) -> object:
    """Converts a CSV cell using the corresponding JSON value's type."""
    if isinstance(reference, bool):
        normalized = value.casefold()
        if normalized not in {"true", "false"}:
            raise ValueError(f"Invalid boolean value: {value}")
        return normalized == "true"
    if isinstance(reference, int):
        return int(value)
    if isinstance(reference, float):
        return float(value)
    if isinstance(reference, list):
        return [] if not value else value.split(";")
    return value


def check_csv_matches_json(stem: str) -> str | None:
    """Returns a concise error when a CSV file differs from its JSON source."""
    json_rows = load_records(f"{stem}.json")
    with (DATA_DIRECTORY / f"{stem}.csv").open(encoding="utf-8", newline="") as file:
        reader = csv.DictReader(file)
        csv_rows = list(reader)
        headers = reader.fieldnames
    if not headers or set(headers) != set(json_rows[0]):
        return f"{stem}: CSV columns do not match JSON fields"
    if len(csv_rows) != len(json_rows):
        return f"{stem}: CSV has {len(csv_rows)} rows; JSON has {len(json_rows)}"
    json_by_id = {str(row["id"]): row for row in json_rows}
    csv_by_id = {str(row["id"]): row for row in csv_rows if row.get("id") is not None}
    if json_by_id.keys() != csv_by_id.keys():
        return f"{stem}: CSV and JSON IDs differ"
    for identifier, expected in json_by_id.items():
        raw_row = csv_by_id[identifier]
        try:
            actual = {
                field: csv_value(raw_row[field], expected[field])
                for field in headers
                if raw_row.get(field) is not None
            }
        except (TypeError, ValueError) as error:
            return f"{stem}: invalid CSV value for {identifier}: {error}"
        if actual != expected:
            differing_fields = sorted(
                field for field in expected if actual.get(field) != expected[field]
            )
            return f"{stem}: row {identifier} differs in {', '.join(differing_fields)}"
    return None


async def database_errors(session: AsyncSession) -> list[str]:
    """Checks database counts, dataset IDs, and dish restaurant references."""
    errors: list[str] = []
    restaurant_count = int(await session.scalar(select(func.count()).select_from(Restaurant)) or 0)
    dish_count = int(await session.scalar(select(func.count()).select_from(Dish)) or 0)
    if restaurant_count != EXPECTED_RESTAURANTS:
        errors.append(
            f"Database has {restaurant_count} restaurants; expected {EXPECTED_RESTAURANTS}"
        )
    if dish_count != EXPECTED_DISHES:
        errors.append(f"Database has {dish_count} dishes; expected {EXPECTED_DISHES}")

    restaurant_ids = set((await session.scalars(select(Restaurant.id))).all())
    dish_ids = set((await session.scalars(select(Dish.id))).all())
    expected_restaurant_ids = {str(row["id"]) for row in load_records("restaurants.json")}
    expected_dish_ids = {str(row["id"]) for row in load_records("dishes.json")}
    if restaurant_ids != expected_restaurant_ids:
        errors.append("Database restaurant IDs do not match restaurants.json")
    if dish_ids != expected_dish_ids:
        errors.append("Database dish IDs do not match dishes.json")

    orphan_count = int(
        await session.scalar(
            select(func.count())
            .select_from(Dish)
            .outerjoin(Restaurant, Dish.restaurant_id == Restaurant.id)
            .where(Restaurant.id.is_(None))
        )
        or 0
    )
    if orphan_count:
        errors.append(f"Database has {orphan_count} dishes without a restaurant")
    return errors


async def check_data() -> None:
    """Checks source consistency and the current database contents."""
    errors = [
        error
        for stem in ("restaurants", "dishes")
        if (error := check_csv_matches_json(stem)) is not None
    ]
    async with SessionFactory() as session:
        errors.extend(await database_errors(session))
    if errors:
        for error in errors:
            print(f"ERROR: {error}")
        raise SystemExit(1)
    print("Data checks passed: 120 restaurants, 3,000 dishes, no orphans, CSV matches JSON.")


def main() -> None:
    """Runs the asynchronous data checks."""
    asyncio.run(check_data())


if __name__ == "__main__":
    main()
