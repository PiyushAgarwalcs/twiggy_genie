"""
Checks the real sign-up and profile flow in Chromium.
Where it fits       : frontend integration test suite.
Used by             : the browser CI job and local manual checks.
Key rules           : auth stays in session storage and profile settings persist.
"""

import asyncio
import os
import uuid

import pytest
from playwright.sync_api import Page, sync_playwright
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
                page.goto(FRONTEND_TEST_URL)
                page.get_by_role("link", name="Log in / Sign up").click()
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
