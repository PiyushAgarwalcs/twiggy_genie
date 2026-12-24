"""Conversation storage and ownership checks for the chat interface."""

from typing import cast

from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncSession

from backend.models import Conversation, Message


async def owned_conversation(
    session: AsyncSession, user_id: int, conversation_id: int
) -> Conversation | None:
    """Find a conversation belonging to the signed-in user."""
    return cast(
        Conversation | None,
        await session.scalar(
            select(Conversation).where(
                Conversation.id == conversation_id, Conversation.user_id == user_id
            )
        ),
    )


async def latest_conversation(session: AsyncSession, user_id: int) -> Conversation | None:
    """Find the most recently updated conversation for legacy clients."""
    return cast(
        Conversation | None,
        await session.scalar(
            select(Conversation)
            .where(Conversation.user_id == user_id)
            .order_by(Conversation.updated_at.desc(), Conversation.id.desc())
            .limit(1)
        ),
    )


def conversation_summary(conversation: Conversation) -> dict[str, object]:
    """Return public conversation metadata without exposing agent state."""
    return {
        "id": conversation.id,
        "title": conversation.title,
        "created_at": conversation.created_at.isoformat(),
        "updated_at": conversation.updated_at.isoformat(),
    }


async def conversation_detail(
    session: AsyncSession, conversation: Conversation
) -> dict[str, object]:
    """Return the visible messages and metadata for an owned conversation."""
    messages = await session.scalars(
        select(Message).where(Message.conversation_id == conversation.id).order_by(Message.id)
    )
    return {
        **conversation_summary(conversation),
        "messages": [
            {"role": row.role, "content": row.content, "tool_trace": row.tool_trace}
            for row in messages
            if row.role in {"user", "assistant"}
        ],
    }


async def clear_conversation(session: AsyncSession, conversation: Conversation) -> None:
    """Remove messages and all conversational context while retaining the chat."""
    await session.execute(delete(Message).where(Message.conversation_id == conversation.id))
    conversation.state = {}
    conversation.title = "New chat"
    await session.commit()


def title_from_message(message: str) -> str:
    """Create a short title from the first user message."""
    title = " ".join(message.split())
    return (title[:57].rstrip() + "…") if len(title) > 60 else title or "New chat"
