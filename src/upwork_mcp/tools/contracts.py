"""Contract tools for Upwork MCP."""

from pydantic import BaseModel, Field
from .. import cache
from ..browser.client import get_browser

_MAX_SCRAPE = 50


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

    cached = cache.get_cached("contracts", params.status)
    if cached is not None:
        return cached[:params.limit]

    browser = get_browser()
    await browser.ensure_logged_in()
    page = await browser.get_page()

    # "active" has its own dashboard with a distinct tile layout
    # (section[data-test="contract-tile-<id>"]); "ended"/"all" are both served
    # from the contract-history lister (section[data-test="contract-<id>"]),
    # which mixes active and ended contracts and must be filtered by badge text.
    # domcontentloaded, not networkidle: both pages keep background network
    # activity going (polling/websockets) and never truly go idle, which made
    # networkidle time out intermittently. The selector wait below is the real gate.
    if params.status == "active":
        await page.goto("https://www.upwork.com/nx/wm/freelancer/home", wait_until="domcontentloaded")
        row_selector = 'section[data-test^="contract-tile-"]'
    else:
        await page.goto("https://www.upwork.com/nx/wm/freelancer/contracts", wait_until="domcontentloaded")
        row_selector = 'section[data-test^="contract-"]:not([data-test*="tile"])'

    try:
        await page.wait_for_selector(row_selector, timeout=15000)
    except Exception:
        return []

    contract_els = await page.query_selector_all(row_selector)

    contracts = []
    for el in contract_els:
        try:
            contract = await _extract_contract(el)
        except Exception:
            continue
        if not contract:
            continue
        if params.status == "ended" and contract.get("status", "").lower() != "ended":
            continue
        contracts.append(contract)
        if len(contracts) >= _MAX_SCRAPE:
            break

    cache.set_cached("contracts", contracts, params.status)
    return contracts[:params.limit]


async def _extract_contract(el) -> dict | None:
    """Extract contract data from a contract tile/section element."""
    contract = {}

    title_el = await el.query_selector('h2[data-test$="-title"]')
    if title_el:
        contract["title"] = (await title_el.text_content() or "").strip()

    if not contract.get("title"):
        return None

    hired_by_el = await el.query_selector('p[data-test="hired-by-label"]')
    if hired_by_el:
        contract["client_name"] = (await hired_by_el.text_content() or "").strip().removeprefix("Hired by").strip()

    company_el = await el.query_selector('p[data-test="client-company-name"]')
    if company_el:
        contract["client_company"] = (await company_el.text_content() or "").strip()

    badge_label_el = await el.query_selector('div[data-test^="badge-label-"]')
    if badge_label_el:
        contract["status"] = (await badge_label_el.text_content() or "").strip()

    rate_el = await el.query_selector('span[data-test="rate-info"], div[data-test="charge-rate"]')
    if rate_el:
        contract["rate"] = " ".join((await rate_el.text_content() or "").split())

    dates_el = await el.query_selector('div[data-test$="-dates"], div[data-test="tile-dates"]')
    if dates_el:
        dates_text = " ".join((await dates_el.text_content() or "").split())
        if " - " in dates_text:
            start, _, end = dates_text.partition(" - ")
            contract["start_date"] = start.strip()
            contract["end_date"] = end.strip()
        else:
            contract["start_date"] = dates_text

    return contract


async def get_contract_details(contract_url: str) -> dict:
    """Get detailed information about a specific contract.

    Args:
        contract_url: URL to the contract

    Returns full contract details including milestones, hours logged, and feedback.
    """
    cached = cache.get_cached("contract_details", contract_url)
    if cached is not None:
        return cached

    browser = get_browser()
    await browser.ensure_logged_in()
    page = await browser.get_page()

    # domcontentloaded, not networkidle: Upwork's nx pages keep background
    # network activity going and can make networkidle time out intermittently.
    await page.goto(contract_url, wait_until="domcontentloaded")

    details = {"url": contract_url}

    # Job title
    title_el = await page.query_selector('[data-test="job-title"], h1, .job-title')
    if title_el:
        details["title"] = (await title_el.text_content() or "").strip()

    # Client name
    client_el = await page.query_selector('[data-test="client-name"], .client-name')
    if client_el:
        details["client_name"] = (await client_el.text_content() or "").strip()

    # Contract status
    status_el = await page.query_selector('[data-test="contract-status"], .status')
    if status_el:
        details["status"] = (await status_el.text_content() or "").strip()

    # Contract type
    type_el = await page.query_selector('[data-test="contract-type"], .type')
    if type_el:
        details["type"] = (await type_el.text_content() or "").strip()

    # Rate
    rate_el = await page.query_selector('[data-test="rate"], .hourly-rate')
    if rate_el:
        details["rate"] = (await rate_el.text_content() or "").strip()

    # Weekly limit (for hourly)
    limit_el = await page.query_selector('[data-test="weekly-limit"], .weekly-limit')
    if limit_el:
        details["weekly_limit"] = (await limit_el.text_content() or "").strip()

    # Total earned
    earned_el = await page.query_selector('[data-test="total-earned"], .total-earned')
    if earned_el:
        details["total_earned"] = (await earned_el.text_content() or "").strip()

    # Hours this week (for hourly)
    hours_el = await page.query_selector('[data-test="hours-this-week"], .hours-week')
    if hours_el:
        details["hours_this_week"] = (await hours_el.text_content() or "").strip()

    # Total hours
    total_hours_el = await page.query_selector('[data-test="total-hours"], .total-hours')
    if total_hours_el:
        details["total_hours"] = (await total_hours_el.text_content() or "").strip()

    # Milestones (for fixed-price)
    milestones = []
    milestone_els = await page.query_selector_all('[data-test="milestone"], .milestone-item')
    for el in milestone_els:
        ms = {}
        ms_title = await el.query_selector('.milestone-title, [data-test="title"]')
        if ms_title:
            ms["title"] = (await ms_title.text_content() or "").strip()
        ms_amount = await el.query_selector('.amount, [data-test="amount"]')
        if ms_amount:
            ms["amount"] = (await ms_amount.text_content() or "").strip()
        ms_status = await el.query_selector('.status, [data-test="status"]')
        if ms_status:
            ms["status"] = (await ms_status.text_content() or "").strip()
        if ms.get("title"):
            milestones.append(ms)
    if milestones:
        details["milestones"] = milestones

    # Feedback (if ended)
    feedback = {}
    feedback_el = await page.query_selector('[data-test="feedback-section"], .feedback')
    if feedback_el:
        rating_el = await feedback_el.query_selector('[data-test="rating"], .rating')
        if rating_el:
            feedback["rating"] = (await rating_el.text_content() or "").strip()
        comment_el = await feedback_el.query_selector('[data-test="comment"], .comment')
        if comment_el:
            feedback["comment"] = (await comment_el.text_content() or "").strip()
    if feedback:
        details["feedback"] = feedback

    # Start/end dates
    start_el = await page.query_selector('[data-test="start-date"], .start-date')
    if start_el:
        details["start_date"] = (await start_el.text_content() or "").strip()

    end_el = await page.query_selector('[data-test="end-date"], .end-date')
    if end_el:
        details["end_date"] = (await end_el.text_content() or "").strip()

    cache.set_cached("contract_details", details, contract_url)
    return details


async def get_work_diary(contract_url: str, week_offset: int = 0) -> dict:
    """Get work diary entries for a contract.

    Args:
        contract_url: URL to the contract
        week_offset: 0 for current week, 1 for last week, etc.

    Returns work diary with daily hours and screenshots.
    """
    diary_key = f"{contract_url}:{week_offset}"
    cached = cache.get_cached("work_diary", diary_key)
    if cached is not None:
        return cached

    browser = get_browser()
    await browser.ensure_logged_in()
    page = await browser.get_page()

    # Navigate to work diary
    # The exact URL structure may vary
    diary_url = contract_url.replace("/contracts/", "/work-diary/")
    await page.goto(diary_url, wait_until="domcontentloaded")

    diary = {"contract_url": contract_url, "days": []}

    # Extract daily entries
    day_els = await page.query_selector_all('[data-test="day-entry"], .day-row')

    for el in day_els:
        day = {}

        date_el = await el.query_selector('[data-test="date"], .date')
        if date_el:
            day["date"] = (await date_el.text_content() or "").strip()

        hours_el = await el.query_selector('[data-test="hours"], .hours')
        if hours_el:
            day["hours"] = (await hours_el.text_content() or "").strip()

        earnings_el = await el.query_selector('[data-test="earnings"], .earnings')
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

    cache.set_cached("work_diary", diary, diary_key)
    return diary
