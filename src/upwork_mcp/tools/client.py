"""Client/employer-side tools for Upwork MCP."""

import asyncio
from pydantic import BaseModel, Field
from ..browser.client import get_browser


class ListMyJobsParams(BaseModel):
    """Parameters for listing posted jobs (none required)."""
    pass


class ApplicantsParams(BaseModel):
    """Parameters for getting applicants for a job."""
    job_url: str = Field(description="Full Upwork job URL (from upwork_list_my_jobs)")


class ApplicantDetailParams(BaseModel):
    """Parameters for getting full applicant/proposal detail."""
    proposal_url: str = Field(description="URL to the applicant's proposal")


async def list_my_jobs(_params: ListMyJobsParams | None = None) -> list[dict]:
    """List all jobs posted by the authenticated client on Upwork.

    Returns a list of posted jobs with title, status, applicant counts, and budget.
    """
    browser = get_browser()
    await browser.ensure_logged_in()
    page = await browser.get_page()

    url = "https://www.upwork.com/nx/wm/all-jobs/?statuses=open,drafts"
    await page.goto(url, wait_until="domcontentloaded")
    await asyncio.sleep(5)

    jobs = []

    # Wait for job items to appear
    try:
        await page.wait_for_selector(
            '.air3-card-section.qa-wm-opening-item',
            timeout=15000,
        )
    except Exception:
        pass

    # Select job cards
    job_els = await page.query_selector_all('.air3-card-section.qa-wm-opening-item')
    if not job_els:
        job_els = await page.query_selector_all('[class*="opening-item"], [class*="openings-tile"]')

    for el in job_els:
        try:
            job = await _extract_posted_job(el)
            if job:
                jobs.append(job)
        except Exception:
            continue

    return jobs


async def _extract_posted_job(el) -> dict | None:
    """Extract a single posted-job card into a dict."""
    job: dict = {}

    # Title + URL — find the heading link with applicants URL
    try:
        title_el = await el.query_selector('.openings-title-link, .qa-wm-opening-title-link-desktop')
        if title_el:
            job["title"] = (await title_el.text_content() or "").strip()
            href = await title_el.get_attribute("href")
            if href:
                job["url"] = href if href.startswith("http") else f"https://www.upwork.com{href}"
    except Exception:
        pass

    if not job.get("title"):
        try:
            heading_el = await el.query_selector("h2, h3, h4, [class*='openings-title']")
            if heading_el:
                job["title"] = (await heading_el.text_content() or "").strip()
        except Exception:
            pass

    if not job.get("title"):
        return None

    # Job ID — from URL (e.g. /ab/applicants/{jobId}/applicants)
    try:
        url = job.get("url", "")
        import re
        m = re.search(r"/ab/applicants/(\d+)", url)
        if m:
            job["job_id"] = m.group(1)
    except Exception:
        pass

    # Status (Public/Private etc.)
    try:
        status_el = await el.query_selector('.qa-wm-opening-status')
        if status_el:
            job["status"] = (await status_el.text_content() or "").strip()
    except Exception:
        pass

    # Posted date
    try:
        date_el = await el.query_selector('.qa-wm-opening-info')
        if date_el:
            job["posted_date"] = (await date_el.text_content() or "").strip()
    except Exception:
        pass

    # Proposals count
    try:
        proposals_el = await el.query_selector('[data-test="total-applicants"]')
        if proposals_el:
            count = (await proposals_el.text_content() or "").strip()
            job["applicants_count"] = count
    except Exception:
        pass

    # New proposals
    try:
        new_el = await el.query_selector('[data-test="new-applicants"]')
        if new_el:
            job["new_applicants"] = (await new_el.text_content() or "").strip()
    except Exception:
        pass

    # Messaged count
    try:
        msg_el = await el.query_selector('[data-test="total-messaged"]')
        if msg_el:
            job["messaged_count"] = (await msg_el.text_content() or "").strip()
    except Exception:
        pass

    # Hired count
    try:
        hired_el = await el.query_selector('[data-test="total-hired"]')
        if hired_el:
            job["hired_count"] = (await hired_el.text_content() or "").strip()
    except Exception:
        pass

    return job


async def get_applicants(params: ApplicantsParams) -> list[dict]:
    """Get all applicants for a specific job posted by the authenticated client.

    Returns a list of applicant summaries with name, rate, JSS, and cover letter excerpt.
    """
    browser = get_browser()
    await browser.ensure_logged_in()
    page = await browser.get_page()

    # Build the applicants URL from the job URL
    job_url = params.job_url.rstrip("/")
    if "/applicants" not in job_url:
        # Extract job ID and build the applicants page URL
        import re
        m = re.search(r"/ab/applicants/(\d+)", job_url)
        if m:
            job_id = m.group(1)
            applicants_url = f"https://www.upwork.com/ab/applicants/{job_id}/applicants"
        else:
            # Just append /applicants as a best-effort
            applicants_url = f"{job_url}/applicants"
    else:
        applicants_url = job_url

    await page.goto(applicants_url, wait_until="networkidle")
    await asyncio.sleep(3)

    applicants = []

    try:
        await page.wait_for_selector(
            '[data-test="FreelancerTileProposal ProposalTile"]',
            timeout=10000,
        )
    except Exception:
        pass

    applicant_els = await page.query_selector_all(
        '[data-test="FreelancerTileProposal ProposalTile"]'
    )
    if not applicant_els:
        applicant_els = await page.query_selector_all("article, li[class*='applicant'], li[class*='proposal']")

    for el in applicant_els:
        try:
            applicant = await _extract_applicant(el)
            if applicant:
                applicants.append(applicant)
        except Exception:
            continue

    return applicants


async def _extract_applicant(el) -> dict | None:
    """Extract a single applicant card into a dict.

    The cards are complex Vue components so class-based selectors are unreliable.
    Strategy: get the card's full innerText and parse fields via known patterns,
    with targeted DOM queries only for structured sub-elements.
    """
    import re

    try:
        text = (await el.inner_text() or "").strip()
    except Exception:
        return None

    if not text:
        return None

    applicant: dict = {}

    # --- Name: prefer TileIdentity element, fall back to first text line ---
    try:
        identity_el = await el.query_selector('[data-test="TileIdentity"]')
        if identity_el:
            name_span = await identity_el.query_selector('span.text-base-sm')
            if name_span:
                applicant["freelancer_name"] = (await name_span.text_content() or "").strip()
            if not applicant.get("freelancer_name"):
                for span in await identity_el.query_selector_all('span'):
                    t = (await span.text_content() or "").strip()
                    if t:
                        applicant["freelancer_name"] = t
                        break
    except Exception:
        pass

    if not applicant.get("freelancer_name"):
        lines = [l.strip() for l in text.split('\n') if l.strip()]
        if lines:
            applicant["freelancer_name"] = lines[0]

    if not applicant.get("freelancer_name"):
        return None

    # --- Profile URL ---
    try:
        profile_link = await el.query_selector('a[href*="/freelancers/"], a[href*="/profile/"]')
        if profile_link:
            href = await profile_link.get_attribute("href")
            if href:
                applicant["freelancer_url"] = href if href.startswith("http") else f"https://www.upwork.com{href}"
    except Exception:
        pass

    # --- Hourly rate: "$25.00/hr" ---
    rate_m = re.search(r'\$(\d+(?:\.\d+)?)/hr', text)
    if rate_m:
        applicant["hourly_rate"] = f"${rate_m.group(1)}/hr"

    # --- Job Success Score: "100% Job Success" ---
    jss_m = re.search(r'(\d+)%\s*Job\s*Success', text, re.IGNORECASE)
    if jss_m:
        applicant["job_success_score"] = f"{jss_m.group(1)}% Job Success"

    # --- Best Match / Boosted badge ---
    try:
        badge_el = await el.query_selector('[data-test="BestMatchBadge"]')
        if badge_el:
            badge_text = (await badge_el.text_content() or "").strip()
            if badge_text:
                applicant["badge"] = badge_text
    except Exception:
        pass

    # --- Cover letter excerpt: text after "Cover letter - " ---
    cover_m = re.search(r'Cover letter\s*[-–]\s*(.+?)(?:\n|$)', text, re.IGNORECASE)
    if cover_m:
        applicant["cover_letter_excerpt"] = cover_m.group(1).strip()[:300]

    # --- Proposal URL ---
    try:
        proposal_link = await el.query_selector('a[href*="/proposal"], a[href*="/applicant"]')
        if proposal_link:
            href = await proposal_link.get_attribute("href")
            if href:
                applicant["proposal_url"] = href if href.startswith("http") else f"https://www.upwork.com{href}"
    except Exception:
        pass

    return applicant


async def get_applicant_detail(params: ApplicantDetailParams) -> dict:
    """Get full details of a specific applicant's proposal.

    Returns full cover letter, profile info, skills, and messages.
    """
    browser = get_browser()
    await browser.ensure_logged_in()
    page = await browser.get_page()

    await page.goto(params.proposal_url, wait_until="networkidle")
    await asyncio.sleep(3)

    detail: dict = {"url": params.proposal_url}

    # Freelancer name
    try:
        name_el = await page.query_selector(
            '[data-test="freelancer-name"], [data-test="FreelancerName"], h1, h2'
        )
        if name_el:
            detail["freelancer_name"] = (await name_el.text_content() or "").strip()
    except Exception:
        pass

    # Freelancer title/headline
    try:
        title_el = await page.query_selector(
            '[data-test="freelancer-title"], [data-test="FreelancerTitle"], '
            '[class*="title"], [class*="headline"]'
        )
        if title_el:
            detail["freelancer_title"] = (await title_el.text_content() or "").strip()
    except Exception:
        pass

    # Country
    try:
        country_el = await page.query_selector(
            '[data-test="location"], [data-test="Location"], [class*="location"], [class*="country"]'
        )
        if country_el:
            detail["freelancer_country"] = (await country_el.text_content() or "").strip()
    except Exception:
        pass

    # Hourly rate / bid amount
    try:
        rate_el = await page.query_selector(
            '[data-test="hourly-rate"], [data-test="HourlyRate"], [class*="hourly"]'
        )
        if rate_el:
            detail["hourly_rate"] = (await rate_el.text_content() or "").strip()
    except Exception:
        pass

    try:
        bid_el = await page.query_selector(
            '[data-test="bid-amount"], [data-test="BidAmount"], [class*="bid-amount"]'
        )
        if bid_el:
            detail["bid_amount"] = (await bid_el.text_content() or "").strip()
    except Exception:
        pass

    # Full cover letter
    try:
        cover_el = await page.query_selector(
            '[data-test="cover-letter"], [data-test="CoverLetter"], [class*="cover-letter"]'
        )
        if cover_el:
            detail["cover_letter"] = (await cover_el.text_content() or "").strip()
    except Exception:
        pass

    # Job Success Score
    try:
        jss_el = await page.query_selector(
            '[data-test="job-success-score"], [data-test="JobSuccessScore"], '
            '[class*="job-success"], [class*="jss"]'
        )
        if jss_el:
            detail["job_success_score"] = (await jss_el.text_content() or "").strip()
    except Exception:
        pass

    # Total earnings
    try:
        earnings_el = await page.query_selector(
            '[data-test="total-earnings"], [data-test="TotalEarnings"], [class*="earnings"]'
        )
        if earnings_el:
            detail["total_earnings"] = (await earnings_el.text_content() or "").strip()
    except Exception:
        pass

    # Total hours
    try:
        hours_el = await page.query_selector(
            '[data-test="total-hours"], [data-test="TotalHours"], [class*="hours"]'
        )
        if hours_el:
            detail["total_hours"] = (await hours_el.text_content() or "").strip()
    except Exception:
        pass

    # Skills
    try:
        skill_els = await page.query_selector_all(
            '[data-test="skill"], [class*="skill-badge"], [class*="skillBadge"], button[class*="skill"]'
        )
        skills = []
        for el in skill_els:
            text = (await el.text_content() or "").strip()
            if text and len(text) < 40:
                skills.append(text)
        if skills:
            detail["skills"] = skills
    except Exception:
        pass

    # English level
    try:
        english_el = await page.query_selector(
            '[data-test="english-level"], [data-test="EnglishLevel"], [class*="english"]'
        )
        if english_el:
            detail["english_level"] = (await english_el.text_content() or "").strip()
    except Exception:
        pass

    # Portfolio items
    try:
        portfolio_els = await page.query_selector_all(
            '[data-test="portfolio-item"], [class*="portfolio-item"], [class*="portfolioItem"]'
        )
        portfolio = []
        for el in portfolio_els:
            text = (await el.text_content() or "").strip()
            if text:
                portfolio.append(text[:100])
        if portfolio:
            detail["portfolio_items"] = portfolio
    except Exception:
        pass

    # Application status
    try:
        status_el = await page.query_selector(
            '[data-test="application-status"], [data-test="ApplicationStatus"], [class*="status"]'
        )
        if status_el:
            detail["status"] = (await status_el.text_content() or "").strip()
    except Exception:
        pass

    # Messages exchanged
    try:
        message_els = await page.query_selector_all(
            '[data-test="message"], [data-test="Message"], .message-item, [class*="message"]'
        )
        messages = []
        for el in message_els:
            text = (await el.text_content() or "").strip()
            if text:
                messages.append(text)
        detail["messages"] = messages
    except Exception:
        detail["messages"] = []

    return detail
