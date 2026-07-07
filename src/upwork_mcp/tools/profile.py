"""Profile and connects tools for Upwork MCP."""

import re

from .. import cache
from ..browser.client import get_browser


async def _own_profile_url(page) -> str | None:
    """Discover the logged-in user's own profile URL via the account nav menu."""
    if "/nx/" not in page.url and "/ab/" not in page.url:
        await page.goto("https://www.upwork.com/nx/find-work/best-matches", wait_until="domcontentloaded")
    link = await page.query_selector('a[href^="/freelancers/~"]')
    if link:
        href = await link.get_attribute("href")
        if href:
            return href if href.startswith("http") else f"https://www.upwork.com{href}"
    return None


async def get_my_profile() -> dict:
    """Get your Upwork freelancer profile information.

    Returns profile data including name, title, hourly rate, JSS score,
    and connects balance.
    """
    cached = cache.get_cached("profile")
    if cached is not None:
        return cached

    browser = get_browser()
    await browser.ensure_logged_in()
    page = await browser.get_page()

    profile_url = await _own_profile_url(page)
    if not profile_url:
        return {}

    await page.goto(profile_url, wait_until="networkidle")

    profile = {}

    # Name
    name_el = await page.query_selector('h2[itemprop="name"]')
    if name_el:
        profile["name"] = (await name_el.text_content() or "").strip()

    # Professional title (h3 that owns the "Edit title" button)
    title_btn = await page.query_selector('button[aria-label="Edit title"]')
    if title_btn:
        title_h3 = await title_btn.evaluate_handle("btn => btn.closest('h3')")
        title_text = await title_h3.as_element().text_content() if title_h3 else None
        if title_text:
            profile["title"] = title_text.replace("Edit title", "").strip()

    # Hourly rate (h3 that owns the "Edit hourly rate" button)
    rate_btn = await page.query_selector('button[aria-label="Edit hourly rate"]')
    if rate_btn:
        rate_h3 = await rate_btn.evaluate_handle("btn => btn.closest('h3')")
        rate_text = await rate_h3.as_element().text_content() if rate_h3 else None
        if rate_text:
            match = re.search(r'\$[\d,.]+\s*/\s*hr', rate_text)
            if match:
                profile["hourly_rate"] = match.group(0).strip()

    # Job Success Score
    jss_label = await page.query_selector('[data-test="badge-hidden-label"]')
    if jss_label:
        jss_text = await jss_label.evaluate("el => el.parentElement.textContent")
        match = re.search(r'\d+%', jss_text or "")
        if match:
            profile["job_success_score"] = match.group(0)

    # Connects balance is shown on the same profile page
    body_text = await page.evaluate("() => document.body.innerText")
    connects_match = re.search(r'Connects:\s*([\d,]+)', body_text or "")
    if connects_match:
        profile["connects"] = {"available": int(connects_match.group(1).replace(",", ""))}

    cache.set_cached("profile", profile)
    return profile


async def get_connects_balance() -> dict:
    """Get current Upwork Connects balance.

    Returns the number of available connects.
    """
    cached = cache.get_cached("connects")
    if cached is not None:
        return cached

    browser = get_browser()
    await browser.ensure_logged_in()
    page = await browser.get_page()

    profile_url = await _own_profile_url(page)
    if not profile_url:
        return {}

    await page.goto(profile_url, wait_until="networkidle")

    body_text = await page.evaluate("() => document.body.innerText")
    match = re.search(r'Connects:\s*([\d,]+)', body_text or "")
    result = {"available": int(match.group(1).replace(",", ""))} if match else {}
    cache.set_cached("connects", result)
    return result


async def get_profile_stats() -> dict:
    """Get profile statistics including active contract count and total contract count.

    Returns stats like active contract count, total contracts, and earnings available now.
    """
    cached = cache.get_cached("profile_stats")
    if cached is not None:
        return cached

    browser = get_browser()
    await browser.ensure_logged_in()
    page = await browser.get_page()

    stats = {}

    # Active contracts
    # domcontentloaded, not networkidle: this page keeps background network
    # activity going and can make networkidle time out intermittently.
    await page.goto("https://www.upwork.com/nx/wm/freelancer/home", wait_until="domcontentloaded")
    try:
        await page.wait_for_selector('section[data-test^="contract-tile-"], [data-test="available-earnings"]', timeout=15000)
    except Exception:
        pass

    active_els = await page.query_selector_all('section[data-test^="contract-tile-"]')
    stats["active_contracts"] = len(active_els)

    earnings_el = await page.query_selector('[data-test="available-earnings"]')
    if earnings_el:
        text = (await earnings_el.text_content() or "").strip()
        match = re.search(r'\$[\d,.]+', text)
        if match:
            stats["earnings_available_now"] = match.group(0)

    # Total contract count (all-time), from the contract history lister header
    await page.goto("https://www.upwork.com/nx/wm/freelancer/contracts", wait_until="domcontentloaded")
    try:
        await page.wait_for_selector('[data-test="contractsListerResults"]', timeout=15000)
    except Exception:
        pass

    results_el = await page.query_selector('[data-test="contractsListerResults"]')
    if results_el:
        text = (await results_el.text_content() or "").strip()
        match = re.search(r'([\d,]+)\s*results?', text)
        if match:
            stats["total_contracts"] = int(match.group(1).replace(",", ""))

    cache.set_cached("profile_stats", stats)
    return stats
