"""Proposal tools for Upwork MCP."""

import asyncio
from pydantic import BaseModel, Field
from ..browser.client import get_browser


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
    browser = get_browser()
    await browser.ensure_logged_in()
    page = await browser.get_page()

    url = "https://www.upwork.com/nx/proposals/"
    await page.goto(url, wait_until="domcontentloaded")

    # Click the right tab if not "active"
    if params.status.lower() == "archived":
        tab = await page.query_selector('button[role="tab"]:has-text("Archived")')
        if tab:
            await tab.click()
            await page.wait_for_selector('a[href*="/nx/proposals/"]', timeout=15000)

    proposals = await page.evaluate('''(limit) => {
        const results = [];

        // Find all proposal links
        const links = document.querySelectorAll('a[href*="/nx/proposals/"]');

        for (const link of links) {
            if (results.length >= limit) break;

            const proposal = {};
            const href = link.getAttribute('href');
            proposal.proposal_url = href.startsWith('http') ? href : 'https://www.upwork.com' + href;

            // Extract proposal ID — skip nav links without numeric ID
            const idMatch = href.match(/proposals\\/([0-9]+)/);
            if (!idMatch) continue;
            proposal.proposal_id = idMatch[1];

            // Job title from link text (remove "Boosted" suffix)
            let title = link.textContent.trim();
            if (title.endsWith('Boosted')) {
                title = title.replace(/\\s*Boosted$/, '');
                proposal.boosted = true;
            }
            proposal.job_title = title;

            // Look at surrounding elements for date, status, etc.
            // The link is inside a table/region. Look at siblings and parent children
            const parent = link.closest('table') || link.closest('[role="region"]') || link.parentElement;
            if (parent) {
                const allEls = parent.querySelectorAll('span, div, p');
                for (const el of allEls) {
                    const t = el.textContent.trim();

                    // Date like "Apr 8, 2026"
                    if (t.match(/^(Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Oct|Nov|Dec)\\s+\\d+,\\s+\\d{4}$/) && !proposal.submitted) {
                        proposal.submitted = t;
                    }

                    // Relative time like "10 hours ago", "5 days ago", "last week"
                    if ((t.includes('ago') || t.includes('last')) && t.length < 30 && !proposal.time_ago) {
                        proposal.time_ago = t;
                    }

                    // Status indicators
                    if (t === 'Viewed by client') proposal.client_viewed = true;
                    if (t === 'Boosted' || t === 'Boost outbid') proposal.boost_status = t;
                }
            }

            if (proposal.job_title && !proposal.job_title.includes('Search for jobs') && !proposal.job_title.includes('Manage your profile')) {
                results.push(proposal);
            }
        }
        return results;
    }''', params.limit)

    return proposals or []


async def get_proposal_details(proposal_url: str) -> dict:
    """Get detailed information about a specific proposal.

    Args:
        proposal_url: URL to the proposal (can be full URL or just proposal ID)

    Returns details including cover letter, bid, and any messages.
    """
    browser = get_browser()
    await browser.ensure_logged_in()
    page = await browser.get_page()

    # Normalize URL: accept both full URL and bare proposal ID
    if proposal_url.isdigit():
        proposal_url = f"https://www.upwork.com/nx/proposals/{proposal_url}"
    elif not proposal_url.startswith("http"):
        proposal_url = f"https://www.upwork.com{proposal_url}"

    await page.goto(proposal_url, wait_until="domcontentloaded")

    details = {"url": proposal_url}

    # Job title — try common selectors
    title_el = await page.query_selector('h1, h2, [data-test="job-title"], .job-title')
    if title_el:
        details["job_title"] = (await title_el.text_content() or "").strip()

    # Cover letter
    cover_el = await page.query_selector('[data-test="cover-letter"], .cover-letter, section:has-text("Cover Letter") p')
    if cover_el:
        details["cover_letter"] = (await cover_el.text_content() or "").strip()

    # Bid/Rate
    bid_el = await page.query_selector('[data-test="bid-amount"], .bid-amount')
    if bid_el:
        details["bid"] = (await bid_el.text_content() or "").strip()

    # Status
    status_el = await page.query_selector('[data-test="proposal-status"], .status')
    if status_el:
        details["status"] = (await status_el.text_content() or "").strip()

    # Client response/messages
    messages = []
    message_els = await page.query_selector_all('[data-test="message"], .message-item')
    for el in message_els:
        msg_text = await el.text_content()
        if msg_text:
            messages.append(msg_text.strip())
    details["messages"] = messages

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
    await page.goto(params.job_url, wait_until="domcontentloaded")

    # Click apply button
    apply_btn = await page.query_selector('[data-test="apply-button"], button:has-text("Apply Now")')
    if not apply_btn:
        return {"status": "error", "message": "Apply button not found. Job may be closed or unavailable."}

    await apply_btn.click()
    await page.wait_for_selector('textarea, [data-test="cover-letter-input"]', timeout=15000)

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

    await page.goto(proposal_url, wait_until="domcontentloaded")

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
        return {"status": "withdrawn", "message": "Proposal withdrawn successfully"}
    except Exception:
        return {"status": "unknown", "message": "Could not confirm withdrawal"}
