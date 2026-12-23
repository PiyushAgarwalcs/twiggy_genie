"""
Handles passwords, user tokens, and authentication policy.
Where it fits       : authentication stage.
Used by             : backend.routes and backend.mcp_server.
Key rules           : identities come from valid tokens and token kinds limit access.
"""

import hashlib
import hmac
import secrets
from datetime import UTC, datetime, timedelta
from typing import Literal, cast

from fastapi import HTTPException, Request, status
from limits import parse
from limits.limits import RateLimitItem
from limits.storage import MemoryStorage
from limits.strategies import MovingWindowRateLimiter
from pwdlib import PasswordHash
from sqlalchemy import delete, select
from sqlalchemy.engine import CursorResult
from sqlalchemy.ext.asyncio import AsyncSession

from backend.models import AuthToken, User

TokenKind = Literal["web", "mcp", "eval", "genie"]
PASSWORD_HASHER = PasswordHash.recommended()
RATE_STORAGE = MemoryStorage()
RATE_LIMITER = MovingWindowRateLimiter(RATE_STORAGE)
AUTH_RATE = parse("10 per minute")
EVAL_RATE = parse("60 per minute")
TOKEN_TTL = {
    "web": timedelta(days=30),
    "mcp": timedelta(days=30),
    "eval": timedelta(hours=24),
    "genie": timedelta(minutes=15),
}
TOKEN_ACCESS = {
    "rest": frozenset({"web", "eval"}),
    "profile_update": frozenset({"web"}),
    "mcp_token_create": frozenset({"web"}),
    "mcp": frozenset({"eval", "mcp", "genie"}),
}


def hash_password(password: str) -> str:
    """Returns an Argon2id hash of a password."""
    return PASSWORD_HASHER.hash(password)


def verify_password(password: str, password_hash: str | None) -> bool:
    """Checks a password and performs a dummy hash verification for unknown users."""
    candidate = password_hash or PASSWORD_HASHER.hash("unusable-password-placeholder")
    return PASSWORD_HASHER.verify(password, candidate) if password_hash else False


def hash_token(token: str) -> str:
    """Returns a SHA-256 digest for a raw bearer token."""
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


def new_token() -> str:
    """Returns a URL-safe bearer token made from 32 random bytes."""
    return secrets.token_urlsafe(32)


async def issue_token(session: AsyncSession, user_id: int, kind: TokenKind) -> tuple[str, datetime]:
    """Stores a token digest and returns its raw value and expiry."""
    token = new_token()
    expires_at = datetime.now(UTC) + TOKEN_TTL[kind]
    session.add(
        AuthToken(user_id=user_id, token_hash=hash_token(token), kind=kind, expires_at=expires_at)
    )
    await session.flush()
    return token, expires_at


def enforce_rate_limit(request: Request, action: str, limit: RateLimitItem) -> None:
    """Raises 429 when an IP exceeds an authentication route limit."""
    client_host = request.client.host if request.client else "unknown"
    if not RATE_LIMITER.hit(limit, f"{action}:{client_host}"):
        raise HTTPException(status_code=429, detail="Too many requests. Try again shortly.")


async def authenticate_token(
    session: AsyncSession,
    raw_token: str,
    access_point: str,
) -> tuple[User, AuthToken]:
    """Returns the token's user after checking route policy and expiry."""
    allowed_kinds = TOKEN_ACCESS.get(access_point)
    if allowed_kinds is None:
        raise ValueError(f"Unknown token access point: {access_point}")
    candidate_hash = hash_token(raw_token)
    token_record = await session.scalar(
        select(AuthToken).where(AuthToken.token_hash == candidate_hash)
    )
    now = datetime.now(UTC)
    if (
        token_record is None
        or not hmac.compare_digest(token_record.token_hash, candidate_hash)
        or token_record.expires_at <= now
    ):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid or expired token",
        )
    if token_record.kind not in allowed_kinds:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="This token kind cannot access this route",
        )
    user = await session.get(User, token_record.user_id)
    if user is None:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid or expired token",
        )
    return user, token_record


async def delete_expired_tokens(session: AsyncSession) -> int:
    """Deletes expired bearer token digests and returns the deleted count."""
    statement = delete(AuthToken).where(AuthToken.expires_at <= datetime.now(UTC))
    result = cast(CursorResult[object], await session.execute(statement))
    await session.commit()
    return result.rowcount or 0


async def delete_old_eval_users(session: AsyncSession) -> int:
    """Deletes evaluation accounts older than seven days with their dependent data."""
    cutoff = datetime.now(UTC) - timedelta(days=7)
    statement = delete(User).where(User.is_eval.is_(True), User.created_at < cutoff)
    result = cast(CursorResult[object], await session.execute(statement))
    await session.commit()
    return result.rowcount or 0
