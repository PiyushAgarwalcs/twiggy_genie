"""
Defines the REST API routes.
Where it fits       : API boundary.
Used by             : backend.main.
Key rules           : routes validate input and delegate business rules.
"""

from secrets import token_hex
from typing import Annotated, cast

from fastapi import APIRouter, Depends, HTTPException, Request
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from backend.auth import (
    AUTH_RATE,
    EVAL_RATE,
    authenticate_token,
    enforce_rate_limit,
    hash_password,
    issue_token,
    verify_password,
)
from backend.database import get_session
from backend.models import User
from backend.schemas import (
    ALLOWED_ALLERGENS,
    ALLOWED_CITIES,
    Diet,
    EvalTokenRequest,
    LoginRequest,
    OptionsResponse,
    ProfileUpdate,
    SignupRequest,
    TokenResponse,
    UserResponse,
)

router = APIRouter()
COMMON_AUTH_FAILURE = "Invalid email or password"


def public_user(user: User) -> UserResponse:
    """Builds a response containing only public profile fields."""
    return UserResponse(
        id=user.id,
        email=user.email,
        address=user.address,
        city=user.city,
        lat=user.lat,
        lng=user.lng,
        diet=cast(Diet, user.diet),
        allergens=user.allergens,
        budget=user.budget,
    )


async def request_user(
    request: Request,
    session: AsyncSession,
    access_point: str,
) -> User:
    """Authenticates the bearer token for the kinds allowed by a route."""
    authorization = request.headers.get("authorization", "")
    scheme, _, raw_token = authorization.partition(" ")
    if scheme.lower() != "bearer" or not raw_token:
        raise HTTPException(status_code=401, detail="Bearer token required")
    user, _ = await authenticate_token(session, raw_token, access_point)
    return user


@router.post("/api/auth/signup", response_model=TokenResponse, status_code=201)
async def signup(
    body: SignupRequest,
    request: Request,
    session: Annotated[AsyncSession, Depends(get_session)],
) -> TokenResponse:
    """Creates an account and returns its web token."""
    enforce_rate_limit(request, "signup", AUTH_RATE)
    existing = await session.scalar(select(User.id).where(User.email == body.email))
    if existing is not None:
        raise HTTPException(status_code=409, detail="An account with this email already exists")
    user = User(email=body.email, password_hash=hash_password(body.password))
    session.add(user)
    await session.flush()
    token, expires_at = await issue_token(session, user.id, "web")
    await session.commit()
    return TokenResponse(token=token, kind="web", expires_at=expires_at.isoformat())


@router.post("/api/auth/login", response_model=TokenResponse)
async def login(
    body: LoginRequest,
    request: Request,
    session: Annotated[AsyncSession, Depends(get_session)],
) -> TokenResponse:
    """Checks credentials and returns a new web token."""
    enforce_rate_limit(request, "login", AUTH_RATE)
    user = await session.scalar(select(User).where(User.email == body.email))
    if user is None or not verify_password(body.password, user.password_hash):
        raise HTTPException(status_code=401, detail=COMMON_AUTH_FAILURE)
    token, expires_at = await issue_token(session, user.id, "web")
    await session.commit()
    return TokenResponse(token=token, kind="web", expires_at=expires_at.isoformat())


@router.get("/api/users/me", response_model=UserResponse)
async def get_profile(
    request: Request,
    session: Annotated[AsyncSession, Depends(get_session)],
) -> UserResponse:
    """Returns the profile for the authenticated web or eval user."""
    user = await request_user(request, session, "rest")
    return public_user(user)


@router.patch("/api/users/me", response_model=UserResponse)
async def update_profile(
    body: ProfileUpdate,
    request: Request,
    session: Annotated[AsyncSession, Depends(get_session)],
) -> UserResponse:
    """Updates only the signed-in web user's supplied profile fields."""
    user = await request_user(request, session, "profile_update")
    changes = body.model_dump(exclude_unset=True)
    for field_name, value in changes.items():
        setattr(user, field_name, value)
    await session.commit()
    await session.refresh(user)
    return public_user(user)


@router.post("/api/auth/tokens", response_model=TokenResponse, status_code=201)
async def create_mcp_token(
    request: Request,
    session: Annotated[AsyncSession, Depends(get_session)],
) -> TokenResponse:
    """Creates a 30-day MCP token for a signed-in web user."""
    user = await request_user(request, session, "mcp_token_create")
    token, expires_at = await issue_token(session, user.id, "mcp")
    await session.commit()
    return TokenResponse(token=token, kind="mcp", expires_at=expires_at.isoformat())


@router.get("/api/options", response_model=OptionsResponse)
async def options() -> OptionsResponse:
    """Returns the supported profile values used by the web forms."""
    return OptionsResponse(
        diets=["veg", "eggetarian", "nonveg", "jain"],
        allergens=list(ALLOWED_ALLERGENS),
        cities=list(ALLOWED_CITIES),
    )


@router.post("/api/eval/token", response_model=TokenResponse, status_code=201)
async def create_eval_token(
    body: EvalTokenRequest,
    request: Request,
    session: Annotated[AsyncSession, Depends(get_session)],
) -> TokenResponse:
    """Creates a fresh evaluation user and 24-hour eval token."""
    enforce_rate_limit(request, "eval", EVAL_RATE)
    email = f"eval-{token_hex(16)}@twiggy.invalid"
    user = User(
        email=email,
        password_hash=None,
        city=body.city,
        diet=body.diet,
        allergens=body.allergens,
        budget=body.budget,
        is_eval=True,
    )
    session.add(user)
    await session.flush()
    token, expires_at = await issue_token(session, user.id, "eval")
    await session.commit()
    return TokenResponse(token=token, kind="eval", expires_at=expires_at.isoformat())
