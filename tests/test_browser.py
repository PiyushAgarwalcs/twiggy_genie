"""
Checks the real sign-up and profile flow in Chromium.
Where it fits       : frontend integration test suite.
Used by             : the browser CI job and local manual checks.
Key rules           : auth stays in session storage and profile settings persist.
"""

# Embedded browser JavaScript is kept readable as JS blocks rather than split for Python lint.
# ruff: noqa: E501

import asyncio
import json
import os
import uuid

import pytest
from playwright.sync_api import Page, expect, sync_playwright
from sqlalchemy import delete
from sqlalchemy.ext.asyncio import create_async_engine
from sqlalchemy.pool import NullPool

from backend.config import DATABASE_URL
from backend.models import User

RUN_BROWSER_TESTS = os.getenv("RUN_BROWSER_TESTS") == "1"
FRONTEND_TEST_URL = os.getenv("FRONTEND_TEST_URL", "http://127.0.0.1:3000")


async def delete_test_account(email: str) -> None:
    """Removes the unique browser test account without reusing the app test pool."""
    engine = create_async_engine(DATABASE_URL, poolclass=NullPool)
    try:
        async with engine.begin() as connection:
            await connection.execute(delete(User).where(User.email == email))
    finally:
        await engine.dispose()


def complete_profile(page: Page) -> None:
    """Saves a representative profile using only labelled browser controls."""
    page.goto(f"{FRONTEND_TEST_URL}/profile")
    page.get_by_label("Delivery address").fill("20 Market Road")
    page.get_by_label("City").select_option("Pune")
    page.get_by_label("Diet").select_option("veg")
    page.get_by_role("checkbox", name="peanut").check()
    page.get_by_label("Default budget (₹)").fill("450")
    page.get_by_role("button", name="Save profile").click()
    page.get_by_text("Profile saved.", exact=True).wait_for()


@pytest.mark.skipif(
    not RUN_BROWSER_TESTS,
    reason="set RUN_BROWSER_TESTS=1 with backend and frontend running",
)
def test_signup_saved_profile_and_one_time_mcp_token() -> None:
    """Creates an account, saves its profile, checks reload, then logs out."""
    email = f"browser-{uuid.uuid4().hex}@example.test"
    password = "TastyGenie-Secret-2026!"
    try:
        with sync_playwright() as playwright:
            browser = playwright.chromium.launch(headless=True)
            try:
                page = browser.new_page()
                page.goto(f"{FRONTEND_TEST_URL}/login")
                page.get_by_role("button", name="Sign up").click()
                page.get_by_label("Email").fill(email)
                page.get_by_label("Password").fill(password)
                page.get_by_role("button", name="Create account").click()
                page.wait_for_url(f"{FRONTEND_TEST_URL}/")

                complete_profile(page)
                page.reload()
                assert page.get_by_label("Delivery address").input_value() == "20 Market Road"
                assert page.get_by_label("City").input_value() == "Pune"
                assert page.get_by_label("Diet").input_value() == "veg"
                assert page.get_by_role("checkbox", name="peanut").is_checked()
                assert page.get_by_label("Default budget (₹)").input_value() == "450.00"

                page.goto(FRONTEND_TEST_URL)
                expect(page.get_by_label("Your city")).to_have_value("Pune")
                expect(page.get_by_label("Food preference")).to_have_value("veg")
                page.get_by_label("Your city").select_option("Chennai")
                page.get_by_label("Food preference").select_option("nonveg")
                page.get_by_role("button", name="Save preferences").click()
                page.get_by_text(
                    "Saved. Every chat now uses these search preferences.", exact=True
                ).wait_for()
                page.reload()
                expect(page.get_by_label("Your city")).to_have_value("Chennai")
                expect(page.get_by_label("Food preference")).to_have_value("nonveg")
                page.get_by_label("Food preference").select_option("jain")
                page.get_by_role("button", name="Save preferences").click()
                page.get_by_text(
                    "Saved. Every chat now uses these search preferences.", exact=True
                ).wait_for()
                page.reload()
                expect(page.get_by_label("Food preference")).to_have_value("jain")
                page.get_by_label("Your city").select_option("Pune")
                page.get_by_role("button", name="Save preferences").click()
                page.get_by_text(
                    "Saved. Every chat now uses these search preferences.", exact=True
                ).wait_for()
                page.reload()
                expect(page.get_by_label("Food preference")).to_have_value("jain")
                page.get_by_label("Food preference").select_option("eggetarian")
                page.get_by_role("button", name="Save preferences").click()
                page.get_by_text(
                    "Saved. Every chat now uses these search preferences.", exact=True
                ).wait_for()
                page.reload()
                expect(page.get_by_label("Food preference")).to_have_value("eggetarian")
                page.goto(f"{FRONTEND_TEST_URL}/profile")

                page.get_by_role("button", name="Create MCP token").click()
                token_field = page.get_by_label("Your new token")
                token_field.wait_for()
                assert len(token_field.input_value()) > 20
                assert page.get_by_text("The token is shown once.").is_visible()

                page.get_by_role("button", name="Log out").click()
                page.wait_for_url(f"{FRONTEND_TEST_URL}/login")
            finally:
                browser.close()
    finally:
        asyncio.run(delete_test_account(email))


@pytest.mark.skipif(
    not RUN_BROWSER_TESTS,
    reason="set RUN_BROWSER_TESTS=1 with backend and frontend running",
)
@pytest.mark.parametrize("viewport", [(1280, 900), (390, 844)])
def test_chat_cart_preview_and_tracking(viewport: tuple[int, int]) -> None:
    """Covers chat preview, confirmation and order tracking at desktop and mobile widths."""
    email = f"browser-chat-{uuid.uuid4().hex}@example.test"
    password = "TastyGenie-Secret-2026!"
    try:
        with sync_playwright() as playwright:
            browser = playwright.chromium.launch(headless=True)
            try:
                page = browser.new_page(viewport={"width": viewport[0], "height": viewport[1]})
                page.goto(f"{FRONTEND_TEST_URL}/login")
                page.get_by_role("button", name="Sign up").click()
                page.get_by_label("Email").fill(email)
                page.get_by_label("Password").fill(password)
                page.get_by_role("button", name="Create account").click()
                page.wait_for_url(f"{FRONTEND_TEST_URL}/")
                complete_profile(page)
                page.get_by_label("Diet").select_option("nonveg")
                page.get_by_role("checkbox", name="peanut").uncheck()
                page.get_by_label("Default budget (₹)").fill("10000")
                page.get_by_role("button", name="Save profile").click()
                page.get_by_text("Profile saved.", exact=True).wait_for()
                page.goto(FRONTEND_TEST_URL)

                setup = page.evaluate("""async () => {
                  const token = sessionStorage.getItem('twiggy_genie_token');
                  const headers = { Authorization: `Bearer ${token}`, 'Content-Type': 'application/json' };
                  const catalogResponse = await fetch(`${location.origin.replace(':3000', ':8000')}/api/restaurants`, { headers });
                  const catalog = await catalogResponse.json();
                  const profileResponse = await fetch(`${location.origin.replace(':3000', ':8000')}/api/users/me`, { headers });
                  const profile = await profileResponse.json();
                  const dish = catalog.flatMap((restaurant) => restaurant.dishes).find((item) => item.allowed);
                  if (!dish) throw new Error(`No allowed test dish exists for ${JSON.stringify(profile)} in catalog response ${catalogResponse.status}: ${JSON.stringify(catalog).slice(0, 500)}`);
                  const base = location.origin.replace(':3000', ':8000');
                  const cart = await fetch(`${base}/api/cart/items`, { method: 'PUT', headers, body: JSON.stringify({ dish_id: dish.id, quantity: 1 }) });
                  if (!cart.ok) throw new Error(await cart.text());
                  const previewResponse = await fetch(`${base}/api/orders/preview`, { method: 'POST', headers });
                  if (!previewResponse.ok) throw new Error(await previewResponse.text());
                  return { preview: await previewResponse.json(), base, headers };
                }""")
                submitted: list[str] = []

                def fake_chat(route) -> None:  # type: ignore[no-untyped-def]
                    message = route.request.post_data_json["message"]
                    submitted.append(message)
                    if message == "yes":
                        stream = 'event: message\ndata: {"text":"Order confirmed."}\n\nevent: done\ndata: {}\n\n'
                    else:
                        preview_json = json.dumps(setup["preview"])
                        stream = f'event: message\ndata: {{"text":"Here is your option: <script>alert(1)</script>"}}\n\nevent: preview\ndata: {preview_json}\n\nevent: done\ndata: {{}}\n\n'
                    route.fulfill(status=200, content_type="text/event-stream", body=stream)

                page.route("**/api/chat", fake_chat)
                summary = {
                    "id": 5,
                    "title": "Find me something",
                    "created_at": "2026-01-01T00:00:00+00:00",
                    "updated_at": "2026-01-01T00:00:00+00:00",
                }
                page.route(
                    "**/api/conversations",
                    lambda route: route.fulfill(
                        status=201 if route.request.method == "POST" else 200,
                        json=summary if route.request.method == "POST" else [summary],
                    ),
                )
                page.route(
                    "**/api/conversations/5",
                    lambda route: route.fulfill(
                        json={
                            **summary,
                            "messages": [
                                {
                                    "role": "assistant",
                                    "content": "Here is your option: <script>alert(1)</script>",
                                }
                            ],
                        }
                    ),
                )
                page.get_by_label("Message Genie").fill("Find me something")
                page.get_by_role("button", name="Send").click()
                page.get_by_role("heading", name="Review your order").wait_for()
                assert page.get_by_text("<script>alert(1)</script>", exact=False).is_visible()
                assert page.locator(".chat-bubble script").count() == 0
                page.get_by_role("button", name="Yes, place order").click()
                page.get_by_text("Order confirmed.", exact=True).wait_for()
                assert submitted == ["Find me something", "yes"]

                page.evaluate(
                    """async ({ base, headers, preview }) => {
                  const required = new Set(preview.required_flags);
                  const result = await fetch(`${base}/api/orders`, { method: 'POST', headers, body: JSON.stringify({ confirmation_id: preview.confirmation_id, high_value_confirmed: required.has('high_value_confirmed'), budget_override_confirmed: required.has('budget_override_confirmed') }) });
                  if (!result.ok) throw new Error(await result.text());
                }""",
                    setup,
                )
                if viewport[0] < 600:
                    page.get_by_role("tab", name="Cart").click()
                status = page.locator(".tracker-status")
                for label in ("Placed", "Accepted", "Preparing", "On the way", "Delivered"):
                    expect(status).to_have_text(label, timeout=8000)
                page.reload()
                if viewport[0] < 600:
                    page.get_by_role("tab", name="Cart").click()
                expect(page.locator(".tracker-status")).to_have_text("Delivered", timeout=8000)
                if viewport[0] < 600:
                    page.get_by_role("tab", name="Cart").click()
                    page.get_by_role("heading", name="Your cart").wait_for()
                    page.get_by_role("tab", name="Chat").click()
                    page.get_by_text("Here is your option:", exact=False).wait_for()
            finally:
                browser.close()
    finally:
        asyncio.run(delete_test_account(email))
