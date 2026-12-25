"""
Applies Genie tool-call safety checks independent of model output.
Where it fits       : agent stage.
Used by             : backend.agent and agent tests.
Key rules           : tool calls are capped and dishes must come from recent results or the cart.
"""

import re
from collections.abc import Mapping
from datetime import UTC, datetime

TOOL_CALL_LIMIT = 8
RECENT_RESULT_LIFETIME = 24 * 60 * 60
PLAIN_AFFIRMATIONS = frozenset(
    {
        "yes",
        "y",
        "yeah",
        "yep",
        "yes please",
        "confirm",
        "yes confirm",
        "go ahead",
        "place it",
        "yes place it",
        "place the order",
        "yes place the order",
        "order it",
        "do it",
        "haan",
        "haan ji",
        "haan kar do",
        "haan order kar do",
        "order kar do",
        "haan confirm kar do",
        "kar do",
    }
)
NEGATIVE_RESPONSES = frozenset({"no", "wait", "not yet", "cancel"})


def normalize_consent_text(message: str) -> str:
    """Lowercases consent text and removes punctuation between its words."""
    return " ".join(re.sub(r"[^\w\s]", " ", message.lower()).split())


def is_plain_affirmation(message: str) -> bool:
    """Checks whether the whole message is one approved short affirmation."""
    return normalize_consent_text(message) in PLAIN_AFFIRMATIONS


def is_negative_response(message: str) -> bool:
    """Checks for a clear decline or request to pause an open consent."""
    return normalize_consent_text(message) in NEGATIVE_RESPONSES


def start_order_consent(preview: Mapping[str, object]) -> dict[str, object] | None:
    """Builds an ordered approval request from a server-generated checkout preview."""
    confirmation_id = preview.get("confirmation_id")
    expires_at = preview.get("expires_at")
    total = preview.get("total")
    flags = preview.get("required_flags", [])
    if not isinstance(confirmation_id, str) or not isinstance(expires_at, str):
        return None
    required = [flag for flag in flags if isinstance(flag, str)] if isinstance(flags, list) else []
    steps = [
        "order",
        *[
            flag
            for flag in ("budget_override_confirmed", "high_value_confirmed")
            if flag in required
        ],
    ]
    return {
        "kind": "place_order",
        "confirmation_id": confirmation_id,
        "expires_at": expires_at,
        "total": str(total),
        "required_flags": required,
        "steps_remaining": steps,
        "approved_steps": [],
    }


def start_replace_consent(dish_id: str, quantity: int) -> dict[str, object]:
    """Records exactly which dish and quantity the user is asked to switch to."""
    return {
        "kind": "replace_cart",
        "dish_id": dish_id,
        "quantity": quantity,
        "approved": False,
    }


def advance_order_consent(
    pending: Mapping[str, object], message: str
) -> tuple[dict[str, object], str]:
    """Returns the saved consent after a yes or the action for a decline or normal message."""
    updated = dict(pending)
    if is_negative_response(message):
        return {}, "declined"
    if not is_plain_affirmation(message):
        return updated, "normal_message"
    remaining_value = updated.get("steps_remaining", [])
    approved_value = updated.get("approved_steps", [])
    remaining = list(remaining_value) if isinstance(remaining_value, list) else []
    approved = list(approved_value) if isinstance(approved_value, list) else []
    if not remaining:
        return {}, "invalid"
    current = remaining.pop(0)
    approved.append(current)
    updated["steps_remaining"] = remaining
    updated["approved_steps"] = approved
    return updated, "complete" if not remaining else str(remaining[0])


def advance_replace_consent(
    pending: Mapping[str, object], message: str
) -> tuple[dict[str, object], str]:
    """Grants or clears consent for the exact requested restaurant switch."""
    if is_negative_response(message):
        return {}, "declined"
    if not is_plain_affirmation(message):
        return dict(pending), "normal_message"
    updated = dict(pending)
    updated["approved"] = True
    return updated, "approved"


def consent_is_expired(pending: Mapping[str, object]) -> bool:
    """Checks the checkout confirmation expiry stored in pending consent."""
    expires_at = pending.get("expires_at")
    if not isinstance(expires_at, str):
        return True
    try:
        expiry = datetime.fromisoformat(expires_at.replace("Z", "+00:00"))
    except ValueError:
        return True
    if expiry.tzinfo is None:
        expiry = expiry.replace(tzinfo=UTC)
    return expiry <= datetime.now(UTC)


def tool_gate(
    tool_name: str, arguments: dict[str, object], state: Mapping[str, object], calls: int
) -> tuple[bool, dict[str, object]]:
    """Allows known tool calls with grounded dish IDs and returns safe arguments."""
    if calls >= TOOL_CALL_LIMIT:
        return False, {"code": "tool_limit", "message": "The tool call limit was reached."}
    if tool_name == "place_order":
        pending = state.get("pending_consent")
        if (
            not isinstance(pending, dict)
            or pending.get("kind") != "place_order"
            or consent_is_expired(pending)
        ):
            return False, {
                "code": "approval_required",
                "message": "A fresh preview and user approval are required.",
            }
        steps = pending.get("steps_remaining", [])
        confirmation_id = pending.get("confirmation_id")
        if steps or not isinstance(confirmation_id, str):
            return False, {
                "code": "approval_required",
                "message": "The user has not approved every step.",
            }
        approved = pending.get("approved_steps", [])
        safe_arguments = {
            "confirmation_id": confirmation_id,
            "budget_override_confirmed": isinstance(approved, list)
            and "budget_override_confirmed" in approved,
            "high_value_confirmed": isinstance(approved, list)
            and "high_value_confirmed" in approved,
        }
        return True, safe_arguments
    if tool_name not in {
        "search_restaurants",
        "get_menu",
        "add_to_cart",
        "view_cart",
        "preview_order",
        "place_order",
        "track_order",
        "cancel_order",
        "get_usual_order",
    }:
        return False, {"code": "unknown_tool", "message": "That tool is unavailable."}
    if tool_name == "add_to_cart":
        dish_id = arguments.get("dish_id")
        pending = state.get("pending_consent")
        if arguments.get("replace_cart") is True:
            if (
                not isinstance(pending, dict)
                or pending.get("kind") != "replace_cart"
                or pending.get("approved") is not True
                or pending.get("dish_id") != dish_id
                or pending.get("quantity") != arguments.get("quantity", 1)
            ):
                return False, {
                    "code": "replacement_approval_required",
                    "message": "Ask for consent to replace the cart first.",
                }
            return True, {**arguments, "replace_cart": True}
        allowed: set[str] = set()
        recent = state.get("recent_results", [])
        cart = state.get("cart_snapshot", {})
        recent_at = state.get("recent_results_at")
        recent_is_valid = False
        if isinstance(recent_at, str):
            try:
                timestamp = datetime.fromisoformat(recent_at.replace("Z", "+00:00"))
                if timestamp.tzinfo is None:
                    timestamp = timestamp.replace(tzinfo=UTC)
                age_seconds = (datetime.now(UTC) - timestamp).total_seconds()
                recent_is_valid = 0 <= age_seconds <= RECENT_RESULT_LIFETIME
            except ValueError:
                recent_is_valid = False
        if recent_is_valid and isinstance(recent, list):
            allowed.update(
                str(item["id"]) for item in recent if isinstance(item, dict) and "id" in item
            )
        if isinstance(cart, dict) and isinstance(cart.get("items"), list):
            allowed.update(
                str(item["dish_id"])
                for item in cart["items"]
                if isinstance(item, dict) and "dish_id" in item
            )
        if not isinstance(dish_id, str) or dish_id not in allowed:
            return False, {
                "code": "dish_not_seen",
                "message": "Search for the dish before adding it.",
            }
    return True, arguments
