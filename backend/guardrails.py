"""
Checks ordering eligibility and estimates delivery time.
Where it fits       : ordering rules stage.
Used by             : backend.catalog, backend.cart, and backend.checkout.
Key rules           : diet, allergens, availability, budget, and ETA rules apply centrally.
"""

from datetime import datetime, time, timedelta, timezone
from decimal import Decimal
from math import asin, ceil, cos, radians, sin, sqrt

from backend.config import OPENING_HOURS_CHECK_ENABLED
from backend.models import Dish, Restaurant
from backend.schemas import ALLOWED_ALLERGENS, Diet

DIET_TYPES: dict[str, set[str]] = {
    "veg": {"veg"},
    "eggetarian": {"veg", "egg"},
    "nonveg": {"veg", "egg", "nonveg"},
    "jain": {"veg"},
}
DIET_RANK = {"veg": 0, "eggetarian": 1, "nonveg": 2}
IST = timezone(timedelta(hours=5, minutes=30), name="IST")
EARTH_RADIUS_KM = 6371.0088
TRAVEL_SPEED_KM_PER_HOUR = 20


def normalize_allergens(allergens: list[str]) -> set[str]:
    """Normalizes supported allergen names or rejects unknown names."""
    normalized: set[str] = set()
    for allergen in allergens:
        value = allergen.strip().lower().replace(" ", "_")
        if value == "peanuts":
            value = "peanut"
        if value in {"tree_nuts", "treenuts"}:
            value = "tree_nut"
        if value not in ALLOWED_ALLERGENS:
            raise ValueError(f"Unknown allergen: {allergen}")
        normalized.add(value)
    return normalized


def stricter_diet(first: Diet | None, second: Diet | None) -> Diet | None:
    """Returns the more restrictive supported diet without loosening either one."""
    if first is None:
        return second
    if second is None:
        return first
    if first == "jain" or second == "jain":
        return "jain"
    return first if DIET_RANK[first] <= DIET_RANK[second] else second


def opening_hours_allow_order(restaurant: Restaurant, current_time: datetime) -> bool:
    """Checks a restaurant's local opening window, including overnight hours."""
    try:
        opening_text, closing_text = restaurant.open_hours.split("-", maxsplit=1)
        opening = time.fromisoformat(opening_text)
        closing = time.fromisoformat(closing_text)
    except ValueError:
        return False
    local_time = current_time.astimezone(IST).time().replace(tzinfo=None)
    if opening < closing:
        return opening <= local_time < closing
    return local_time >= opening or local_time < closing


def check_dish_eligibility(
    dish: Dish,
    restaurant: Restaurant,
    diet: Diet,
    allergens: list[str],
    requested_diet: Diet | None = None,
    requested_allergens: list[str] | None = None,
    max_price: Decimal | None = None,
    current_time: datetime | None = None,
) -> tuple[bool, str | None]:
    """Returns whether the dish is orderable and the first blocking reason."""
    if not restaurant.is_open:
        return False, "restaurant is closed"
    diets = [diet]
    if requested_diet is not None:
        diets.append(requested_diet)
    for selected_diet in diets:
        if selected_diet not in DIET_TYPES:
            raise ValueError(f"Unknown diet: {selected_diet}")
        if dish.veg_type not in DIET_TYPES[selected_diet]:
            return False, f"dish does not meet the {selected_diet} diet"
        if selected_diet == "jain" and not dish.jain_friendly:
            return False, "dish is not Jain-friendly"

    excluded = normalize_allergens(allergens)
    if requested_allergens:
        excluded.update(normalize_allergens(requested_allergens))
    dish_allergens = normalize_allergens(dish.allergens)
    conflicts = excluded.intersection(dish_allergens)
    if conflicts:
        return False, f"dish contains excluded allergen: {sorted(conflicts)[0]}"
    if "egg" in excluded and dish.veg_type == "egg":
        return False, "egg allergy excludes egg dishes"
    if max_price is not None and dish.price > max_price:
        return False, "dish exceeds the requested price limit"

    if OPENING_HOURS_CHECK_ENABLED:
        now = current_time or datetime.now(IST)
        if not opening_hours_allow_order(restaurant, now):
            return False, "restaurant is outside opening hours"
    return True, None


def estimate_eta(
    prep_minutes: int,
    restaurant_lat: float,
    restaurant_lng: float,
    user_lat: float | None,
    user_lng: float | None,
    city_average_lat: float,
    city_average_lng: float,
) -> tuple[int, bool]:
    """Returns prep plus straight-line travel minutes and whether it is estimated."""
    if user_lat is None or user_lng is None:
        destination_lat = city_average_lat
        destination_lng = city_average_lng
        use_estimate = True
    else:
        destination_lat = user_lat
        destination_lng = user_lng
        use_estimate = False
    latitude_delta = radians(destination_lat - restaurant_lat)
    longitude_delta = radians(destination_lng - restaurant_lng)
    first_latitude = radians(restaurant_lat)
    second_latitude = radians(destination_lat)
    haversine = (
        sin(latitude_delta / 2) ** 2
        + cos(first_latitude) * cos(second_latitude) * sin(longitude_delta / 2) ** 2
    )
    distance_km = 2 * EARTH_RADIUS_KM * asin(sqrt(haversine))
    travel_minutes = ceil(distance_km / TRAVEL_SPEED_KM_PER_HOUR * 60)
    return prep_minutes + travel_minutes, use_estimate
