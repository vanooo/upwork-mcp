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

    url = "https://www.upwork.com/nx/jobs/"
    await page.goto(url, wait_until="networkidle")
    await asyncio.sleep(3)

    jobs = []

    # Wait for job tiles to appear
    try:
        await page.wait_for_selector(
            '[data-test="job-tile"], .job-tile, .job-row, article, section',
            timeout=10000,
        )
    except Exception:
        pass

    # Try data-test tiles first, then fall back to article/section elements
    job_els = await page.query_selector_all(
        '[data-test="job-tile"], [data-test="JobTile"], .job-tile, .job-row'
    )
    if not job_els:
        job_els = await page.query_selector_all("article, section")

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

    # Title + URL — look for a heading link first
    try:
        title_el = await el.query_selector(
            '[data-test="job-title"] a, [data-test="JobTitle"] a, h2 a, h3 a, h4 a, a[href*="/jobs/"]'
        )
        if title_el:
            job["title"] = (await title_el.text_content() or "").strip()
            href = await title_el.get_attribute("href")
            if href:
                job["url"] = href if href.startswith("http") else f"https://www.upwork.com{href}"
    except Exception:
        pass

    # Fall back: plain heading text (no link)
    if not job.get("title"):
        try:
            heading_el = await el.query_selector("h2, h3, h4, [data-test='job-title'], [data-test='JobTitle']")
            if heading_el:
                job["title"] = (await heading_el.text_content() or "").strip()
        except Exception:
            pass

    if not job.get("title"):
        return None

    # Job ID — from URL or data attribute
    try:
        url = job.get("url", "")
        import re
        m = re.search(r"/jobs/(?:~)?([A-Za-z0-9]+)", url)
        if m:
            job["job_id"] = m.group(1)
    except Exception:
        pass

    # Status
    try:
        status_el = await el.query_selector(
            '[data-test="job-status"], [data-test="JobStatus"], .status-badge, .job-status, [class*="status"]'
        )
        if status_el:
            job["status"] = (await status_el.text_content() or "").strip()
    except Exception:
        pass

    # Applicants count
    try:
        applicants_el = await el.query_selector(
            '[data-test="applicants-count"], [data-test="ApplicantsCount"], [class*="applicant"]'
        )
        if applicants_el:
            job["applicants_count"] = (await applicants_el.text_content() or "").strip()
        else:
            # Fall back: scan spans/divs for "applicant" text
            spans = await el.query_selector_all("span, div")
            for span in spans:
                text = (await span.text_content() or "").strip()
                if "applicant" in text.lower() and len(text) < 60:
                    job["applicants_count"] = text
                    break
    except Exception:
        pass

    # Proposals count
    try:
        proposals_el = await el.query_selector(
            '[data-test="proposals-count"], [data-test="ProposalsCount"], [class*="proposal"]'
        )
        if proposals_el:
            job["proposals_count"] = (await proposals_el.text_content() or "").strip()
    except Exception:
        pass

    # Budget
    try:
        budget_el = await el.query_selector(
            '[data-test="budget"], [data-test="Budget"], [class*="budget"], [class*="rate"]'
        )
        if budget_el:
            job["budget"] = (await budget_el.text_content() or "").strip()
        else:
            spans = await el.query_selector_all("span, strong")
            for span in spans:
                text = (await span.text_content() or "").strip()
                if "$" in text and len(text) < 60:
                    job["budget"] = text
                    break
    except Exception:
        pass

    # Posted date
    try:
        date_el = await el.query_selector(
            '[data-test="posted-date"], [data-test="PostedDate"], time, [class*="date"], [class*="posted"]'
        )
        if date_el:
            job["posted_date"] = (await date_el.text_content() or "").strip()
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
        m = re.search(r"/jobs/(?:~)?([A-Za-z0-9]+)", job_url)
        if m:
            job_id = m.group(1)
            applicants_url = f"https://www.upwork.com/nx/jobs/~{job_id}/applicants"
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
            '[data-test="applicant-tile"], [data-test="ApplicantTile"], .applicant-card, .proposal-row',
            timeout=10000,
        )
    except Exception:
        pass

    applicant_els = await page.query_selector_all(
        '[data-test="applicant-tile"], [data-test="ApplicantTile"], .applicant-card, .proposal-row'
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
    """Extract a single applicant card into a dict."""
    applicant: dict = {}

    # Freelancer name + profile URL
    try:
        name_el = await el.query_selector(
            '[data-test="freelancer-name"] a, [data-test="FreelancerName"] a, '
            'a[href*="/freelancers/"], a[href*="/profile/"]'
        )
        if name_el:
            applicant["freelancer_name"] = (await name_el.text_content() or "").strip()
            href = await name_el.get_attribute("href")
            if href:
                applicant["freelancer_url"] = href if href.startswith("http") else f"https://www.upwork.com{href}"
        if not applicant.get("freelancer_name"):
            name_el2 = await el.query_selector(
                '[data-test="freelancer-name"], [data-test="FreelancerName"], h3, h4'
            )
            if name_el2:
                applicant["freelancer_name"] = (await name_el2.text_content() or "").strip()
    except Exception:
        pass

    if not applicant.get("freelancer_name"):
        return None

    # Profile title / headline
    try:
        title_el = await el.query_selector(
            '[data-test="freelancer-title"], [data-test="FreelancerTitle"], '
            '[class*="title"], [class*="headline"], p'
        )
        if title_el:
            applicant["title"] = (await title_el.text_content() or "").strip()
    except Exception:
        pass

    # Country / location
    try:
        country_el = await el.query_selector(
            '[data-test="location"], [data-test="Location"], [class*="location"], [class*="country"]'
        )
        if country_el:
            applicant["country"] = (await country_el.text_content() or "").strip()
    except Exception:
        pass

    # Hourly rate
    try:
        rate_el = await el.query_selector(
            '[data-test="hourly-rate"], [data-test="HourlyRate"], '
            '[class*="hourly"], [class*="rate"]'
        )
        if rate_el:
            applicant["hourly_rate"] = (await rate_el.text_content() or "").strip()
    except Exception:
        pass

    # Total earnings
    try:
        earnings_el = await el.query_selector(
            '[data-test="total-earnings"], [data-test="TotalEarnings"], [class*="earnings"], [class*="earned"]'
        )
        if earnings_el:
            applicant["total_earnings"] = (await earnings_el.text_content() or "").strip()
    except Exception:
        pass

    # Job Success Score
    try:
        jss_el = await el.query_selector(
            '[data-test="job-success-score"], [data-test="JobSuccessScore"], '
            '[class*="job-success"], [class*="jss"], [class*="score"]'
        )
        if jss_el:
            applicant["job_success_score"] = (await jss_el.text_content() or "").strip()
    except Exception:
        pass

    # Cover letter excerpt
    try:
        cover_el = await el.query_selector(
            '[data-test="cover-letter"], [data-test="CoverLetter"], '
            '[class*="cover-letter"], [class*="coverLetter"]'
        )
        if cover_el:
            text = (await cover_el.text_content() or "").strip()
            applicant["cover_letter_excerpt"] = text[:200]
    except Exception:
        pass

    # Proposal / application URL
    try:
        proposal_link = await el.query_selector(
            'a[href*="/proposal"], a[href*="/applicant"], a[href*="/hire/"]'
        )
        if proposal_link:
            href = await proposal_link.get_attribute("href")
            if href:
                applicant["proposal_url"] = href if href.startswith("http") else f"https://www.upwork.com{href}"
    except Exception:
        pass

    # Application status
    try:
        status_el = await el.query_selector(
            '[data-test="application-status"], [data-test="ApplicationStatus"], '
            '[class*="status"]'
        )
        if status_el:
            applicant["status"] = (await status_el.text_content() or "").strip()
    except Exception:
        pass

    # Proposed bid (fixed-price)
    try:
        bid_el = await el.query_selector(
            '[data-test="proposed-bid"], [data-test="ProposedBid"], [class*="bid"]'
        )
        if bid_el:
            applicant["proposed_bid"] = (await bid_el.text_content() or "").strip()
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
