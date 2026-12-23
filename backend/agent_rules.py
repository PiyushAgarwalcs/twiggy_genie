"""
Applies Genie tool-call safety checks independent of model output.
Where it fits       : agent stage.
Used by             : backend.agent and agent tests.
Key rules           : tool calls are capped and dishes must come from recent results or the cart.
"""

from collections.abc import Mapping

TOOL_CALL_LIMIT = 8


def tool_gate(
    tool_name: str, arguments: dict[str, object], state: Mapping[str, object], calls: int
) -> tuple[bool, dict[str, object]]:
    """Allows known tool calls with grounded dish IDs and returns safe arguments."""
    if calls >= TOOL_CALL_LIMIT:
        return False, {"code": "tool_limit", "message": "The tool call limit was reached."}
    if tool_name == "place_order":
        return False, {"code": "approval_required", "message": "Ordering is not enabled yet."}
    if tool_name not in {
        "search_restaurants",
        "get_menu",
        "add_to_cart",
        "view_cart",
        "preview_order",
        "track_order",
        "cancel_order",
    }:
        return False, {"code": "unknown_tool", "message": "That tool is unavailable."}
    if tool_name == "add_to_cart":
        dish_id = arguments.get("dish_id")
        allowed: set[str] = set()
        recent = state.get("recent_results", [])
        cart = state.get("cart_snapshot", {})
        if isinstance(recent, list):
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
