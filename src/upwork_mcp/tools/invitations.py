"""Client invitation tools for Upwork MCP.

Invitations are unsolicited interview/job offers that clients send to
freelancers. The read tool lists them; the decline tool follows the
`confirm_send` gate pattern shared by `submit_proposal` / `send_message`
and is meant to be human-approved at the skill layer.
"""

from typing import Any

from pydantic import BaseModel, Field

from ..browser.client import get_browser


_INVITATIONS_URL = "https://www.upwork.com/nx/find-work/invitations"


class InvitationsParams(BaseModel):
    """Parameters for listing invitations."""

    limit: int = Field(default=20, ge=1, le=100, description="Maximum invitations to return")


class DeclineInvitationParams(BaseModel):
    """Parameters for declining a single invitation."""

    invitation_id: str = Field(description="Invitation identifier returned by get_invitations")
    reason: str = Field(description="Plain-text reason shown to the client; never empty")
    confirm_send: bool = Field(
        default=False,
        description="Must be True to actually submit the decline.",
    )


async def _row_text_field(row: Any, field: str, *selectors: str) -> tuple[str, str]:
    """Return (field, text) for the first matching selector, or ('', '')."""
    for selector in selectors:
        el = await row.query_selector(selector)
        if el:
            return field, (await el.text_content() or "").strip()
    return "", ""


async def _row_id(row: Any) -> str:
    return (
        await row.get_attribute("data-id")
        or await row.get_attribute("data-test")
        or ""
    )


async def _row_title_and_url(row: Any) -> tuple[str, str]:
    el = await row.query_selector(
        '[data-test="job-title"], h3 a, h4 a, a[href*="/jobs/"]'
    )
    if not el:
        return "", ""
    title = (await el.text_content() or "").strip()
    href = await el.get_attribute("href")
    url = ""
    if href:
        url = href if href.startswith("http") else f"https://www.upwork.com{href}"
    return title, url


async def _extract_invitation_row(row: Any) -> dict | None:
    """Return one dict per invitation row, or None if it should be dropped."""
    try:
        entry: dict[str, Any] = {}
        inv_id = await _row_id(row)
        if inv_id:
            entry["invitation_id"] = inv_id

        for field, selectors in (
            ("client", ('[data-test="client-name"], .client-name, [data-test*="company"]',)),
            ("sent", ('time, [data-test="sent-at"]',)),
            ("preview", ('[data-test="message-preview"], .invitation-preview, p',)),
        ):
            key, text = await _row_text_field(row, field, *selectors)
            if key:
                entry[key] = text

        title, url = await _row_title_and_url(row)
        if title:
            entry["job_title"] = title
        if url:
            entry["job_url"] = url
    except Exception:
        return None

    if not (entry.get("invitation_id") or entry.get("job_title")):
        return None
    return entry


async def get_invitations(limit: int = 20) -> list[dict]:
    """List interview/job invitations from clients.

    Read-only. Returns one dict per invitation with id, client, job title,
    job URL, sent timestamp, and any preview message.
    """
    browser = get_browser()
    await browser.ensure_logged_in()
    page = await browser.get_page()
    await page.goto(_INVITATIONS_URL, wait_until="networkidle")

    rows = await page.query_selector_all(
        '[data-test="invitation-row"], [data-test^="invitation-"], article[class*="invitation"]'
    )
    items: list[dict] = []
    for row in rows[: max(1, limit)]:
        entry = await _extract_invitation_row(row)
        if entry:
            items.append(entry)
    return items


async def decline_invitation(params: DeclineInvitationParams) -> dict:
    """Decline a single invitation with a stated reason.

    Honours the `confirm_send` gate; returns a preview payload when False.
    """
    if not params.invitation_id:
        return {"status": "error", "message": "invitation_id is required"}
    if not params.reason or not params.reason.strip():
        return {"status": "error", "message": "reason is required"}
    if not params.confirm_send:
        return {
            "status": "preview",
            "action": "decline_invitation",
            "invitation_id": params.invitation_id,
            "reason": params.reason,
            "message": (
                "Dry run only; nothing was sent. Re-invoke with"
                " confirm_send=True after a human approves the decline."
            ),
        }

    browser = get_browser()
    await browser.ensure_logged_in()
    page = await browser.get_page()
    await page.goto(_INVITATIONS_URL, wait_until="networkidle")

    row = await page.query_selector(
        f'[data-id="{params.invitation_id}"], [data-test="{params.invitation_id}"]'
    )
    if not row:
        return {
            "status": "error",
            "message": f"invitation {params.invitation_id!r} not found on inbox",
        }

    decline_btn = await row.query_selector(
        '[data-test="decline-invitation"], button:has-text("Decline")'
    )
    if not decline_btn:
        return {"status": "error", "message": "decline button not visible"}
    await decline_btn.click()

    reason_input = await page.query_selector(
        'textarea[data-test="decline-reason"], textarea[name*="reason" i]'
    )
    if reason_input:
        await reason_input.fill(params.reason)

    confirm_btn = await page.query_selector(
        '[data-test="decline-confirm"], button:has-text("Send")'
    )
    if not confirm_btn:
        confirm_btn = await page.query_selector('button[type="submit"]')
    if not confirm_btn:
        return {"status": "error", "message": "decline-confirm button not found"}
    await confirm_btn.click()

    return {
        "status": "declined",
        "invitation_id": params.invitation_id,
    }
