"""Contract tools for Upwork MCP."""

import re
import asyncio

from pydantic import BaseModel, Field
from ..browser.client import get_browser


class ContractsParams(BaseModel):
    """Parameters for getting contracts."""
    status: str = Field(
        default="active",
        description="Filter by status: active, ended, or all"
    )
    limit: int = Field(default=20, ge=1, le=50, description="Maximum number of results")


async def get_contracts(params: ContractsParams | None = None) -> list[dict]:
    """Get your Upwork contracts.

    Returns a list of contracts with client name, job title, status, and earnings.
    """
    if params is None:
        params = ContractsParams()

    browser = get_browser()
    await browser.ensure_logged_in()
    page = await browser.get_page()

    # Navigate to contracts page
    url = "https://www.upwork.com/nx/wm/freelancer/contracts/"
    await page.goto(url, wait_until="domcontentloaded")

    contracts = []

    # Wait for contract tiles
    try:
        await page.wait_for_selector('section[data-test^="contract-"]', timeout=10000)
    except Exception:
        return contracts

    # Extract contract items
    contract_els = await page.query_selector_all('section[data-test^="contract-"]')

    for el in contract_els:
        try:
            contract = await _extract_contract(el)
            if contract:
                # Filter by status
                if params.status == "active" and contract.get("status", "").lower() != "active":
                    continue
                if params.status == "ended" and contract.get("status", "").lower() != "ended":
                    continue
                contracts.append(contract)
                if len(contracts) >= params.limit:
                    break
        except Exception:
            continue

    # Handle pagination if we need more
    if len(contracts) < params.limit:
        # Check for next page button
        next_btn = await page.query_selector('nav [aria-label="Next page"], nav button:has(svg)')
        # For now, single page is sufficient for most users

    return contracts


def _clean(text: str) -> str:
    """Normalize whitespace in extracted text."""
    return re.sub(r'\s+', ' ', text).strip()


async def _extract_contract(el) -> dict | None:
    """Extract contract data from a contract section element."""
    contract = {}

    # Contract ID from data-test attribute
    data_test = await el.get_attribute("data-test")
    if data_test:
        match = re.search(r"contract-(\d+)", data_test)
        if match:
            contract["contract_id"] = match.group(1)
            contract["url"] = f"https://www.upwork.com/nx/wm/workroom/{match.group(1)}/overview"

    # Job title
    title_el = await el.query_selector('h2 a, h3 a')
    if title_el:
        contract["title"] = (await title_el.text_content() or "").strip()

    if not contract.get("title"):
        return None

    # Client info
    party_el = await el.query_selector('[data-test$="-contract-party-info-section"]')
    if party_el:
        # "Hired by" line
        hired_el = await party_el.query_selector('div:first-child')
        if hired_el:
            hired_text = _clean(await hired_el.text_content() or "")
            if hired_text.startswith("Hired by"):
                contract["hired_by"] = hired_text.replace("Hired by", "").strip()

        # Company/client name
        client_el = await party_el.query_selector('.text-body')
        if client_el:
            contract["client_name"] = (await client_el.text_content() or "").strip()

    # Dates
    dates_el = await el.query_selector('[data-test="tile-dates"]')
    if dates_el:
        contract["dates"] = _clean(await dates_el.text_content() or "")

    # Status - check active or ended badge
    active_badge = await el.query_selector('[data-test="badge-label-active"]')
    ended_badge = await el.query_selector('[data-test="badge-label-ended"]')
    if active_badge:
        contract["status"] = "Active"
    elif ended_badge:
        contract["status"] = "Ended"

    # Rating (ended contracts)
    rating_el = await el.query_selector('[data-test$="-ended-info"] [data-test="badge-text-ended"]')
    if rating_el:
        rating_text = (await rating_el.text_content() or "").strip()
        rating_match = re.search(r"(\d+\.\d+)", rating_text)
        if rating_match:
            contract["rating"] = rating_match.group(1)
        elif "No feedback" in rating_text:
            contract["rating"] = "No feedback"

    # Hourly terms (rate + weekly limit)
    hourly_el = await el.query_selector('[data-test$="-hourly-terms"]')
    if hourly_el:
        contract["type"] = "hourly"
        contract["terms"] = _clean(await hourly_el.text_content() or "")

    # Fixed-price terms
    fixed_el = await el.query_selector('[data-test$="-fixed-price-terms"]')
    if fixed_el:
        contract["type"] = "fixed-price"
        contract["terms"] = _clean(await fixed_el.text_content() or "")

    # Active contract: hours this week
    hours_el = await el.query_selector('[data-test="hours-this-week-section"]')
    if hours_el:
        contract["this_week"] = _clean(await hours_el.text_content() or "")

    # Active contract: rate
    rate_el = await el.query_selector('[data-test$="-rate"]')
    if rate_el:
        contract["rate"] = _clean(await rate_el.text_content() or "")

    return contract


async def get_contract_details(contract_url: str) -> dict:
    """Get detailed information about a specific contract.

    Args:
        contract_url: URL to the contract

    Returns full contract details including milestones, hours logged, and feedback.
    """
    browser = get_browser()
    await browser.ensure_logged_in()
    page = await browser.get_page()

    await page.goto(contract_url, wait_until="domcontentloaded")

    details = {"url": contract_url}

    # Job title
    title_el = await page.query_selector('h1, h2.h4')
    if title_el:
        details["title"] = (await title_el.text_content() or "").strip()

    # Client name
    client_el = await page.query_selector('[data-test$="-contract-party-info-section"] .text-body')
    if client_el:
        details["client_name"] = (await client_el.text_content() or "").strip()

    # Contract status
    active_badge = await page.query_selector('[data-test="badge-label-active"]')
    ended_badge = await page.query_selector('[data-test="badge-label-ended"]')
    if active_badge:
        details["status"] = "Active"
    elif ended_badge:
        details["status"] = "Ended"

    # Dates
    dates_el = await page.query_selector('[data-test="tile-dates"]')
    if dates_el:
        details["dates"] = (await dates_el.text_content() or "").strip()

    # Terms
    hourly_el = await page.query_selector('[data-test$="-hourly-terms"]')
    if hourly_el:
        details["type"] = "hourly"
        details["terms"] = (await hourly_el.text_content() or "").strip()

    fixed_el = await page.query_selector('[data-test$="-fixed-price-terms"]')
    if fixed_el:
        details["type"] = "fixed-price"
        details["terms"] = (await fixed_el.text_content() or "").strip()

    # Hours this week (active hourly)
    hours_el = await page.query_selector('[data-test="hours-this-week-section"]')
    if hours_el:
        details["this_week"] = (await hours_el.text_content() or "").strip()

    # Rating (ended)
    rating_el = await page.query_selector('[data-test="badge-text-ended"]')
    if rating_el:
        rating_text = (await rating_el.text_content() or "").strip()
        rating_match = re.search(r"(\d+\.\d+)", rating_text)
        if rating_match:
            details["rating"] = rating_match.group(1)

    # Feedback
    feedback_el = await page.query_selector('[data-test="feedback-section"]')
    if feedback_el:
        fb_text = (await feedback_el.text_content() or "").strip()
        if fb_text:
            details["feedback"] = fb_text

    return details


async def get_work_diary(contract_url: str, week_offset: int = 0) -> dict:
    """Get work diary entries for a contract.

    Args:
        contract_url: URL to the contract
        week_offset: 0 for current week, 1 for last week, etc.

    Returns work diary with daily hours and screenshots.
    """
    browser = get_browser()
    await browser.ensure_logged_in()
    page = await browser.get_page()

    # Convert workroom URL to timesheet URL
    diary_url = contract_url.replace("/overview", "/timesheet")
    if "/timesheet" not in diary_url:
        diary_url = contract_url.rstrip("/") + "/timesheet"

    await page.goto(diary_url, wait_until="domcontentloaded")

    diary = {"contract_url": contract_url, "days": []}

    # Extract daily entries
    day_els = await page.query_selector_all('[data-test="day-entry"], .day-row, tr[data-test]')

    for el in day_els:
        day = {}

        date_el = await el.query_selector('[data-test="date"], .date, td:first-child')
        if date_el:
            day["date"] = (await date_el.text_content() or "").strip()

        hours_el = await el.query_selector('[data-test="hours"], .hours, td:nth-child(2)')
        if hours_el:
            day["hours"] = (await hours_el.text_content() or "").strip()

        earnings_el = await el.query_selector('[data-test="earnings"], .earnings, td:nth-child(3)')
        if earnings_el:
            day["earnings"] = (await earnings_el.text_content() or "").strip()

        if day.get("date"):
            diary["days"].append(day)

    # Weekly totals
    total_hours_el = await page.query_selector('[data-test="weekly-hours"], .week-total-hours')
    if total_hours_el:
        diary["weekly_hours"] = (await total_hours_el.text_content() or "").strip()

    total_earnings_el = await page.query_selector('[data-test="weekly-earnings"], .week-total-earnings')
    if total_earnings_el:
        diary["weekly_earnings"] = (await total_earnings_el.text_content() or "").strip()

    return diary


class AddManualTimeParams(BaseModel):
    """Parameters for adding manual time."""
    contract_id: str = Field(description="Contract ID (numeric) or workroom URL")
    date: str | None = Field(default=None, description="Date in format 'YYYY-MM-DD'. Defaults to today.")
    timezone: str | None = Field(default=None, description="Timezone name, e.g. 'UTC', 'Podgorica', 'London'. Partial match supported.")
    start_time: str = Field(description="Start time in 12h format, e.g. '9:00 AM', '1:30 PM'. Must be 10-min intervals.")
    end_time: str = Field(description="End time in 12h format, e.g. '12:00 PM', '5:30 PM'. Must be 10-min intervals.")
    memo: str = Field(description="Short description of work done (required, max 140 chars)")


async def add_manual_time(params: AddManualTimeParams) -> dict:
    """Add manual time to an hourly contract's timesheet.

    IMPORTANT: This adds billable manual time to the contract.
    Manual time does NOT qualify for Upwork Hourly Protection.

    Returns status of the time entry.
    """
    browser = get_browser()
    await browser.ensure_logged_in()
    page = await browser.get_page()

    # Build workroom timesheet URL
    contract_id = params.contract_id
    if contract_id.startswith("http"):
        url = contract_id
        if "/timesheet" not in url:
            url = url.rstrip("/").replace("/overview", "/timesheet")
            if "/timesheet" not in url:
                url += "/timesheet"
    else:
        url = f"https://www.upwork.com/nx/wm/workroom/{contract_id}/timesheet"

    await page.goto(url, wait_until="domcontentloaded")
    await asyncio.sleep(3)

    # Click "Add time" button
    add_btn = await page.evaluate('''() => {
        const btns = document.querySelectorAll('button');
        for (const btn of btns) {
            if (btn.textContent.trim().includes('Add') && btn.textContent.trim().includes('time')) {
                btn.click();
                return true;
            }
        }
        return false;
    }''')

    if not add_btn:
        return {"status": "error", "message": "Add time button not found. Contract may not be hourly or active."}

    await asyncio.sleep(1)

    # Wait for modal
    modal = await page.query_selector('.air3-modal')
    if not modal:
        await asyncio.sleep(2)
        modal = await page.query_selector('.air3-modal')
    if not modal:
        return {"status": "error", "message": "Add manual time modal did not open."}

    # Select date if provided
    if params.date:
        await _select_dropdown_option(page, modal, 0, params.date)

    # Select timezone if provided (dropdown has only "UTC" and "My time zone")
    if params.timezone and params.timezone.upper() != "UTC":
        await _select_dropdown_option(page, modal, 1, "My time zone")
        await asyncio.sleep(0.5)

    # Select start time
    start_result = await _select_dropdown_option(page, modal, 2, params.start_time)
    await asyncio.sleep(1)

    # Wait for end time dropdown to become enabled, then select
    for attempt in range(5):
        end_result = await _select_dropdown_option(page, modal, 3, params.end_time)
        if end_result and 'selected' in str(end_result):
            break
        await asyncio.sleep(1)
    await asyncio.sleep(1)

    # Fill memo (required field — use JS to trigger proper events)
    await page.evaluate('''(memo) => {
        const modal = document.querySelector('.air3-modal');
        if (!modal) return;
        const textarea = modal.querySelector('textarea');
        if (!textarea) return;
        textarea.focus();
        textarea.value = memo;
        textarea.dispatchEvent(new Event('input', {bubbles: true}));
        textarea.dispatchEvent(new Event('change', {bubbles: true}));
    }''', params.memo[:140])

    # Wait for Save button to become enabled, then click via JS
    await asyncio.sleep(0.5)
    save_result = await page.evaluate('''() => {
        const modal = document.querySelector('.air3-modal');
        if (!modal) return 'no modal';
        const btns = modal.querySelectorAll('button');
        for (const btn of btns) {
            if (btn.textContent.trim() === 'Save') {
                if (btn.disabled) return 'save disabled';
                btn.click();
                return 'clicked';
            }
        }
        return 'save not found';
    }''')
    if save_result == 'save disabled':
        # Wait more and retry
        await asyncio.sleep(2)
        save_result = await page.evaluate('''() => {
            const modal = document.querySelector('.air3-modal');
            if (!modal) return 'no modal';
            const btns = modal.querySelectorAll('button');
            for (const btn of btns) {
                if (btn.textContent.trim() === 'Save') {
                    if (btn.disabled) return 'still disabled';
                    btn.click();
                    return 'clicked';
                }
            }
            return 'save not found';
        }''')
    if save_result != 'clicked':
        return {"status": "error", "message": f"Save button issue: {save_result}. Start: {start_result}, End: {end_result}"}

    await asyncio.sleep(3)

    # Check if modal closed (success) — look for the form heading specifically
    modal_heading = await page.query_selector('.air3-modal h2, .air3-modal h3')
    heading_text = (await modal_heading.text_content() or "").strip() if modal_heading else ""

    if not modal_heading or "Add manual time" not in heading_text:
        return {
            "status": "success",
            "message": f"Manual time added: {params.start_time} - {params.end_time}",
            "date": params.date or "today",
            "memo": params.memo,
        }

    # Modal still open — check for real error messages (not info banners)
    error_el = await page.query_selector('.air3-modal .text-danger, .air3-modal [class*="error"]')
    if error_el:
        error_text = (await error_el.text_content() or "").strip()
        return {"status": "error", "message": error_text}

    return {"status": "unknown", "message": "Modal still open. Could not confirm if time was saved."}


async def _select_dropdown_option(page, modal, dropdown_index: int, value: str):
    """Select an option from an air3-dropdown by index and matching text.

    Handles Upwork's virtualized dropdowns by scrolling to render off-screen options.
    """
    # Open the dropdown
    await page.evaluate('''(index) => {
        const modal = document.querySelector('.air3-modal');
        if (!modal) return;
        const dropdowns = modal.querySelectorAll('.air3-dropdown');
        if (index < dropdowns.length) {
            const toggle = dropdowns[index].querySelector('[data-test="dropdown-toggle"]');
            if (toggle) toggle.click();
        }
    }''', dropdown_index)

    await asyncio.sleep(0.7)

    # Try to find and click the option, scrolling through virtualized list if needed
    for attempt in range(20):
        result = await page.evaluate('''(args) => {
            const [value, shouldScroll] = args;
            const modal = document.querySelector('.air3-modal');
            if (!modal) return 'no modal';

            const items = modal.querySelectorAll('.air3-menu-item');
            const valueLower = value.toLowerCase().trim();

            for (const item of items) {
                const text = item.textContent.trim().toLowerCase().split('\\n')[0].trim();
                if (text === valueLower || text.includes(valueLower)) {
                    item.click();
                    return 'selected: ' + item.textContent.trim().split('\\n')[0].trim();
                }
            }

            if (shouldScroll) {
                // Find the scrollable container and scroll down to load more items
                const menuList = modal.querySelector('.air3-menu-list, [role="listbox"], .air3-dropdown-menu');
                if (menuList) {
                    menuList.scrollTop += 300;
                }
            }

            return 'not found yet (' + items.length + ' visible)';
        }''', [value, attempt > 0])

        if result and result.startswith('selected:'):
            return result

        await asyncio.sleep(0.3)

    return f'option not found: {value} (scrolled through all items)'