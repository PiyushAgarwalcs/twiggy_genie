"""
Completes explicit multi-turn approval steps through authenticated MCP.
Where it fits       : agent stage.
Used by             : backend.agent.
Key rules           : only exact new affirmations grant consent; orders use server preview IDs.
"""

from collections.abc import Mapping

from mcp import ClientSession

from backend.agent_rules import (
    advance_order_consent,
    advance_replace_consent,
    consent_is_expired,
    start_order_consent,
    tool_gate,
)


def _result_payload(result: object) -> object:
    """Returns structured MCP data or a compact error payload."""
    content = getattr(result, "content", [])
    structured = getattr(result, "structured_content", None)
    if structured is not None:
        return structured
    return {
        "is_error": bool(getattr(result, "is_error", False)),
        "content": [getattr(item, "text", "") for item in content],
    }


async def handle_pending_consent(
    session: ClientSession,
    state: dict[str, object],
    message: str,
) -> dict[str, object] | None:
    """Returns one safe consent response or None when the model should handle the message."""
    pending_value = state.get("pending_consent")
    if not isinstance(pending_value, dict):
        return None
    pending = pending_value
    kind = pending.get("kind")
    if kind == "place_order" and consent_is_expired(pending):
        state.pop("pending_consent", None)
        preview_result = await session.call_tool("preview_order", {})
        preview = _result_payload(preview_result)
        if isinstance(preview, dict):
            unwrapped = preview.get("result", preview)
            if isinstance(unwrapped, dict):
                replacement = start_order_consent(unwrapped)
                if replacement is not None:
                    state["pending_consent"] = replacement
                    return {
                        "answer": "The old preview expired. Here is a fresh preview; "
                        "reply yes to approve.",
                        "event": "preview",
                        "result": unwrapped,
                    }
        return {
            "answer": "The old preview expired and I could not refresh it. "
            "Please review the cart and try again.",
            "event": "message",
            "result": None,
        }
    if kind == "place_order":
        updated, action = advance_order_consent(pending, message)
        if action == "normal_message":
            return None
        if action == "declined":
            state.pop("pending_consent", None)
            return {"answer": "Okay, I cancelled the pending order.", "event": "message"}
        state["pending_consent"] = updated
        if action != "complete":
            total = str(updated.get("total", ""))
            if action == "high_value_confirmed":
                answer = f"This is ₹{total}, above ₹2,000. Reply yes to confirm again."
            else:
                answer = (
                    f"This is over your budget at ₹{total}. "
                    "Reply yes to approve this budget override."
                )
            return {"answer": answer, "event": "message"}
        allowed, arguments = tool_gate("place_order", {}, state, 0)
        if not allowed:
            state.pop("pending_consent", None)
            return {
                "answer": "I could not verify the approval. "
                "Please ask me to preview the order again.",
                "event": "message",
            }
        result = _result_payload(await session.call_tool("place_order", arguments))
        state.pop("pending_consent", None)
        if _is_error(result):
            refreshed = await _refresh_preview(session, state)
            if refreshed is not None:
                return refreshed
        return {
            "answer": "The order was placed."
            if not _is_error(result)
            else "The order was not placed. The preview may be stale; please review the cart.",
            "event": "order",
            "result": result,
        }
    if kind == "replace_cart":
        updated, action = advance_replace_consent(pending, message)
        if action == "normal_message":
            return None
        if action == "declined":
            state.pop("pending_consent", None)
            return {"answer": "Okay, I kept your current cart.", "event": "message"}
        state["pending_consent"] = updated
        arguments = {
            "dish_id": updated.get("dish_id"),
            "quantity": updated.get("quantity", 1),
            "mode": "set",
            "replace_cart": True,
        }
        allowed, safe_arguments = tool_gate("add_to_cart", arguments, state, 0)
        if not allowed:
            state.pop("pending_consent", None)
            return {
                "answer": "I could not verify the cart switch. Please search for that dish again.",
                "event": "message",
            }
        result = _result_payload(await session.call_tool("add_to_cart", safe_arguments))
        state.pop("pending_consent", None)
        return {
            "answer": "I switched the cart to the new restaurant."
            if not _is_error(result)
            else "I could not switch the cart. Please review it and try again.",
            "event": "cart",
            "result": result,
        }
    return None


def _is_error(result: object) -> bool:
    """Checks whether the MCP tool returned its standard error wrapper."""
    if isinstance(result, Mapping):
        return result.get("is_error") is True
    return False


async def _refresh_preview(
    session: ClientSession, state: dict[str, object]
) -> dict[str, object] | None:
    """Gets a new preview after a stale or rejected order confirmation."""
    preview_result = await session.call_tool("preview_order", {})
    preview = _result_payload(preview_result)
    if not isinstance(preview, dict) or _is_error(preview):
        return None
    unwrapped = preview.get("result", preview)
    if not isinstance(unwrapped, dict):
        return None
    replacement = start_order_consent(unwrapped)
    if replacement is None:
        return None
    state["pending_consent"] = replacement
    return {
        "answer": "The order could not use that preview. Here is the current preview; "
        "reply yes to approve it.",
        "event": "preview",
        "result": unwrapped,
    }
