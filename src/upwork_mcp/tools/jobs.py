"""Job search and details tools for Upwork MCP."""

import re
import asyncio
import urllib.parse
from typing import Any
from pydantic import BaseModel, Field
from ..browser.client import get_browser


# UI tooltip / control labels that the skill selector accidentally captures.
_SKILL_NOISE_LOWER = {
    "skip skills",
    "previous skills. update list",
    "next skills. update list",
    "close the tooltip",
    "more skills",
    "more",
    "less",
    "show more",
    "show less",
}


def _clean_skill(text: str) -> str | None:
    """Normalise a skill label and reject UI noise.

    Returns the cleaned label, or None if it should be dropped.
    """
    if not text:
        return None
    label = text.strip()
    if not label:
        return None
    lower = label.lower()
    if lower in _SKILL_NOISE_LOWER:
        return None
    if lower.startswith("skip "):
        return None
    if "tooltip" in lower:
        return None
    if len(label) < 2 or len(label) > 60:
        return None
    return label


def _dedupe_preserve_order(items: list[str]) -> list[str]:
    seen: set[str] = set()
    out: list[str] = []
    for item in items:
        if item not in seen:
            seen.add(item)
            out.append(item)
    return out


class JobSearchParams(BaseModel):
    """Parameters for job search."""
    query: str = Field(description="Search keywords")
    category: str | None = Field(default=None, description="Job category filter")
    budget_min: int | None = Field(default=None, ge=0, description="Minimum budget in USD")
    budget_max: int | None = Field(default=None, ge=0, description="Maximum budget in USD")
    experience_level: str | None = Field(
        default=None,
        description="Experience level: entry, intermediate, or expert"
    )
    job_type: str | None = Field(
        default=None,
        description="Job type: hourly or fixed"
    )
    limit: int = Field(default=20, ge=1, le=50, description="Maximum number of results")


class JobDetailsParams(BaseModel):
    """Parameters for getting job details."""
    job_url: str = Field(description="Full Upwork job URL or job ID")


async def search_jobs(params: JobSearchParams) -> list[dict]:
    """Search for jobs on Upwork matching the specified criteria.

    Returns a list of job summaries with title, budget, and URL.
    """
    browser = get_browser()
    page = await browser.get_page()

    # Use the real job search endpoint. /nx/find-work/best-matches ignores `q`
    # and falls back to personalised best matches, which made every query
    # return identical results.
    base_url = "https://www.upwork.com/nx/search/jobs"
    query_params = {"q": params.query}

    if params.job_type:
        query_params["t"] = "0" if params.job_type.lower() == "hourly" else "1"

    if params.category:
        query_params["category2_uid"] = params.category

    if params.budget_min is not None:
        query_params["amount_min"] = str(params.budget_min)

    if params.budget_max is not None:
        query_params["amount_max"] = str(params.budget_max)

    if params.experience_level:
        level_map = {"entry": "1", "intermediate": "2", "expert": "3"}
        level = level_map.get(params.experience_level.lower())
        if level:
            query_params["contractor_tier"] = level

    url = f"{base_url}?{urllib.parse.urlencode(query_params)}"
    await page.goto(url, wait_until="networkidle")
    await asyncio.sleep(3)

    jobs = []

    # Get job sections (each section contains one job)
    sections = await page.query_selector_all("section")

    for section in sections[:params.limit * 2]:  # Check more sections
        try:
            job = {}

            # Get title from h3 or h4 link
            title_link = await section.query_selector("h3 a, h4 a")
            if not title_link:
                continue

            title = await title_link.text_content()
            href = await title_link.get_attribute("href")

            if not title or not href or "/jobs/" not in href:
                continue

            job["title"] = title.strip()
            job["url"] = f"https://www.upwork.com{href}" if href.startswith("/") else href

            # Get description snippet
            desc_el = await section.query_selector("p, [data-test='job-description-text']")
            if desc_el:
                desc = await desc_el.text_content()
                if desc:
                    job["description"] = desc.strip()[:300]

            # Get budget/rate info
            for sel in ["strong", "span"]:
                els = await section.query_selector_all(sel)
                for el in els:
                    text = await el.text_content()
                    if text and ("$" in text or "hourly" in text.lower() or "fixed" in text.lower()):
                        job["budget"] = text.strip()
                        break
                if "budget" in job:
                    break

            # Get skills, filtered to drop tooltip/control labels.
            skill_els = await section.query_selector_all("button, [class*='skill'], [class*='token']")
            raw_skills: list[str] = []
            for el in skill_els[:16]:
                text = await el.text_content()
                cleaned = _clean_skill(text or "")
                if cleaned:
                    raw_skills.append(cleaned)
            skills = _dedupe_preserve_order(raw_skills)[:8]
            if skills:
                job["skills"] = skills

            # Get posted time
            time_els = await section.query_selector_all("span, small")
            for el in time_els:
                text = await el.text_content()
                if text and ("ago" in text.lower() or "posted" in text.lower()):
                    job["posted"] = text.strip()
                    break

            jobs.append(job)

            if len(jobs) >= params.limit:
                break

        except Exception:
            continue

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

    await page.goto(url, wait_until="networkidle")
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

    # Skills, filtered to drop tooltip/control labels.
    skill_els = await page.query_selector_all("[class*='skill'], [class*='token'], button")
    raw_skills: list[str] = []
    for el in skill_els[:30]:
        text = await el.text_content()
        cleaned = _clean_skill(text or "")
        if cleaned:
            raw_skills.append(cleaned)
    skills = _dedupe_preserve_order(raw_skills)[:10]
    if skills:
        job["skills"] = skills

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


# ---------------------------------------------------------------------------
# Saved searches (a.k.a. job alerts)
#
# Upwork lets freelancers persist a search and re-run it from the saved-search
# panel. These helpers expose that surface so the orchestrator can keep a
# stable feed of qualifying opportunities without rebuilding query strings.
# All mutating helpers honour the `confirm_send` gate.
# ---------------------------------------------------------------------------


_JOB_TYPE_TO_T = {"hourly": "0"}
_EXPERIENCE_TO_TIER = {"entry": "1", "intermediate": "2", "expert": "3"}


def _coerce_job_type(value: Any) -> str:
    return _JOB_TYPE_TO_T.get(str(value).lower(), "1")


def _coerce_experience(value: Any) -> str:
    return _EXPERIENCE_TO_TIER.get(str(value).lower(), "")


# input_key -> (output_key, coercer); coercer of None means str(value).
_QUERY_FIELD_MAP: dict[str, tuple[str, Any]] = {
    "query": ("q", None),
    "category": ("category2_uid", None),
    "budget_min": ("amount_min", None),
    "budget_max": ("amount_max", None),
    "job_type": ("t", _coerce_job_type),
    "experience_level": ("contractor_tier", _coerce_experience),
}


def _build_search_query(query_params: dict) -> str:
    """Render the URL query string used by `search_jobs`.

    Mirrors the parameter mapping in `search_jobs` so saved searches stay
    interchangeable with one-shot searches.
    """
    if not isinstance(query_params, dict):
        return ""
    out: dict[str, str] = {}
    for src_key, (dst_key, coercer) in _QUERY_FIELD_MAP.items():
        value = query_params.get(src_key)
        if value is None or value == "":
            continue
        rendered = coercer(value) if coercer else str(value)
        if rendered:
            out[dst_key] = rendered
    return urllib.parse.urlencode(out)


async def save_search(
    query_params: dict, name: str, confirm_send: bool
) -> dict:
    """Persist a saved search/alert under the freelancer account.

    Args:
        query_params: Same shape as `JobSearchParams.model_dump()` (query,
            category, budget_min, budget_max, experience_level, job_type).
        name: Human-readable name for the saved search.
        confirm_send: Must be True to actually save.
    """
    if not name or not name.strip():
        return {"status": "error", "message": "name is required"}
    if not isinstance(query_params, dict) or not query_params:
        return {"status": "error", "message": "query_params is required"}
    if not confirm_send:
        return {
            "status": "preview",
            "action": "save_search",
            "name": name,
            "query_params": query_params,
            "message": "Dry run only; re-invoke with confirm_send=True to save.",
        }

    qs = _build_search_query(query_params)
    if not qs:
        return {"status": "error", "message": "could not build query string"}

    browser = get_browser()
    await browser.ensure_logged_in()
    page = await browser.get_page()
    url = f"https://www.upwork.com/nx/search/jobs?{qs}"
    await page.goto(url, wait_until="networkidle")

    # Click "Save search" then enter the name.
    save_btn = await page.query_selector(
        '[data-test="save-search"], button:has-text("Save search")'
    )
    if not save_btn:
        return {"status": "error", "message": "save-search button not found"}
    await save_btn.click()
    await asyncio.sleep(1)

    name_input = await page.query_selector(
        'input[data-test="saved-search-name"], input[name*="search-name" i]'
    )
    if name_input:
        await name_input.fill(name)
    confirm_btn = await page.query_selector(
        '[data-test="saved-search-confirm"], button:has-text("Save")'
    )
    if confirm_btn:
        await confirm_btn.click()

    return {"status": "saved", "name": name, "url": url}


async def list_saved_searches() -> list[dict]:
    """List the freelancer's saved searches.

    Read-only.
    """
    browser = get_browser()
    await browser.ensure_logged_in()
    page = await browser.get_page()
    await page.goto(
        "https://www.upwork.com/nx/find-work/saved-searches",
        wait_until="networkidle",
    )

    items: list[dict] = []
    rows = await page.query_selector_all(
        '[data-test="saved-search-row"], [data-test^="saved-search-"]'
    )
    for row in rows:
        try:
            name_el = await row.query_selector(
                '[data-test="saved-search-name"], h3, h4, a'
            )
            link = await row.query_selector('a[href*="search/jobs"]')
            entry: dict[str, Any] = {}
            if name_el:
                entry["name"] = (await name_el.text_content() or "").strip()
            if link:
                href = await link.get_attribute("href")
                if href:
                    entry["url"] = (
                        href if href.startswith("http") else f"https://www.upwork.com{href}"
                    )
            if entry:
                items.append(entry)
        except Exception:
            continue
    return items
