#!/usr/bin/env python3
from __future__ import annotations

import argparse
import asyncio
import csv
import os
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Iterable
from urllib.parse import urlencode

from playwright.async_api import BrowserContext, Page, TimeoutError as PlaywrightTimeoutError, async_playwright


STATHEAD_BASE_URL = "https://stathead.com/basketball/player-season-finder.cgi"
DEFAULT_OUTPUT_DIR = Path("data/stathead_player_seasons")
DEFAULT_AUTH_STATE = Path(".stathead-auth.json")
RESULTS_PER_PAGE = 200


@dataclass(frozen=True)
class ScrapeConfig:
    start_season: int
    end_season: int
    output_dir: Path
    auth_state: Path
    headless: bool
    email: str | None
    password: str | None
    delay_seconds: float
    overwrite: bool
    login_only: bool


def parse_args() -> ScrapeConfig:
    parser = argparse.ArgumentParser(
        description="Export StatHead Basketball Player Season Finder CSV pages for seasons where GS > 20."
    )
    parser.add_argument("--start-season", type=int, default=1986, help="First season start year, e.g. 1986 for 1986-87.")
    parser.add_argument("--end-season", type=int, default=2025, help="Last season start year, e.g. 2025 for 2025-26.")
    parser.add_argument("--output-dir", type=Path, default=DEFAULT_OUTPUT_DIR)
    parser.add_argument("--auth-state", type=Path, default=DEFAULT_AUTH_STATE)
    parser.add_argument("--headed", action="store_true", help="Run with a visible browser window.")
    parser.add_argument("--email", default=os.getenv("STATHEAD_EMAIL"))
    parser.add_argument("--password", default=os.getenv("STATHEAD_PASSWORD"))
    parser.add_argument("--delay-seconds", type=float, default=1.0, help="Pause between page exports.")
    parser.add_argument("--overwrite", action="store_true", help="Replace CSV files that already exist.")
    parser.add_argument(
        "--login-only",
        action="store_true",
        help="Open a visible browser so you can complete StatHead login, including Google OAuth, then save auth state.",
    )
    args = parser.parse_args()

    if args.start_season > args.end_season:
        parser.error("--start-season must be less than or equal to --end-season")

    return ScrapeConfig(
        start_season=args.start_season,
        end_season=args.end_season,
        output_dir=args.output_dir,
        auth_state=args.auth_state,
        headless=not (args.headed or args.login_only),
        email=args.email,
        password=args.password,
        delay_seconds=args.delay_seconds,
        overwrite=args.overwrite,
        login_only=args.login_only,
    )


def season_label(season_start: int) -> str:
    return f"{season_start}-{str(season_start + 1)[-2:]}"


def stathead_year(season_start: int) -> int:
    return season_start + 1


def iter_seasons_descending(start_season: int, end_season: int) -> Iterable[int]:
    return range(end_season, start_season - 1, -1)


def build_finder_url(season_start: int, offset: int) -> str:
    year = stathead_year(season_start)
    params = {
        "request": 1,
        "match": "player_season",
        "order_by": "ws",
        "comp_type": "reg",
        "year_min": year,
        "year_max": year,
        "ccomp[1]": "gt",
        "cval[1]": 20,
        "cstat[1]": "gs",
        "offset": offset,
    }
    return f"{STATHEAD_BASE_URL}?{urlencode(params)}"


async def ensure_logged_in(context: BrowserContext, config: ScrapeConfig) -> None:
    page = await context.new_page()
    await page.goto(STATHEAD_BASE_URL, wait_until="domcontentloaded")

    if config.login_only:
        await wait_for_manual_login(page, context, config.auth_state)
        await page.close()
        return

    if not await page.locator("input[type='password']").count():
        await page.close()
        return

    if not config.email or not config.password:
        if config.headless:
            await page.close()
            raise RuntimeError(
                "StatHead login is required. Run `python scripts/scrape_stathead_player_seasons.py --login-only` "
                "first, complete Google OAuth in the browser, then rerun the scraper."
            )

        await wait_for_manual_login(page, context, config.auth_state)
        await page.close()
        return

    await fill_first_available(page, ["input[type='email']", "input[name='username']", "input[name='email']"], config.email)
    await fill_first_available(page, ["input[type='password']", "input[name='password']"], config.password)
    await click_first_available(page, ["button[type='submit']", "input[type='submit']", "text=/log in|sign in/i"])
    await page.wait_for_load_state("networkidle")
    await context.storage_state(path=str(config.auth_state))
    await page.close()


async def wait_for_manual_login(page: Page, context: BrowserContext, auth_state: Path) -> None:
    print("Complete StatHead login in the browser window. Google OAuth is supported through the browser.")
    print("After the Player Season Finder page is accessible, return here and press Enter.")
    await asyncio.to_thread(input)
    await page.goto(STATHEAD_BASE_URL, wait_until="networkidle")
    if await page.locator("input[type='password']").count():
        raise RuntimeError("Login still appears to be required; auth state was not saved.")
    await context.storage_state(path=str(auth_state))
    print(f"[auth] saved browser session to {auth_state}")


async def fill_first_available(page: Page, selectors: list[str], value: str) -> None:
    for selector in selectors:
        locator = page.locator(selector).first
        if await locator.count():
            await locator.fill(value)
            return
    raise RuntimeError(f"Could not find any input selector: {selectors}")


async def click_first_available(page: Page, selectors: list[str]) -> None:
    for selector in selectors:
        locator = page.locator(selector).first
        if await locator.count():
            await locator.click()
            return
    raise RuntimeError(f"Could not find any clickable selector: {selectors}")


async def export_current_page_csv(page: Page) -> str:
    await open_share_export_menu(page)

    csv_candidates = [
        "text=/Get table as CSV/i",
        "text=/Export as CSV/i",
        "text=/CSV/i",
    ]
    for selector in csv_candidates:
        locator = page.locator(selector).first
        if await locator.count():
            await locator.click()
            break
    else:
        raise RuntimeError("Could not find the StatHead CSV export option.")

    csv_text = await read_csv_export_text(page)
    if not csv_text.strip():
        raise RuntimeError("CSV export was empty.")
    return csv_text


async def open_share_export_menu(page: Page) -> None:
    selectors = [
        "button:has-text('Share & Export')",
        "button:has-text('Export')",
        "text=/Share & Export/i",
        "text=/Export/i",
    ]
    for selector in selectors:
        locator = page.locator(selector).first
        if await locator.count():
            await locator.click()
            return
    raise RuntimeError("Could not find the StatHead Share & Export control.")


async def read_csv_export_text(page: Page) -> str:
    pre = page.locator("pre").last
    try:
        await pre.wait_for(state="visible", timeout=5000)
        text = await pre.inner_text()
        if looks_like_csv(text):
            return normalize_csv_text(text)
    except PlaywrightTimeoutError:
        pass

    textarea = page.locator("textarea").last
    if await textarea.count():
        text = await textarea.input_value()
        if looks_like_csv(text):
            return normalize_csv_text(text)

    body_text = await page.locator("body").inner_text()
    match = re.search(r"(Rk,Player,.*)", body_text, re.DOTALL)
    if match:
        return normalize_csv_text(match.group(1))

    raise RuntimeError("Could not read CSV text after opening export.")


def looks_like_csv(text: str) -> bool:
    first_line = text.strip().splitlines()[0] if text.strip() else ""
    return "," in first_line and ("Player" in first_line or first_line.startswith("Rk"))


def normalize_csv_text(text: str) -> str:
    text = text.strip()
    return f"{text}\n"


def count_csv_rows(csv_text: str) -> int:
    rows = list(csv.reader(csv_text.splitlines()))
    if not rows:
        return 0
    data_rows = [row for row in rows[1:] if any(cell.strip() for cell in row)]
    return len(data_rows)


async def scrape_season(context: BrowserContext, config: ScrapeConfig, season_start: int) -> None:
    label = season_label(season_start)
    season_dir = config.output_dir / label
    season_dir.mkdir(parents=True, exist_ok=True)

    page = await context.new_page()
    offset = 0
    page_number = 1

    while True:
        output_file = season_dir / f"page-{page_number:03d}.csv"
        if output_file.exists() and not config.overwrite:
            print(f"[skip] {label} page {page_number}: {output_file}")
            existing_text = output_file.read_text()
            row_count = count_csv_rows(existing_text)
        else:
            url = build_finder_url(season_start, offset)
            print(f"[fetch] {label} page {page_number}: {url}")
            await page.goto(url, wait_until="networkidle")

            csv_text = await export_current_page_csv(page)
            row_count = count_csv_rows(csv_text)
            output_file.write_text(csv_text)
            print(f"[write] {output_file} ({row_count} rows)")

        if row_count < RESULTS_PER_PAGE:
            break

        offset += RESULTS_PER_PAGE
        page_number += 1
        await page.wait_for_timeout(int(config.delay_seconds * 1000))

    await page.close()


async def main() -> None:
    config = parse_args()
    config.output_dir.mkdir(parents=True, exist_ok=True)

    async with async_playwright() as playwright:
        browser = await playwright.chromium.launch(headless=config.headless)
        context_options = {}
        if config.auth_state.exists():
            context_options["storage_state"] = str(config.auth_state)
        context = await browser.new_context(**context_options)

        await ensure_logged_in(context, config)
        if config.login_only:
            await browser.close()
            return

        for season_start in iter_seasons_descending(config.start_season, config.end_season):
            await scrape_season(context, config, season_start)

        await context.storage_state(path=str(config.auth_state))
        await browser.close()


if __name__ == "__main__":
    asyncio.run(main())
