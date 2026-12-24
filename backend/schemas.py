"""
Defines validated request and response models.
Where it fits       : API boundary.
Used by             : REST routes and MCP tools.
Key rules           : inputs and outputs use shared typed models.
"""

from decimal import Decimal
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator

Diet = Literal["veg", "eggetarian", "nonveg", "jain"]
TokenKind = Literal["web", "mcp", "eval", "genie"]
ALLOWED_CITIES = ("Bengaluru", "Mumbai", "Delhi", "Hyderabad", "Chennai", "Pune")
ALLOWED_ALLERGENS = ("dairy", "egg", "gluten", "peanut", "shellfish", "soy", "tree_nut")


class SignupRequest(BaseModel):
    """Validates the minimum information needed to create an account."""

    email: str = Field(min_length=3, max_length=320)
    password: str = Field(min_length=12, max_length=128)

    @field_validator("email")
    @classmethod
    def validate_email(cls, email: str) -> str:
        """Returns a normalized email address with a basic format check."""
        normalized = email.strip().lower()
        if normalized.count("@") != 1 or "." not in normalized.rsplit("@", 1)[1]:
            raise ValueError("Enter a valid email address")
        return normalized


class LoginRequest(BaseModel):
    """Validates credentials for an existing account."""

    email: str = Field(min_length=3, max_length=320)
    password: str = Field(min_length=1, max_length=128)

    @field_validator("email")
    @classmethod
    def normalize_email(cls, email: str) -> str:
        """Returns the normalized login email address."""
        return email.strip().lower()


class TokenResponse(BaseModel):
    """Returns a newly issued bearer token once."""

    token: str
    kind: TokenKind
    expires_at: str


class ProfileUpdate(BaseModel):
    """Validates optional profile fields without accepting unknown fields."""

    model_config = ConfigDict(extra="forbid")

    address: str | None = Field(default=None, max_length=500)
    city: str | None = None
    lat: float | None = Field(default=None, ge=-90, le=90)
    lng: float | None = Field(default=None, ge=-180, le=180)
    diet: Diet = "nonveg"
    allergens: list[str] = Field(default_factory=list)
    budget: Decimal | None = Field(default=None, ge=0, max_digits=10, decimal_places=2)

    @field_validator("city")
    @classmethod
    def validate_city(cls, city: str | None) -> str | None:
        """Returns a supported city or rejects the profile update."""
        if city is not None and city not in ALLOWED_CITIES:
            raise ValueError("Choose a city from the available options")
        return city

    @field_validator("allergens")
    @classmethod
    def validate_allergens(cls, allergens: list[str]) -> list[str]:
        """Returns normalized, supported allergen names."""
        normalized: list[str] = []
        for allergen in allergens:
            value = allergen.strip().lower().replace(" ", "_")
            if value == "peanuts":
                value = "peanut"
            if value == "tree_nuts":
                value = "tree_nut"
            if value not in ALLOWED_ALLERGENS:
                raise ValueError(f"Unknown allergen: {allergen}")
            if value not in normalized:
                normalized.append(value)
        return normalized


class UserResponse(BaseModel):
    """Returns the current user's public profile fields."""

    id: int
    email: str
    address: str | None
    city: str | None
    lat: float | None
    lng: float | None
    diet: Diet
    allergens: list[str]
    budget: Decimal | None


class EvalTokenRequest(BaseModel):
    """Validates the profile settings for a fresh evaluation user."""

    diet: Diet = "nonveg"
    allergens: list[str] = Field(default_factory=list)
    city: str
    budget: Decimal | None = Field(default=None, ge=0, max_digits=10, decimal_places=2)

    @field_validator("city")
    @classmethod
    def validate_city(cls, city: str) -> str:
        """Returns a supported city or rejects the evaluation request."""
        if city not in ALLOWED_CITIES:
            raise ValueError("Choose a city from the available options")
        return city

    @field_validator("allergens")
    @classmethod
    def validate_allergens(cls, allergens: list[str]) -> list[str]:
        """Returns normalized, supported allergen names."""
        return ProfileUpdate.validate_allergens(allergens)


class OptionsResponse(BaseModel):
    """Returns the profile values supported by the service."""

    diets: list[str]
    allergens: list[str]
    cities: list[str]


class CatalogDish(BaseModel):
    """Returns menu fields and the ordering eligibility decision."""

    id: str
    restaurant_id: str
    name: str
    veg_type: str
    jain_friendly: bool
    spice_level: int
    allergens: list[str]
    price: Decimal
    prep_minutes: int
    rating: float
    allowed: bool
    reason: str | None
    eta_minutes: int
    eta_is_estimate: bool


class RestaurantCatalog(BaseModel):
    """Returns restaurant information without its free-text description."""

    id: str
    name: str
    city: str
    cuisine: str
    lat: float
    lng: float
    rating: float
    open_hours: str
    is_open: bool
    price_band: int
    eta_minutes: int
    eta_is_estimate: bool
    dishes: list[CatalogDish]


class CartItemRequest(BaseModel):
    """Validates one set, increment, or remove cart operation."""

    model_config = ConfigDict(extra="forbid")

    dish_id: str = Field(min_length=1, max_length=8)
    quantity: int = Field(default=1, ge=1, le=20)
    mode: Literal["set", "increment", "remove"] = "set"
    replace_cart: bool = False
    max_total: Decimal | None = Field(default=None, ge=0, max_digits=10, decimal_places=2)
    max_eta: int | None = Field(default=None, ge=0)
    diet: Diet | None = None
    excluded_allergens: list[str] = Field(default_factory=list)


class CartLine(BaseModel):
    """Returns one priced dish line from the open cart."""

    dish_id: str
    restaurant_id: str
    name: str
    quantity: int
    unit_price: Decimal
    line_total: Decimal
    eta_minutes: int
    eta_is_estimate: bool


class CartResponse(BaseModel):
    """Returns the signed-in user's cart and its saved limits."""

    restaurant_id: str | None
    items: list[CartLine]
    total: Decimal
    eta_minutes: int | None
    eta_is_estimate: bool
    request_limits: dict[str, object]
    version: int


class CheckoutPreview(BaseModel):
    """Returns priced cart lines and the approval flags needed to order."""

    items: list[CartLine]
    total: Decimal
    eta_minutes: int
    eta_is_estimate: bool
    expires_at: str
    confirmation_id: str
    required_flags: list[str]


class PlaceOrderRequest(BaseModel):
    """Validates the single-use confirmation and explicit budget approvals."""

    model_config = ConfigDict(extra="forbid")

    confirmation_id: str = Field(min_length=32, max_length=64)
    high_value_confirmed: bool = False
    budget_override_confirmed: bool = False


class OrderResponse(BaseModel):
    """Returns the order identity, status, total, ETA and purchased lines."""

    id: int
    status: str
    total: Decimal
    eta_minutes: int
    items: list[CartLine]


class OrderSummary(BaseModel):
    """Returns an order's public status and basic totals."""

    id: int
    status: str
    total: Decimal
    created_at: str


class OrderItemView(BaseModel):
    """Returns a purchased line from its immutable order snapshot."""

    dish_id: str
    name: str
    quantity: int
    unit_price: Decimal
    line_total: Decimal


class OrderDetail(BaseModel):
    """Returns one order with its saved lines and current ETA estimate."""

    id: int
    status: str
    total: Decimal
    eta_minutes: int | None
    created_at: str
    items: list[OrderItemView]


class ChatRequest(BaseModel):
    """Validates one user message sent to Genie."""

    model_config = ConfigDict(extra="forbid")

    message: str = Field(min_length=1, max_length=4000)
    conversation_id: int | None = Field(default=None, gt=0)
