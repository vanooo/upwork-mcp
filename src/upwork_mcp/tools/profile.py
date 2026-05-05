"""Profile and connects tools for Upwork MCP."""

import json
import re
from typing import Any

from ..browser.client import get_browser


# Profile pages we try in order. The settings/edit page returns h1 "Settings"
# and is the source of the long-standing 'name: Settings' bug.
_PROFILE_URLS = [
    "https://www.upwork.com/freelancers/profile/edit",
    "https://www.upwork.com/nx/profile/main",
    "https://www.upwork.com/nx/profile",
    "https://www.upwork.com/freelancers/me",
    "https://www.upwork.com/freelancers/settings/profile",
]


def _looks_like_settings_page(name: str | None, title: str | None) -> bool:
    """Detect the false-positive case where the scraper landed on an edit page."""
    for value in (name, title):
        if value and value.strip().lower() in {"settings", "profile"}:
            return True
    return False


async def _read_next_data(page: Any) -> dict | None:
    """Read window.__NEXT_DATA__ JSON if present.

    Upwork uses Next.js so most data-rich pages embed a `__NEXT_DATA__`
    script tag. This is far more reliable than DOM selectors.
    """
    try:
        raw = await page.evaluate(
            "() => { const el = document.getElementById('__NEXT_DATA__');"
            " return el ? el.textContent : null; }"
        )
    except Exception:
        return None
    if not raw:
        return None
    try:
        return json.loads(raw)
    except Exception:
        return None


def _extract_profile_from_next_data(data: dict) -> dict:
    """Best-effort extraction of profile fields from a Next.js page payload."""
    page_props = (
        data.get("props", {}).get("pageProps", {})
        if isinstance(data, dict)
        else {}
    )

    candidates: list[dict] = []
    for key in ("freelancer", "profile", "userProfile", "user", "viewer"):
        value = page_props.get(key)
        if isinstance(value, dict):
            candidates.append(value)

    profile: dict[str, Any] = {}
    for source in candidates:
        # Name
        name = source.get("name") or " ".join(
            part for part in (source.get("firstName"), source.get("lastName")) if part
        )
        if name and not profile.get("name"):
            profile["name"] = name.strip()

        for key, target in (
            ("title", "title"),
            ("description", "overview"),
            ("overview", "overview"),
            ("jobTitle", "title"),
        ):
            value = source.get(key)
            if isinstance(value, str) and value.strip() and not profile.get(target):
                profile[target] = value.strip()

        rate = source.get("hourlyRate") or source.get("hourly_rate")
        if isinstance(rate, dict):
            amount = rate.get("amount") or rate.get("value")
            currency = rate.get("currency") or rate.get("currencyCode") or "USD"
            if amount and not profile.get("hourly_rate"):
                profile["hourly_rate"] = f"{amount} {currency}"
        elif isinstance(rate, (int, float, str)) and not profile.get("hourly_rate"):
            profile["hourly_rate"] = str(rate)

        skills = source.get("skills") or source.get("skillTags")
        if isinstance(skills, list) and not profile.get("skills"):
            cleaned: list[str] = []
            for item in skills:
                if isinstance(item, str):
                    cleaned.append(item.strip())
                elif isinstance(item, dict):
                    label = item.get("name") or item.get("preferredLabel")
                    if isinstance(label, str):
                        cleaned.append(label.strip())
            cleaned = [s for s in cleaned if s]
            if cleaned:
                profile["skills"] = cleaned

        jss = source.get("jobSuccessScore") or source.get("jss")
        if jss is not None and not profile.get("job_success_score"):
            profile["job_success_score"] = (
                f"{jss}%" if isinstance(jss, (int, float)) else str(jss)
            )

    return profile


async def get_my_profile() -> dict:
    """Get your Upwork freelancer profile information.

    Returns profile data including name, title, hourly rate, JSS score,
    availability status, and skill tags. Tries `window.__NEXT_DATA__`
    first because it is more reliable than CSS selectors.
    """
    browser = get_browser()
    await browser.ensure_logged_in()
    page = await browser.get_page()

    profile: dict[str, Any] = {}
    last_url = ""

    for url in _PROFILE_URLS:
        try:
            await page.goto(url, wait_until="networkidle")
        except Exception:
            continue
        last_url = page.url

        next_data = await _read_next_data(page)
        if next_data:
            extracted = _extract_profile_from_next_data(next_data)
            if extracted.get("name") and not _looks_like_settings_page(
                extracted.get("name"), extracted.get("title")
            ):
                profile.update(extracted)
                break

        # DOM fallback. Skip h1 as a name source: it fires "Settings" on the
        # edit page and is the original cause of the bad scrape.
        name_el = await page.query_selector('[data-test="profile-name"], .profile-name')
        if name_el:
            text = (await name_el.text_content() or "").strip()
            if text and not _looks_like_settings_page(text, None):
                profile["name"] = text

        title_el = await page.query_selector(
            '[data-test="profile-title"], .profile-title, [data-cy="title"]'
        )
        if title_el and not profile.get("title"):
            text = (await title_el.text_content() or "").strip()
            if text and not _looks_like_settings_page(None, text):
                profile["title"] = text

        rate_el = await page.query_selector(
            '[data-test="hourly-rate"], .hourly-rate, [data-cy="rate"]'
        )
        if rate_el and not profile.get("hourly_rate"):
            profile["hourly_rate"] = (await rate_el.text_content() or "").strip()

        overview_el = await page.query_selector(
            '[data-test="profile-overview"], .profile-overview, [data-cy="overview"]'
        )
        if overview_el and not profile.get("overview"):
            profile["overview"] = (await overview_el.text_content() or "").strip()

        skill_els = await page.query_selector_all(
            '[data-test="skill"], .skill-badge, .air3-token'
        )
        if skill_els and not profile.get("skills"):
            collected: list[str] = []
            for el in skill_els:
                text = (await el.text_content() or "").strip()
                if text and text.lower() not in {"settings", "profile"}:
                    collected.append(text)
            if collected:
                profile["skills"] = collected

        if profile.get("name") or profile.get("overview") or profile.get("skills"):
            break

    if not profile.get("name") or _looks_like_settings_page(
        profile.get("name"), profile.get("title")
    ):
        return {
            "error": "profile_scrape_unavailable",
            "message": (
                "Upwork did not return a freelancer profile via known URLs. "
                "Use the resume-aligned profile draft instead of trusting this scrape."
            ),
            "last_url": last_url,
        }

    profile["last_url"] = last_url

    try:
        connects = await get_connects_balance()
        if connects:
            profile["connects"] = connects
    except Exception:
        pass

    return profile


async def get_connects_balance() -> dict:
    """Get current Upwork Connects balance and usage.

    Returns the number of available connects, pending connects,
    and connects balance details.
    """
    browser = get_browser()
    await browser.ensure_logged_in()
    page = await browser.get_page()

    # Navigate to connects page
    await page.goto("https://www.upwork.com/nx/plans/connects/balance", wait_until="networkidle")

    connects = {}

    # Available connects
    available_el = await page.query_selector(
        '[data-test="connects-available"], .connects-balance, [data-cy="available-connects"]'
    )
    if available_el:
        text = (await available_el.text_content() or "").strip()
        numbers = re.findall(r"\d+", text)
        if numbers:
            connects["available"] = int(numbers[0])

    # If we couldn't find it, try the header/sidebar on main page
    if "available" not in connects:
        await page.goto("https://www.upwork.com/nx/find-work/", wait_until="networkidle")
        connects_el = await page.query_selector(
            '[data-test="connects-count"], .connects-count'
        )
        if connects_el:
            text = (await connects_el.text_content() or "").strip()
            numbers = re.findall(r"\d+", text)
            if numbers:
                connects["available"] = int(numbers[0])

    # Try to get additional connects info
    pending_el = await page.query_selector('[data-test="pending-connects"]')
    if pending_el:
        text = (await pending_el.text_content() or "").strip()
        numbers = re.findall(r"\d+", text)
        if numbers:
            connects["pending"] = int(numbers[0])

    return connects


async def get_profile_stats() -> dict:
    """Get profile statistics including earnings and work history.

    Returns stats like total earnings, hours worked, jobs completed.
    """
    browser = get_browser()
    await browser.ensure_logged_in()
    page = await browser.get_page()

    # Navigate to work diary or stats page
    await page.goto("https://www.upwork.com/nx/wm/contracts", wait_until="networkidle")

    stats = {}

    # Total earnings
    earnings_el = await page.query_selector('[data-test="total-earnings"], .earnings-total')
    if earnings_el:
        stats["total_earnings"] = (await earnings_el.text_content() or "").strip()

    # Active contracts count
    active_el = await page.query_selector('[data-test="active-contracts"], .active-count')
    if active_el:
        stats["active_contracts"] = (await active_el.text_content() or "").strip()

    # Total hours
    hours_el = await page.query_selector('[data-test="total-hours"], .hours-total')
    if hours_el:
        stats["total_hours"] = (await hours_el.text_content() or "").strip()

    # Jobs completed
    jobs_el = await page.query_selector('[data-test="jobs-completed"], .jobs-count')
    if jobs_el:
        stats["jobs_completed"] = (await jobs_el.text_content() or "").strip()

    return stats


# ---------------------------------------------------------------------------
# Profile write tools
#
# Every mutating helper below follows the `confirm_send` gate pattern from
# `send_message`/`submit_proposal`: when `confirm_send=False` we render a
# preview payload and never touch the page. The skill-level guidance in
# `~/.cursor/skills/upwork-job-hunt/SKILL.md` requires a human approval
# before any `confirm_send=True` invocation.
# ---------------------------------------------------------------------------


_OVERVIEW_URLS = [
    "https://www.upwork.com/freelancers/profile/edit/profile",
    "https://www.upwork.com/freelancers/profile/edit/overview",
    "https://www.upwork.com/freelancers/profile/edit",
]


def _preview(action: str, **fields: Any) -> dict:
    """Standard preview payload used when `confirm_send=False`."""
    return {
        "status": "preview",
        "action": action,
        "fields": fields,
        "message": (
            "Dry run only; no profile state was changed. Re-invoke with"
            " confirm_send=True after a human approves the diff."
        ),
    }


async def _click_first(page: Any, *selectors: str) -> bool:
    for selector in selectors:
        el = await page.query_selector(selector)
        if el:
            await el.click()
            return True
    return False


async def _fill_first(page: Any, value: str, *selectors: str) -> bool:
    for selector in selectors:
        el = await page.query_selector(selector)
        if el:
            await el.fill(value)
            return True
    return False


async def _open_session() -> Any:
    """Return an authenticated Playwright page or None on failure."""
    browser = get_browser()
    await browser.ensure_logged_in()
    return await browser.get_page()


async def _navigate_first(page: Any, urls: list[str]) -> str:
    """Try each URL in order, return the first one that loaded or '' on failure."""
    for url in urls:
        try:
            await page.goto(url, wait_until="networkidle")
            return page.url
        except Exception:
            continue
    return ""


async def _save_simple_field(
    page: Any,
    *,
    edit_selectors: tuple[str, ...],
    fill_value: str,
    fill_selectors: tuple[str, ...],
    save_selectors: tuple[str, ...],
) -> bool:
    """Run the click-edit / fill / click-save dance for a single editable field."""
    edited = await _click_first(page, *edit_selectors)
    filled = await _fill_first(page, fill_value, *fill_selectors)
    if not (edited or filled):
        return False
    return await _click_first(page, *save_selectors)


_OVERVIEW_EDIT = (
    '[data-test="overview-edit"]',
    'button[aria-label*="overview" i][aria-label*="edit" i]',
    'button:has-text("Edit overview")',
)
_OVERVIEW_FILL = (
    'textarea[data-test="overview-input"]',
    'textarea[name="overview"]',
    'textarea[aria-label*="overview" i]',
)
_OVERVIEW_SAVE = (
    '[data-test="overview-save"]',
    'button:has-text("Save")',
    'button[type="submit"]',
)
_TITLE_EDIT = (
    '[data-test="title-edit"]',
    'button[aria-label*="title" i][aria-label*="edit" i]',
    'button:has-text("Edit title")',
)
_TITLE_FILL = (
    'input[data-test="title-input"]',
    'input[name="title"]',
    'input[aria-label*="title" i]',
)
_TITLE_SAVE = (
    '[data-test="title-save"]',
    'button:has-text("Save")',
    'button[type="submit"]',
)


async def update_profile_overview(text: str, confirm_send: bool) -> dict:
    """Replace the freelancer profile overview text.

    Args:
        text: The full overview body to install.
        confirm_send: Must be True to actually submit.
    """
    if not text or not text.strip():
        return {"status": "error", "message": "overview text is required"}
    if not confirm_send:
        return _preview("update_profile_overview", text=text)

    page = await _open_session()
    last_url = ""
    for url in _OVERVIEW_URLS:
        loaded = await _navigate_first(page, [url])
        if not loaded:
            continue
        last_url = loaded
        if await _save_simple_field(
            page,
            edit_selectors=_OVERVIEW_EDIT,
            fill_value=text,
            fill_selectors=_OVERVIEW_FILL,
            save_selectors=_OVERVIEW_SAVE,
        ):
            return {"status": "saved", "last_url": last_url}
    return {
        "status": "error",
        "message": "could not locate overview editor",
        "last_url": last_url,
    }


async def update_profile_title(text: str, confirm_send: bool) -> dict:
    """Replace the freelancer profile title (one-line headline).

    Args:
        text: The new title.
        confirm_send: Must be True to submit.
    """
    if not text or not text.strip():
        return {"status": "error", "message": "title text is required"}
    if not confirm_send:
        return _preview("update_profile_title", text=text)

    page = await _open_session()
    last_url = ""
    for url in _PROFILE_URLS:
        loaded = await _navigate_first(page, [url])
        if not loaded:
            continue
        last_url = loaded
        if await _save_simple_field(
            page,
            edit_selectors=_TITLE_EDIT,
            fill_value=text,
            fill_selectors=_TITLE_FILL,
            save_selectors=_TITLE_SAVE,
        ):
            return {"status": "saved", "last_url": last_url}
    return {
        "status": "error",
        "message": "could not locate title editor",
        "last_url": last_url,
    }


async def _drop_existing_skill_chips(page: Any) -> None:
    """Best-effort: remove existing skill chips before re-adding."""
    chips = await page.query_selector_all(
        '[data-test="skill-chip-remove"], [aria-label*="Remove" i][class*="skill"]'
    )
    for chip in chips:
        try:
            await chip.click()
        except Exception:
            continue


async def _add_skill_label(page: Any, label: str) -> bool:
    """Type one skill label into the first matching skill input."""
    for selector in (
        'input[data-test="skill-search"]',
        'input[name="skill"]',
        'input[aria-label*="skill" i]',
    ):
        el = await page.query_selector(selector)
        if not el:
            continue
        await el.fill(label)
        await el.press("Enter")
        return True
    return False


async def update_profile_skills(skills_list: list[str], confirm_send: bool) -> dict:
    """Replace the freelancer profile skill tags.

    Args:
        skills_list: The full target list of skill labels.
        confirm_send: Must be True to submit.
    """
    cleaned = [s.strip() for s in (skills_list or []) if s and s.strip()]
    if not cleaned:
        return {"status": "error", "message": "skills_list is required"}
    if not confirm_send:
        return _preview("update_profile_skills", skills=cleaned)

    page = await _open_session()
    if not await _navigate_first(
        page, ["https://www.upwork.com/freelancers/profile/edit/skills"]
    ):
        return {"status": "error", "message": "skills editor unavailable"}

    await _drop_existing_skill_chips(page)
    for label in cleaned:
        if not await _add_skill_label(page, label):
            return {"status": "error", "message": f"could not add skill {label!r}"}

    await _click_first(
        page,
        '[data-test="skills-save"]',
        'button:has-text("Save")',
        'button[type="submit"]',
    )
    return {"status": "saved", "skills": cleaned}


_RATE_EDIT = (
    '[data-test="rate-edit"]',
    'button[aria-label*="rate" i][aria-label*="edit" i]',
    'button:has-text("Edit rate")',
)
_RATE_FILL = (
    'input[data-test="rate-input"]',
    'input[name*="rate" i]',
    'input[aria-label*="hourly rate" i]',
)
_RATE_SAVE = (
    '[data-test="rate-save"]',
    'button:has-text("Save")',
    'button[type="submit"]',
)


def _coerce_rate(rate: Any) -> tuple[float | None, str]:
    """Validate the hourly rate input. Returns (amount, error_msg)."""
    try:
        amount = float(rate)
    except (TypeError, ValueError):
        return None, "rate must be numeric"
    if amount < 0:
        return None, "rate must be non-negative"
    return amount, ""


async def update_hourly_rate(rate: float, confirm_send: bool) -> dict:
    """Update the published hourly rate (USD).

    Args:
        rate: The hourly rate value (>= 0).
        confirm_send: Must be True to submit.
    """
    amount, err = _coerce_rate(rate)
    if amount is None:
        return {"status": "error", "message": err}
    if not confirm_send:
        return _preview("update_hourly_rate", rate=amount)

    page = await _open_session()
    if not await _navigate_first(
        page, ["https://www.upwork.com/freelancers/profile/edit/rate"]
    ):
        return {"status": "error", "message": "rate editor unavailable"}
    if await _save_simple_field(
        page,
        edit_selectors=_RATE_EDIT,
        fill_value=f"{amount:.2f}",
        fill_selectors=_RATE_FILL,
        save_selectors=_RATE_SAVE,
    ):
        return {"status": "saved", "rate": amount}
    return {"status": "error", "message": "could not save rate"}


def _validate_portfolio_args(
    title: str, url: str, description: str | None
) -> tuple[str, str, str, str]:
    """Return (clean_title, clean_url, clean_desc, error)."""
    if not title or not title.strip():
        return "", "", "", "title is required"
    if not url or not (url.startswith("http://") or url.startswith("https://")):
        return "", "", "", "url must be http(s)"
    return title.strip(), url, (description or "").strip(), ""


async def _portfolio_fill_fields(page: Any, title: str, url: str, desc: str) -> None:
    """Populate the three editable inputs of the portfolio form."""
    await _fill_first(
        page, title, 'input[data-test="portfolio-title"]', 'input[name="title"]'
    )
    await _fill_first(
        page, url, 'input[data-test="portfolio-url"]', 'input[name*="url" i]'
    )
    if desc:
        await _fill_first(
            page,
            desc,
            'textarea[data-test="portfolio-description"]',
            'textarea[name="description"]',
        )


async def add_portfolio_item(
    title: str, url: str, description: str, confirm_send: bool
) -> dict:
    """Add a portfolio entry to the freelancer profile.

    Args:
        title: Portfolio item title.
        url: Public-facing project URL (validated as http(s)).
        description: Plain-text description.
        confirm_send: Must be True to submit.
    """
    clean_title, clean_url, desc, err = _validate_portfolio_args(
        title, url, description
    )
    if err:
        return {"status": "error", "message": err}
    if not confirm_send:
        return _preview(
            "add_portfolio_item",
            title=clean_title,
            url=clean_url,
            description=desc,
        )

    page = await _open_session()
    if not await _navigate_first(
        page, ["https://www.upwork.com/freelancers/profile/edit/portfolio"]
    ):
        return {"status": "error", "message": "portfolio editor unavailable"}

    started = await _click_first(
        page,
        '[data-test="portfolio-add"]',
        'button:has-text("Add new")',
        'button:has-text("Add portfolio")',
    )
    if not started:
        return {"status": "error", "message": "add-portfolio button not found"}

    await _portfolio_fill_fields(page, clean_title, clean_url, desc)
    saved = await _click_first(
        page,
        '[data-test="portfolio-save"]',
        'button:has-text("Save")',
        'button[type="submit"]',
    )
    if saved:
        return {"status": "saved", "title": clean_title}
    return {"status": "error", "message": "could not save portfolio item"}


async def _extract_specialty_card(card: Any) -> dict | None:
    """Pull (specialty_id, title) from one specialty card element."""
    try:
        sid = await card.get_attribute("data-id") or await card.get_attribute(
            "data-test"
        )
        title_el = await card.query_selector('h3, h4, [data-test*="title"]')
        title = (await title_el.text_content() or "").strip() if title_el else ""
    except Exception:
        return None
    if not (sid or title):
        return None
    return {"specialty_id": sid or "", "title": title}


async def list_specialty_profiles() -> list[dict]:
    """List the freelancer's specialty profiles (Upwork sub-profiles).

    Read-only; safe to call without `confirm_send`.
    """
    page = await _open_session()
    if not await _navigate_first(
        page, ["https://www.upwork.com/freelancers/profile/edit/specialty"]
    ):
        return []

    cards = await page.query_selector_all(
        '[data-test="specialty-card"], [data-test^="specialty-"]'
    )
    items: list[dict] = []
    for card in cards:
        entry = await _extract_specialty_card(card)
        if entry:
            items.append(entry)
    return items


async def _specialty_set_title(page: Any, value: Any) -> str:
    if not isinstance(value, str):
        return ""
    await _fill_first(
        page,
        value,
        'input[data-test="specialty-title"]',
        'input[name="title"]',
    )
    return ""


async def _specialty_set_overview(page: Any, value: Any) -> str:
    if not isinstance(value, str):
        return ""
    await _fill_first(
        page,
        value,
        'textarea[data-test="specialty-overview"]',
        'textarea[name="overview"]',
    )
    return ""


async def _specialty_set_rate(page: Any, value: Any) -> str:
    amount, err = _coerce_rate(value)
    if amount is None:
        return err
    await _fill_first(
        page,
        f"{amount:.2f}",
        'input[data-test="specialty-rate"]',
        'input[name*="rate" i]',
    )
    return ""


async def _specialty_set_skills(page: Any, value: Any) -> str:
    if not isinstance(value, list):
        return ""
    cleaned = [s.strip() for s in value if isinstance(s, str) and s.strip()]
    for label in cleaned:
        await _fill_first(
            page,
            label,
            'input[data-test="specialty-skill"]',
            'input[aria-label*="skill" i]',
        )
        await page.keyboard.press("Enter")
    return ""


_SPECIALTY_FIELD_HANDLERS = {
    "title": _specialty_set_title,
    "overview": _specialty_set_overview,
    "rate": _specialty_set_rate,
    "skills": _specialty_set_skills,
}


async def update_specialty_profile(
    specialty_id: str, fields: dict, confirm_send: bool
) -> dict:
    """Apply field-level edits to one specialty profile.

    Args:
        specialty_id: The specialty card identifier from list_specialty_profiles.
        fields: Mapping of {title|overview|rate|skills} to new values.
        confirm_send: Must be True to submit.
    """
    if not specialty_id:
        return {"status": "error", "message": "specialty_id is required"}
    if not isinstance(fields, dict) or not fields:
        return {"status": "error", "message": "fields dict is required"}
    if not confirm_send:
        return _preview(
            "update_specialty_profile", specialty_id=specialty_id, fields=fields
        )

    page = await _open_session()
    if not await _navigate_first(
        page,
        [
            f"https://www.upwork.com/freelancers/profile/edit/specialty/{specialty_id}",
        ],
    ):
        return {"status": "error", "message": "specialty editor unavailable"}

    for key, handler in _SPECIALTY_FIELD_HANDLERS.items():
        if key not in fields:
            continue
        err = await handler(page, fields[key])
        if err:
            return {"status": "error", "message": err}

    saved = await _click_first(
        page,
        '[data-test="specialty-save"]',
        'button:has-text("Save")',
        'button[type="submit"]',
    )
    if saved:
        return {"status": "saved", "specialty_id": specialty_id}
    return {"status": "error", "message": "could not save specialty profile"}
