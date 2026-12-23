"""
Searches restaurants and returns menu data.
Where it fits       : catalog stage.
Used by             : backend.routes and backend.mcp_server.
Key rules           : catalog results exclude restaurant descriptions.
"""

from decimal import Decimal
from typing import cast

from sqlalchemy import Select, func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from backend.guardrails import check_dish_eligibility, estimate_eta
from backend.models import Dish, Restaurant, User
from backend.schemas import ALLOWED_CITIES, CatalogDish, Diet, RestaurantCatalog

MAX_RESTAURANTS = 5
MAX_DISHES_PER_RESTAURANT = 3
CITY_ALIASES = {"bangalore": "Bengaluru", "banglore": "Bengaluru"}


def normalize_city(city: str) -> str:
    """Returns a supported canonical city name or rejects an unknown location."""
    normalized = city.strip().casefold()
    normalized = CITY_ALIASES.get(normalized, normalized).casefold()
    for supported_city in ALLOWED_CITIES:
        if supported_city.casefold() == normalized:
            return supported_city
    raise ValueError(f"Unsupported city: {city}")


async def city_average(session: AsyncSession, city: str) -> tuple[float, float]:
    """Returns the average restaurant coordinates for one city."""
    statement = select(func.avg(Restaurant.lat), func.avg(Restaurant.lng)).where(
        Restaurant.city == city
    )
    latitude, longitude = (await session.execute(statement)).one()
    return float(latitude or 0), float(longitude or 0)


def catalog_dish(
    dish: Dish,
    restaurant: Restaurant,
    user: User,
    average_lat: float,
    average_lng: float,
    allowed: bool,
    reason: str | None,
) -> CatalogDish:
    """Builds a menu item without exposing unrelated restaurant fields."""
    eta, estimated = estimate_eta(
        dish.prep_minutes,
        restaurant.lat,
        restaurant.lng,
        user.lat,
        user.lng,
        average_lat,
        average_lng,
    )
    return CatalogDish(
        id=dish.id,
        restaurant_id=dish.restaurant_id,
        name=dish.name,
        veg_type=dish.veg_type,
        jain_friendly=dish.jain_friendly,
        spice_level=dish.spice_level,
        allergens=dish.allergens,
        price=dish.price,
        prep_minutes=dish.prep_minutes,
        rating=dish.rating,
        allowed=allowed,
        reason=reason,
        eta_minutes=eta,
        eta_is_estimate=estimated,
    )


def restaurant_result(
    restaurant: Restaurant,
    dishes: list[CatalogDish],
) -> RestaurantCatalog:
    """Builds a safe restaurant response from its matching menu items."""
    return RestaurantCatalog(
        id=restaurant.id,
        name=restaurant.name,
        city=restaurant.city,
        cuisine=restaurant.cuisine,
        lat=restaurant.lat,
        lng=restaurant.lng,
        rating=restaurant.rating,
        open_hours=restaurant.open_hours,
        is_open=restaurant.is_open,
        price_band=restaurant.price_band,
        eta_minutes=max((dish.eta_minutes for dish in dishes), default=0),
        eta_is_estimate=any(dish.eta_is_estimate for dish in dishes),
        dishes=dishes,
    )


def restaurant_query(
    city: str,
    text: str | None,
    cuisine: str | None,
    price_band: int | None,
    min_rating: float | None,
) -> tuple[Select[tuple[Restaurant]], str | None]:
    """Builds indexed restaurant filters and remembers direct text matches."""
    statement = select(Restaurant)
    statement = statement.where(Restaurant.city == city)
    if cuisine:
        statement = statement.where(Restaurant.cuisine.ilike(f"%{cuisine.strip()}%"))
    if price_band is not None:
        statement = statement.where(Restaurant.price_band == price_band)
    if min_rating is not None:
        statement = statement.where(Restaurant.rating >= min_rating)
    search_text = text.strip() if text else None
    if search_text:
        pattern = f"%{search_text}%"
        dish_restaurant_ids = select(Dish.restaurant_id).where(Dish.name.ilike(pattern))
        direct_name = Restaurant.name.ilike(pattern)
        direct_cuisine = Restaurant.cuisine.ilike(pattern)
        statement = statement.where(
            or_(direct_name, direct_cuisine, Restaurant.id.in_(dish_restaurant_ids))
        )
    statement = statement.order_by(Restaurant.rating.desc(), Restaurant.id)
    return statement, search_text


async def search_restaurants(
    session: AsyncSession,
    user: User,
    text: str | None = None,
    cuisine: str | None = None,
    price_band: int | None = None,
    max_price: Decimal | None = None,
    min_rating: float | None = None,
    max_eta: int | None = None,
    diet: Diet | None = None,
    excluded_allergens: list[str] | None = None,
    min_spice: int | None = None,
    city: str | None = None,
    include_unavailable: bool = False,
) -> list[RestaurantCatalog]:
    """Returns safe matches, or matching blocked dishes when explicitly requested."""
    requested_city = city or user.city
    if not requested_city:
        raise ValueError("Choose a city or save one in your profile before searching.")
    search_city = normalize_city(requested_city)
    statement, search_text = restaurant_query(search_city, text, cuisine, price_band, min_rating)
    restaurants = list((await session.scalars(statement)).all())
    if not restaurants:
        return []
    restaurant_ids = [restaurant.id for restaurant in restaurants]
    dish_statement = select(Dish).where(Dish.restaurant_id.in_(restaurant_ids))
    if max_price is not None:
        dish_statement = dish_statement.where(Dish.price <= max_price)
    if min_spice is not None:
        dish_statement = dish_statement.where(Dish.spice_level >= min_spice)
    dish_statement = dish_statement.order_by(Dish.rating.desc(), Dish.id)
    dishes_by_restaurant: dict[str, list[Dish]] = {
        restaurant_id: [] for restaurant_id in restaurant_ids
    }
    for dish in (await session.scalars(dish_statement)).all():
        dishes_by_restaurant[dish.restaurant_id].append(dish)

    results: list[RestaurantCatalog] = []
    city_averages: dict[str, tuple[float, float]] = {}
    for restaurant in restaurants:
        average = city_averages.get(restaurant.city)
        if average is None:
            average = await city_average(session, restaurant.city)
            city_averages[restaurant.city] = average
        restaurant_matches_text = bool(
            search_text
            and (
                search_text.casefold() in restaurant.name.casefold()
                or search_text.casefold() in restaurant.cuisine.casefold()
            )
        )
        matching_dishes: list[CatalogDish] = []
        for dish in dishes_by_restaurant[restaurant.id]:
            if search_text and not restaurant_matches_text:
                if search_text.casefold() not in dish.name.casefold():
                    continue
            allowed, reason = check_dish_eligibility(
                dish,
                restaurant,
                cast(Diet, user.diet),
                user.allergens,
                requested_diet=diet,
                requested_allergens=excluded_allergens,
                max_price=max_price,
            )
            if not allowed and not include_unavailable:
                continue
            item = catalog_dish(dish, restaurant, user, *average, allowed, reason)
            if max_eta is not None and item.eta_minutes > max_eta:
                continue
            matching_dishes.append(item)
            if len(matching_dishes) == MAX_DISHES_PER_RESTAURANT:
                break
        if matching_dishes:
            results.append(restaurant_result(restaurant, matching_dishes))
        if len(results) == MAX_RESTAURANTS:
            break
    return results


async def get_restaurant_menu(
    session: AsyncSession,
    user: User,
    restaurant_id: str,
) -> RestaurantCatalog | None:
    """Returns a restaurant menu with every dish's eligibility reason."""
    restaurant = await session.get(Restaurant, restaurant_id)
    if restaurant is None:
        return None
    statement = select(Dish).where(Dish.restaurant_id == restaurant_id).order_by(Dish.id)
    dishes = list((await session.scalars(statement)).all())
    average = await city_average(session, restaurant.city)
    menu_items: list[CatalogDish] = []
    for dish in dishes:
        allowed, reason = check_dish_eligibility(
            dish, restaurant, cast(Diet, user.diet), user.allergens
        )
        menu_items.append(catalog_dish(dish, restaurant, user, *average, allowed, reason))
    return restaurant_result(restaurant, menu_items)
