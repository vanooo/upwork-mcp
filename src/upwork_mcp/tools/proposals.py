"""Proposal tools for Upwork MCP."""

import re

from pydantic import BaseModel, Field
from .. import cache
from ..browser.client import get_browser

# Internal cap used when (re-)scraping live, independent of what the caller
# asked for, so a single cached scrape can serve any limit up to this cap.
_MAX_SCRAPE = 50


class ProposalsParams(BaseModel):
    """Parameters for getting proposals."""
    status: str = Field(
        default="active",
        description="Filter by status: active, submitted, archived, or all"
    )
    limit: int = Field(default=20, ge=1, le=50, description="Maximum number of results")


class SubmitProposalParams(BaseModel):
    """Parameters for submitting a proposal."""
    job_url: str = Field(description="Full Upwork job URL")
    cover_letter: str = Field(description="Cover letter content")
    rate: float | None = Field(default=None, description="Proposed hourly rate (for hourly jobs)")
    bid: float | None = Field(default=None, description="Bid amount (for fixed-price jobs)")
    answers: list[str] | None = Field(default=None, description="Answers to screening questions")


async def get_proposals(params: ProposalsParams) -> list[dict]:
    """Get your submitted proposals on Upwork.

    Returns a list of proposals with job title, status, bid amount, and dates.
    """
    status = params.status.lower()

    cached = cache.get_cached("proposals", status)
    if cached is not None:
        return cached[:params.limit]

    browser = get_browser()
    await browser.ensure_logged_in()
    page = await browser.get_page()

    # Upwork's proposals page has three tabs: Active (which itself contains both
    # "active proposal" invitations and "submitted proposals"), Referrals, and
    # Archived. Map the requested status onto the tab(s) that hold it.
    urls = {
        "active": ["https://www.upwork.com/nx/proposals/"],
        "submitted": ["https://www.upwork.com/nx/proposals/"],
        "archived": ["https://www.upwork.com/nx/proposals/archived"],
        "all": [
            "https://www.upwork.com/nx/proposals/",
            "https://www.upwork.com/nx/proposals/archived",
        ],
    }.get(status, ["https://www.upwork.com/nx/proposals/"])

    proposals = []
    for url in urls:
        await page.goto(url, wait_until="networkidle")

        try:
            await page.wait_for_selector('table.up-proposals-list__block', timeout=10000)
        except Exception:
            continue

        row_els = await page.query_selector_all('tr[data-qa^="item"]')
        for el in row_els:
            if len(proposals) >= _MAX_SCRAPE:
                break
            try:
                proposal = await _extract_proposal(el)
                if proposal:
                    proposals.append(proposal)
            except Exception:
                continue

        if len(proposals) >= _MAX_SCRAPE:
            break

    cache.set_cached("proposals", proposals, status)
    return proposals[:params.limit]


async def _extract_proposal(el) -> dict | None:
    """Extract proposal data from a proposals-table row."""
    proposal = {}

    # Job title / URL
    title_el = await el.query_selector('td[data-cy="job-info"] a')
    if title_el:
        proposal["job_title"] = (await title_el.text_content() or "").strip()
        href = await title_el.get_attribute("href")
        if href:
            proposal["job_url"] = href if href.startswith("http") else f"https://www.upwork.com{href}"

    if not proposal.get("job_title"):
        return None

    # Received/submitted date (e.g. "Received Jul 2, 2026" / "4 days ago")
    time_el = await el.query_selector('td[data-cy="time-slot"]')
    if time_el:
        proposal["submitted"] = " ".join((await time_el.text_content() or "").split())

    # Client viewed
    views_el = await el.query_selector('td[data-cy="proposal-views-slot"]')
    if views_el:
        views_text = (await views_el.text_content() or "")
        proposal["client_viewed"] = "viewed by client" in views_text.lower()

    # Boosted/outbid badge doubles as a rough proposal status indicator
    badge_el = await el.query_selector('.sponsored-proposal-badge')
    if badge_el:
        proposal["boost_status"] = (await badge_el.text_content() or "").strip()

    return proposal


async def get_proposal_details(proposal_url: str) -> dict:
    """Get detailed information about a specific proposal.

    Args:
        proposal_url: URL to the proposal

    Returns details including cover letter, bid, and any messages.
    """
    cached = cache.get_cached("proposal_details", proposal_url)
    if cached is not None:
        return cached

    browser = get_browser()
    await browser.ensure_logged_in()
    page = await browser.get_page()

    await page.goto(proposal_url, wait_until="domcontentloaded")

    details = {"url": proposal_url}

    # Cover letter (heading text "Cover letter" is duplicated inside the container)
    cover_el = await page.query_selector('[data-cy="cover-letter-section"]')
    if cover_el:
        text = (await cover_el.inner_text() or "").strip()
        details["cover_letter"] = re.sub(r'^Cover letter\s*', '', text).strip()

    # Proposed terms (hourly rate or fixed bid, plus take-home after fees)
    terms_el = await page.query_selector('[data-test="terms-review"]')
    if terms_el:
        terms_text = await terms_el.inner_text()
        rate_match = re.search(r'\$[\d,.]+\s*/\s*hr', terms_text)
        if rate_match:
            details["rate"] = rate_match.group(0)
        else:
            bid_match = re.search(r'\$[\d,.]+', terms_text)
            if bid_match:
                details["bid"] = bid_match.group(0)

    cache.set_cached("proposal_details", details, proposal_url)
    return details


async def submit_proposal(params: SubmitProposalParams) -> dict:
    """Submit a proposal to an Upwork job.

    IMPORTANT: This is a sensitive action that will spend Connects.
    Make sure the cover letter and rate/bid are correct before submitting.

    Returns submission status and connects used.
    """
    browser = get_browser()
    await browser.ensure_logged_in()
    page = await browser.get_page()

    # Navigate to job page first
    await page.goto(params.job_url, wait_until="networkidle")

    # Click apply button
    apply_btn = await page.query_selector('[data-test="apply-button"], button:has-text("Apply Now")')
    if not apply_btn:
        return {"status": "error", "message": "Apply button not found. Job may be closed or unavailable."}

    await apply_btn.click()
    await page.wait_for_load_state("networkidle")

    # Fill in rate/bid
    if params.rate:
        rate_input = await page.query_selector('[data-test="hourly-rate-input"], input[name*="rate"]')
        if rate_input:
            await rate_input.fill(str(params.rate))

    if params.bid:
        bid_input = await page.query_selector('[data-test="bid-input"], input[name*="bid"], input[name*="amount"]')
        if bid_input:
            await bid_input.fill(str(params.bid))

    # Fill cover letter
    cover_textarea = await page.query_selector('[data-test="cover-letter-input"], textarea[name*="cover"], textarea')
    if cover_textarea:
        await cover_textarea.fill(params.cover_letter)

    # Answer screening questions if provided
    if params.answers:
        question_inputs = await page.query_selector_all('[data-test="question-input"], .question-answer textarea, .screening-question textarea')
        for i, answer in enumerate(params.answers):
            if i < len(question_inputs):
                await question_inputs[i].fill(answer)

    # Check for connects required
    connects_el = await page.query_selector('[data-test="connects-required"], .connects-info')
    connects_required = 0
    if connects_el:
        text = (await connects_el.text_content() or "")
        import re
        numbers = re.findall(r'\d+', text)
        if numbers:
            connects_required = int(numbers[0])

    # Submit the proposal
    submit_btn = await page.query_selector('[data-test="submit-proposal"], button[type="submit"]:has-text("Submit"), button:has-text("Send")')
    if not submit_btn:
        return {"status": "error", "message": "Submit button not found"}

    await submit_btn.click()

    # Wait for confirmation
    try:
        await page.wait_for_selector('[data-test="proposal-submitted"], .success-message', timeout=15000)
        cache.invalidate("proposals")
        return {
            "status": "submitted",
            "connects_used": connects_required,
            "message": "Proposal submitted successfully"
        }
    except Exception:
        # Check for error message
        error_el = await page.query_selector('[data-test="error-message"], .error, .alert-danger')
        if error_el:
            error_text = (await error_el.text_content() or "").strip()
            return {"status": "error", "message": error_text}

        return {"status": "unknown", "message": "Could not confirm submission status"}


async def withdraw_proposal(proposal_url: str) -> dict:
    """Withdraw a submitted proposal.

    Args:
        proposal_url: URL to the proposal to withdraw

    Returns withdrawal status.
    """
    browser = get_browser()
    await browser.ensure_logged_in()
    page = await browser.get_page()

    await page.goto(proposal_url, wait_until="networkidle")

    # Find withdraw button
    withdraw_btn = await page.query_selector('[data-test="withdraw-button"], button:has-text("Withdraw")')
    if not withdraw_btn:
        return {"status": "error", "message": "Withdraw button not found. Proposal may already be closed."}

    await withdraw_btn.click()

    # Confirm withdrawal in modal
    confirm_btn = await page.query_selector('[data-test="confirm-withdraw"], button:has-text("Yes"), button:has-text("Confirm")')
    if confirm_btn:
        await confirm_btn.click()

    try:
        await page.wait_for_selector('[data-test="withdrawal-confirmed"], .success', timeout=10000)
        cache.invalidate("proposals")
        cache.invalidate("proposal_details", proposal_url)
        return {"status": "withdrawn", "message": "Proposal withdrawn successfully"}
    except Exception:
        return {"status": "unknown", "message": "Could not confirm withdrawal"}
