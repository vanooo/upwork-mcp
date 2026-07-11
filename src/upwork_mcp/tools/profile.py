"""Profile and connects tools for Upwork MCP."""

import asyncio
import logging
import re

from ..browser.client import get_browser, validate_upwork_url

logger = logging.getLogger("upwork-mcp.profile")

PROFILE_SETTINGS_URL = "https://www.upwork.com/freelancers/settings/profile"
FIND_WORK_URL = "https://www.upwork.com/nx/find-work/best-matches"

# Selectors are ordered semantic-first (stable microdata / data-test / aria)
# then fall back to Upwork's utility-class chains, which rotate frequently.
NAME_SELECTORS = [
    'h2[itemprop="name"]',
    'h1[itemprop="name"]',
    '[data-test="freelancer-name"]',
]
TITLE_SELECTORS = [
    '[itemprop="jobTitle"]',
    '[data-test="profile-title"]',
    'h3.mb-0.pt-lg-2x.h4',
]
RATE_SELECTORS = [
    '[data-test="rate-amount"]',
    '[itemprop="priceRange"]',
    'h3.d-inline.h5.nowrap',
]
LOCATION_SELECTORS = [
    '[itemprop="address"]',
    '[data-test="location"]',
    '.d-block.d-md-inline-block.location',
]
OVERVIEW_SELECTORS = [
    '[data-qa-profile-overview]',
    '[itemprop="description"]',
    '.profile-overview',
]
STATS_SELECTORS = [
    '[data-test="profile-summary-stats"]',
    '.cfe-ui-profile-summary-stats',
]

# JS run in-page to extract the "Hours per week" value. Non-greedy, line-bounded
# so it captures only the value, not the rest of the section.
_HOURS_PER_WEEK_JS = r"""() => {
    const sections = document.querySelectorAll('section.air3-card-section');
    for (const s of sections) {
        const text = s.innerText || '';
        if (text.includes('Hours per week')) {
            const match = text.match(/Hours per week\s*([^\n]+)/);
            if (match) return match[1].trim();
        }
    }
    return null;
}"""


async def _first_text(page, selectors: list[str]) -> str | None:
    """Return trimmed text of the first selector that matches, else None."""
    for selector in selectors:
        try:
            el = await page.query_selector(selector)
        except Exception as e:
            logger.debug("Selector %r errored: %s", selector, e)
            continue
        if el:
            text = (await el.text_content() or "").strip()
            if text:
                return text
    return None


async def _first_element(page, selectors: list[str]):
    """Return the first matching element handle, else None."""
    for selector in selectors:
        try:
            el = await page.query_selector(selector)
        except Exception as e:
            logger.debug("Selector %r errored: %s", selector, e)
            continue
        if el:
            return el
    return None


async def _resolve_public_profile_url(page) -> str | None:
    """From the settings page, resolve the public 'view profile' URL.

    Returns a validated Upwork URL, or None if it can't be found (the old
    "~" fallback was an invalid URL that produced garbage scrapes).
    """
    view_link = await page.query_selector("a:has-text('View my profile')")
    if not view_link:
        return None
    href = await view_link.get_attribute("href")
    if not href:
        return None
    url = href if href.startswith("http") else f"https://www.upwork.com{href}"
    try:
        return validate_upwork_url(url)
    except ValueError as e:
        logger.warning("Ignoring unsafe profile URL %r: %s", url, e)
        return None


async def get_my_profile() -> dict:
    """Get your Upwork freelancer profile information."""
    browser = get_browser()
    await browser.ensure_logged_in()
    page = await browser.get_page()

    # Navigate to find-work first to establish session and pass Cloudflare
    await page.goto(FIND_WORK_URL, wait_until="domcontentloaded")
    await _wait_for_cloudflare(page)

    # Resolve the public profile URL from the settings page.
    await page.goto(PROFILE_SETTINGS_URL, wait_until="networkidle")
    await _wait_for_cloudflare(page)

    profile_url = await _resolve_public_profile_url(page)
    if not profile_url:
        logger.warning("Could not locate the public profile link on settings page.")
        return {
            "error": "Could not locate your public profile URL. Upwork's page "
                     "structure may have changed, or the session is not fully "
                     "logged in.",
        }

    # Navigate to the public profile page
    await page.goto(profile_url, wait_until="domcontentloaded")
    await _wait_for_cloudflare(page)

    if not await _wait_for_content(page):
        logger.warning("Profile content did not finish loading; data may be partial.")

    profile = {}

    name = await _first_text(page, NAME_SELECTORS)
    if name:
        profile["name"] = name

    title = await _first_text(page, TITLE_SELECTORS)
    if title:
        profile["title"] = title

    rate = await _first_text(page, RATE_SELECTORS)
    if rate:
        profile["hourly_rate"] = rate

    location = await _first_text(page, LOCATION_SELECTORS)
    if location:
        profile["location"] = location

    # Overview/bio: prefer a dedicated selector, else fall back to the card that
    # holds title + rate + bio.
    overview = await _first_text(page, OVERVIEW_SELECTORS)
    if overview:
        profile["overview"] = overview
    else:
        sections = await page.query_selector_all("section.air3-card-section")
        for section in sections:
            text = (await section.text_content() or "").strip()
            if "$" in text and "/hr" in text and len(text) > 200:
                lines = text.split("\n")
                for i, line in enumerate(lines):
                    if "/hr" in line:
                        bio_lines = lines[i + 1:]
                        profile["overview"] = "\n".join(bio_lines).strip()
                        break
                break

    # Stats - earnings, jobs
    stats_el = await _first_element(page, STATS_SELECTORS)
    if stats_el:
        stats_text = (await stats_el.text_content() or "").strip()
        profile["stats_raw"] = stats_text
        earnings_match = re.search(r'\$[\d,]+\+?\s*.*?Total earnings', stats_text)
        if earnings_match:
            profile["total_earnings"] = earnings_match.group(0).replace(
                "Total earnings", ""
            ).strip()
        jobs_match = re.search(r'(\d+)\s*.*?Total jobs', stats_text)
        if jobs_match:
            profile["total_jobs"] = jobs_match.group(1)

    # Hours per week
    hours_text = await page.evaluate(_HOURS_PER_WEEK_JS)
    if hours_text:
        profile["hours_per_week"] = hours_text

    # Skills
    skill_els = await page.query_selector_all(
        '[data-test="skill"], .skill-badge, .air3-token, .skill-name'
    )
    profile["skills"] = []
    for el in skill_els:
        text = await el.text_content()
        if text and text.strip() and text.strip() not in profile["skills"]:
            profile["skills"].append(text.strip())

    # Work history
    work_history = []
    work_items = await page.query_selector_all('[data-test="tab-content"]')
    for item in work_items:
        text = (await item.text_content() or "").strip()
        if text and len(text) > 20 and "Rating" not in text[:10]:
            work_history.append(text)
    profile["work_history"] = work_history

    # Verification status
    unverified_el = await page.query_selector('.air3-badge-tagline-sm.is-unverified')
    if unverified_el:
        profile["verified"] = False
    else:
        verified_el = await page.query_selector('.air3-badge-tagline-sm.is-verified')
        profile["verified"] = bool(verified_el)

    # Profile URL
    profile["profile_url"] = page.url

    # Get connects balance
    connects = await get_connects_balance()
    profile["connects"] = connects

    return profile


async def _wait_for_cloudflare(page) -> bool:
    """Wait for a Cloudflare challenge to clear. Returns True if it cleared."""
    for _ in range(30):
        await asyncio.sleep(2)
        try:
            title = await page.title()
            if "moment" not in title.lower():
                return True
        except Exception as e:
            logger.debug("title() during Cloudflare wait failed: %s", e)
            continue
    logger.warning("Cloudflare challenge did not clear within timeout.")
    return False


async def _wait_for_content(page) -> bool:
    """Wait for SPA content to render. Returns True once it looks ready."""
    for _ in range(30):
        await asyncio.sleep(3)
        try:
            body_text = await page.evaluate("document.body.innerText")
        except Exception as e:
            logger.debug("innerText during content wait failed: %s", e)
            continue
        if body_text and "Loading" not in body_text and len(body_text) > 500:
            return True
    return False


async def get_connects_balance() -> dict:
    """Get current Upwork Connects balance and usage."""
    browser = get_browser()
    await browser.ensure_logged_in()
    page = await browser.get_page()

    # Navigate to find-work page first
    await page.goto(FIND_WORK_URL, wait_until="domcontentloaded")
    await _wait_for_cloudflare(page)

    connects = {}

    # Try to find connects in the navigation/sidebar
    connects_el = await page.query_selector(
        '[data-test="connects-count"], .connects-count, [class*="connects"]'
    )
    if connects_el:
        text = (await connects_el.text_content() or "").strip()
        numbers = re.findall(r'\d+', text)
        if numbers:
            connects["available"] = int(numbers[0])

    if "available" not in connects:
        # Try the connects balance page
        await page.goto(
            "https://www.upwork.com/nx/plans/connects/balance",
            wait_until="domcontentloaded",
        )
        await _wait_for_cloudflare(page)
        await _wait_for_content(page)

        body_text = await page.evaluate("document.body.innerText")
        if body_text:
            numbers = re.findall(r'(\d+)\s*connects', body_text, re.IGNORECASE)
            if numbers:
                connects["available"] = int(numbers[0])

    if "available" not in connects:
        logger.warning("Could not determine Connects balance from either location.")

    return connects


async def get_profile_stats() -> dict:
    """Get profile statistics including earnings and work history."""
    browser = get_browser()
    await browser.ensure_logged_in()
    page = await browser.get_page()

    # Establish session / pass Cloudflare.
    await page.goto(FIND_WORK_URL, wait_until="domcontentloaded")
    await _wait_for_cloudflare(page)

    # Navigate to settings, then resolve the public profile for stats.
    await page.goto(PROFILE_SETTINGS_URL, wait_until="networkidle")
    await _wait_for_cloudflare(page)

    profile_url = await _resolve_public_profile_url(page)
    if not profile_url:
        logger.warning("Could not locate the public profile link on settings page.")
        return {
            "error": "Could not locate your public profile URL. Upwork's page "
                     "structure may have changed, or the session is not fully "
                     "logged in.",
        }

    await page.goto(profile_url, wait_until="domcontentloaded")
    await _wait_for_cloudflare(page)
    if not await _wait_for_content(page):
        logger.warning("Profile content did not finish loading; stats may be partial.")

    stats = {}

    # Parse stats from the summary stats section
    stats_el = await _first_element(page, STATS_SELECTORS)
    if stats_el:
        stats_text = (await stats_el.text_content() or "").strip()
        earnings_match = re.search(r'\$[\d,]+\+?', stats_text)
        if earnings_match:
            stats["total_earnings"] = earnings_match.group(0)

        jobs_match = re.search(r'(\d+)\s*\n?\s*Total jobs', stats_text)
        if jobs_match:
            stats["total_jobs"] = int(jobs_match.group(1))

    # Hours per week
    hours_text = await page.evaluate(_HOURS_PER_WEEK_JS)
    if hours_text:
        stats["hours_per_week"] = hours_text

    # Work history items
    work_items = await page.query_selector_all('[data-test="tab-content"]')
    stats["completed_jobs"] = []
    for item in work_items:
        text = (await item.text_content() or "").strip()
        if text and len(text) > 20:
            stats["completed_jobs"].append(text)

    return stats
