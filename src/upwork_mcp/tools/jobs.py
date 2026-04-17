"""Job search and details tools for Upwork MCP."""

import re
import asyncio
import urllib.parse
from pydantic import BaseModel, Field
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

    # Build search URL
    base_url = "https://www.upwork.com/nx/find-work/best-matches"
    query_params = {"q": params.query}

    if params.job_type:
        query_params["t"] = "0" if params.job_type.lower() == "hourly" else "1"

    if params.experience_level:
        level_map = {"entry": "1", "intermediate": "2", "expert": "3"}
        level = level_map.get(params.experience_level.lower())
        if level:
            query_params["contractor_tier"] = level

    url = f"{base_url}?{urllib.parse.urlencode(query_params)}"
    await page.goto(url, wait_until="domcontentloaded")
    await asyncio.sleep(3)

    jobs = []

    # Extract jobs using JS for better performance and accuracy
    jobs = await page.evaluate('''(limit) => {
        const results = [];
        // Each job is in a section/region with a heading link to /jobs/
        const sections = document.querySelectorAll('section, [role="region"]');

        for (const section of sections) {
            if (results.length >= limit) break;

            const job = {};

            // Title from heading link
            const titleLink = section.querySelector('h3 a[href*="/jobs/"], h4 a[href*="/jobs/"]');
            if (!titleLink) continue;

            const title = titleLink.textContent.trim();
            const href = titleLink.getAttribute('href');
            if (!title || !href) continue;

            job.title = title;
            job.url = href.startsWith('http') ? href : 'https://www.upwork.com' + href;

            // Description snippet
            const descEl = section.querySelector('p, [data-test="job-description-text"]');
            if (descEl) {
                const desc = descEl.textContent.trim();
                if (desc) job.description = desc.substring(0, 300);
            }

            // Budget/rate - look for "Est. Budget:" + "$N" or "Fixed-price"/"Hourly"
            const allSpans = section.querySelectorAll('span, div, strong');
            const budgetParts = [];
            for (const span of allSpans) {
                const t = span.textContent.trim();
                if (t === 'Fixed-price' || t === 'Hourly') job.job_type = t;
                if (t.startsWith('Est. Budget:')) budgetParts.push(t);
                if (t.match(/^\\$[\\d,.]+/) && span.children.length === 0) {
                    budgetParts.push(t);
                }
                if (t === 'Intermediate' || t === 'Entry Level' || t === 'Expert') {
                    job.experience_level = t;
                }
            }
            if (budgetParts.length > 0) {
                const amount = budgetParts.find(p => p.startsWith('$'));
                if (amount) job.budget = amount;
                else job.budget = budgetParts.join(' ');
            }

            // Skills - links inside group > list (exclude nav buttons)
            const skillList = section.querySelector('group list, [role="group"] list, [role="group"] ul');
            const skillLinks = skillList
                ? skillList.querySelectorAll('a')
                : section.querySelectorAll('a[href*="ontology_skill_uid"]');
            const skills = [];
            for (const link of skillLinks) {
                const t = link.textContent.trim();
                if (t && t.length > 1 && t.length < 40) skills.push(t);
            }
            if (skills.length > 0) job.skills = skills;

            // Posted time - only leaf elements to avoid picking up parent text
            for (const span of allSpans) {
                if (span.children.length > 0) continue;
                const t = span.textContent.trim();
                if (t.match(/^\\d+\\s+(minute|hour|day|week|month)s?\\s+ago$/i)) {
                    job.posted = t;
                    break;
                }
            }

            // Client info
            for (const span of allSpans) {
                const t = span.textContent.trim();
                if (t.match(/Rating is [\\d.]+ out of 5/)) {
                    job.client_rating = t.match(/([\\d.]+)/)[1];
                }
                if (t.match(/^\\$[\\d,.]+[KMB]?\\+?$/) && span.nextElementSibling &&
                    span.nextElementSibling.textContent.trim() === 'spent') {
                    job.client_spent = t + ' spent';
                }
                if (t === 'Payment verified') job.payment_verified = true;
            }

            // Proposals count
            for (const span of allSpans) {
                const t = span.textContent.trim();
                if (t.match(/^(Less than \\d+|\\d+ to \\d+|\\d+\\+?)$/) && span.previousElementSibling &&
                    span.previousElementSibling.textContent.includes('Proposals')) {
                    job.proposals = t;
                }
            }

            results.push(job);
        }
        return results;
    }''', params.limit)

    jobs = jobs or []

    return jobs


async def get_job_details(params: JobDetailsParams) -> dict:
    """Get detailed information about a specific Upwork job posting.

    Returns comprehensive job details including description, client history,
    skills required, and application requirements.
    """
    browser = get_browser()
    page = await browser.get_page()

    # Normalize URL
    url = params.job_url
    if not url.startswith("http"):
        url = f"https://www.upwork.com/jobs/{url}"

    await page.goto(url, wait_until="domcontentloaded")
    await asyncio.sleep(3)

    job = {"url": url}

    # Title
    title_el = await page.query_selector("h1, h2")
    if title_el:
        job["title"] = (await title_el.text_content() or "").strip()

    # Full description
    desc_el = await page.query_selector("[data-test='description'], .description, article p")
    if desc_el:
        job["description"] = (await desc_el.text_content() or "").strip()

    # Get all text blocks to find budget, experience, etc.
    all_text = await page.query_selector_all("p, span, div")
    for el in all_text:
        text = await el.text_content()
        if not text:
            continue
        text = text.strip()

        # Budget
        if "$" in text and len(text) < 50 and not job.get("budget"):
            job["budget"] = text

        # Experience level
        if any(x in text.lower() for x in ["entry level", "intermediate", "expert"]):
            if not job.get("experience_level"):
                job["experience_level"] = text

        # Project length
        if any(x in text.lower() for x in ["less than", "1 to 3", "3 to 6", "more than"]):
            if "month" in text.lower() and not job.get("project_length"):
                job["project_length"] = text

    # Skills
    skill_els = await page.query_selector_all("[class*='skill'], [class*='token'], button")
    skills = []
    for el in skill_els[:15]:
        text = await el.text_content()
        if text and 2 < len(text.strip()) < 30:
            skills.append(text.strip())
    if skills:
        job["skills"] = list(set(skills))[:10]

    # Client info
    client = {}
    client_section = await page.query_selector("[data-test='client-info'], [class*='client']")
    if client_section:
        client_text = await client_section.text_content()
        if client_text:
            # Look for location, rating, etc.
            if "Payment" in client_text and "verified" in client_text.lower():
                client["payment_verified"] = True
            # Extract spending info
            spent_match = re.search(r"\$[\d,]+[KMB]?\+?\s*(spent|total)", client_text, re.I)
            if spent_match:
                client["total_spent"] = spent_match.group(0)

    if client:
        job["client"] = client

    # Connects required
    connects_els = await page.query_selector_all("span, div")
    for el in connects_els:
        text = await el.text_content()
        if text and "connect" in text.lower():
            numbers = re.findall(r"\d+", text)
            if numbers:
                job["connects_required"] = int(numbers[0])
                break

    return job
