"""Job search and details tools for Upwork MCP."""

import asyncio
import re
import urllib.parse
from pydantic import BaseModel, Field
from .. import cache
from ..browser.client import get_browser


class JobSearchParams(BaseModel):
    """Parameters for job search."""
    query: str = Field(description="Search keywords")
    experience_level: str | None = Field(
        default=None,
        description="Experience level: entry, intermediate, or expert"
    )
    job_type: str | None = Field(
        default=None,
        description="Job type: hourly or fixed"
    )
    limit: int = Field(default=10, ge=1, le=50, description="Maximum number of results")


class JobDetailsParams(BaseModel):
    """Parameters for getting job details."""
    job_url: str = Field(description="Full Upwork job URL or job ID")


async def search_jobs(params: JobSearchParams) -> list[dict]:
    """Search for jobs on Upwork matching the specified criteria.

    Returns a list of job summaries with title, budget, and URL.
    """
    browser = get_browser()
    page = await browser.get_page()

    # Build search URL. NOTE: /nx/find-work/best-matches ignores the `q` param
    # entirely and just shows the personalized recommendation feed regardless
    # of query — /nx/search/jobs/ is the real keyword-filtered search page.
    base_url = "https://www.upwork.com/nx/search/jobs/"
    query_params = {"q": params.query}

    if params.job_type:
        query_params["t"] = "0" if params.job_type.lower() == "hourly" else "1"

    if params.experience_level:
        level_map = {"entry": "1", "intermediate": "2", "expert": "3"}
        level = level_map.get(params.experience_level.lower())
        if level:
            query_params["contractor_tier"] = level

    url = f"{base_url}?{urllib.parse.urlencode(query_params)}"
    # domcontentloaded, not networkidle: this page keeps background network
    # activity going and can make networkidle time out intermittently.
    await page.goto(url, wait_until="domcontentloaded")
    try:
        await page.wait_for_selector('article[data-test="JobTile"]', timeout=15000)
    except Exception:
        return []

    jobs = []
    tiles = await page.query_selector_all('article[data-test="JobTile"]')

    for tile in tiles[:params.limit]:
        try:
            job = await _extract_job_tile(tile)
            if job:
                jobs.append(job)
        except Exception:
            continue

    return jobs


async def _extract_job_tile(tile) -> dict | None:
    """Extract a job summary from a search-results job tile, including the
    client-quality signal (payment verified, spend, rating, competition) that's
    already present on the list page without needing a per-job detail fetch."""
    job = {}

    title_link = await tile.query_selector('a[data-test^="job-tile-title-link"]')
    if not title_link:
        return None

    title = await title_link.text_content()
    href = await title_link.get_attribute("href")
    if not title or not href:
        return None

    job["title"] = title.strip()
    job["url"] = f"https://www.upwork.com{href}" if href.startswith("/") else href

    posted_el = await tile.query_selector('[data-test="job-pubilshed-date"]')
    if posted_el:
        job["posted"] = (await posted_el.text_content() or "").strip()

    job_type_el = await tile.query_selector('[data-test="job-type-label"]')
    if job_type_el:
        job["job_type"] = (await job_type_el.text_content() or "").strip()

    experience_el = await tile.query_selector('[data-test="experience-level"]')
    if experience_el:
        job["experience_level"] = (await experience_el.text_content() or "").strip()

    duration_el = await tile.query_selector('[data-test="duration-label"]')
    if duration_el:
        job["duration"] = (await duration_el.text_content() or "").strip()

    # Budget/rate: many hourly jobs don't disclose a rate upfront (the client
    # asks freelancers to propose one), so this is often absent — that's real
    # data, not a scraping failure.
    budget_el = await tile.query_selector('[data-test*="budget" i], [data-test*="rate-range" i]')
    if budget_el:
        job["budget"] = (await budget_el.text_content() or "").strip()

    desc_el = await tile.query_selector('[data-test*="JobDescription"]')
    if desc_el:
        job["description"] = (await desc_el.text_content() or "").strip()[:500]

    skill_els = await tile.query_selector_all('button[data-test="token"]')
    skills = [(await el.text_content() or "").strip() for el in skill_els]
    skills = [s for s in skills if s]
    if skills:
        job["skills"] = skills

    proposals_el = await tile.query_selector('[data-test="proposals-tier"]')
    if proposals_el:
        job["proposals"] = (await proposals_el.text_content() or "").strip()

    # Client-quality fields, already on the list page
    client = {}
    payment_el = await tile.query_selector('[data-test="payment-verified"]')
    if payment_el:
        payment_text = (await payment_el.text_content() or "")
        client["payment_verified"] = "unverified" not in payment_text.lower()

    feedback_el = await tile.query_selector('[data-test="total-feedback"]')
    if feedback_el:
        client["rating"] = (await feedback_el.text_content() or "").strip()

    spent_el = await tile.query_selector('[data-test="total-spent"]')
    if spent_el:
        client["total_spent"] = (await spent_el.text_content() or "").strip()

    location_el = await tile.query_selector('[data-test="location"]')
    if location_el:
        client["location"] = (await location_el.text_content() or "").strip()

    if client:
        job["client"] = client

    return job


async def get_job_details(params: JobDetailsParams) -> dict:
    """Get detailed information about a specific Upwork job posting.

    Returns comprehensive job details including description, client history,
    skills required, and application requirements.
    """
    # Normalize URL
    url = params.job_url
    if not url.startswith("http"):
        url = f"https://www.upwork.com/jobs/{url}"

    cached = cache.get_cached("job_details", url)
    if cached is not None:
        return cached

    browser = get_browser()
    page = await browser.get_page()

    await page.goto(url, wait_until="domcontentloaded")
    await asyncio.sleep(3)

    job = {"url": url}

    # Title (only non-empty h4 on the page)
    title_el = await page.query_selector("h4")
    if title_el:
        job["title"] = (await title_el.text_content() or "").strip()

    # Full description
    desc_el = await page.query_selector('[data-test="Description"]')
    if desc_el:
        job["description"] = (await desc_el.text_content() or "").strip()

    # Budget / job type / duration / experience are each rendered as an icon
    # (data-cy) with the label text in the shared parent <li>
    async def _icon_label(data_cy: str) -> str | None:
        el = await page.query_selector(f'[data-cy="{data_cy}"]')
        if not el:
            return None
        parent = await el.evaluate_handle("el => el.closest('li') || el.parentElement")
        parent_el = parent.as_element()
        text = await parent_el.text_content() if parent_el else None
        return " ".join((text or "").split()) or None

    budget = await _icon_label("clock-timelog")
    if budget:
        job["budget"] = budget

    hours_commitment = await _icon_label("clock-hourly")
    if hours_commitment:
        job["hours_per_week"] = hours_commitment

    duration = await _icon_label("duration3")
    if duration:
        job["project_length"] = duration

    experience_level = await _icon_label("expertise")
    if experience_level:
        job["experience_level"] = experience_level

    jss_req_el = await page.query_selector('[data-cy="min-success-score"]')
    if jss_req_el:
        job["job_success_score_required"] = (await jss_req_el.text_content() or "").strip()

    # Skills
    skill_els = await page.query_selector_all(".skills-list a.air3-badge")
    skills = [(await el.text_content() or "").strip() for el in skill_els]
    skills = [s for s in skills if s]
    if skills:
        job["skills"] = skills

    # Client info
    client = {}
    client_section = await page.query_selector('[data-test="about-client-container"]')
    if client_section:
        payment_text = (await client_section.text_content() or "")
        client["payment_verified"] = "payment method not verified" not in payment_text.lower()

    location_el = await page.query_selector('[data-qa="client-location"]')
    if location_el:
        client["location"] = " ".join((await location_el.text_content() or "").split())

    spend_el = await page.query_selector('[data-qa="client-spend"]')
    if spend_el:
        client["total_spent"] = (await spend_el.text_content() or "").strip()

    hires_el = await page.query_selector('[data-qa="client-hires"]')
    if hires_el:
        client["hires"] = (await hires_el.text_content() or "").strip()

    hourly_rate_el = await page.query_selector('[data-qa="client-hourly-rate"]')
    if hourly_rate_el:
        client["avg_hourly_rate_paid"] = (await hourly_rate_el.text_content() or "").strip()

    company_profile_el = await page.query_selector('[data-qa="client-company-profile"]')
    if company_profile_el:
        client["company_profile"] = " ".join((await company_profile_el.text_content() or "").split())

    member_since_el = await page.query_selector('[data-qa="client-contract-date"]')
    if member_since_el:
        client["member_since"] = (await member_since_el.text_content() or "").strip()

    job_stats_el = await page.query_selector('[data-qa="client-job-posting-stats"]')
    if job_stats_el:
        client["job_posting_stats"] = " ".join((await job_stats_el.text_content() or "").split())

    if client:
        job["client"] = client

    # Connects required to submit a proposal — rendered with no data-test/data-cy/
    # data-qa hook ("Send a proposal for: <N> Connects"), so matched by regex
    # against the page's own text like get_connects_balance's "Connects: N" parse.
    body_text = await page.evaluate("() => document.body.innerText")
    connects_match = re.search(r"Send a proposal for:\s*(\d+)\s*Connects", body_text or "")
    if connects_match:
        job["connects_required"] = int(connects_match.group(1))

    cache.set_cached("job_details", job, url)
    return job
