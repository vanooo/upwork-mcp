"""Messaging tools for Upwork MCP."""

from pydantic import BaseModel, Field
from .. import cache
from ..browser.client import get_browser

_MAX_SCRAPE = 50


class MessagesParams(BaseModel):
    """Parameters for getting messages."""
    room_id: str | None = Field(default=None, description="Specific chat room ID or URL")
    unread_only: bool = Field(default=False, description="Only show unread messages")
    limit: int = Field(default=20, ge=1, le=50, description="Maximum conversations to return")


class SendMessageParams(BaseModel):
    """Parameters for sending a message."""
    room_id: str = Field(description="Chat room ID or URL")
    message: str = Field(description="Message content to send")


async def get_messages(params: MessagesParams) -> list[dict]:
    """Get messages from Upwork inbox.

    Returns a list of conversations with last message, sender info, and unread status.
    """
    cache_key = f"unread={params.unread_only}"
    cached = cache.get_cached("messages", cache_key)
    if cached is not None:
        return cached[:params.limit]

    browser = get_browser()
    await browser.ensure_logged_in()
    page = await browser.get_page()

    url = "https://www.upwork.com/ab/messages/rooms/"
    if params.unread_only:
        url += "?filter=unread"

    await page.goto(url, wait_until="domcontentloaded")

    conversations = []

    try:
        await page.wait_for_selector('a[data-test="room-list-item"]', timeout=10000)
    except Exception:
        cache.set_cached("messages", conversations, cache_key)
        return conversations

    room_els = await page.query_selector_all('a[data-test="room-list-item"]')

    for el in room_els[:_MAX_SCRAPE]:
        try:
            conv = await _extract_conversation(el)
            if conv:
                conversations.append(conv)
        except Exception:
            continue

    cache.set_cached("messages", conversations, cache_key)
    return conversations[:params.limit]


async def _extract_conversation(el) -> dict | None:
    """Extract conversation data from a room-list-item element."""
    conv = {}

    name_el = await el.query_selector('span[data-test="room-name"]')
    if name_el:
        conv["contact_name"] = (await name_el.text_content() or "").strip()

    if not conv.get("contact_name"):
        return None

    href = await el.get_attribute("href")
    if href:
        conv["room_url"] = href if href.startswith("http") else f"https://www.upwork.com{href}"
        conv["room_id"] = href.split("/rooms/")[-1].split("?")[0].split("/")[0]

    topic_el = await el.query_selector('span[data-test="room-topic-or-subtitle"]')
    if topic_el:
        conv["related_job"] = (await topic_el.text_content() or "").strip()

    conv["unread"] = "unread" in ((await el.get_attribute("class")) or "").lower()

    return conv


async def get_conversation_messages(room_id: str, limit: int = 50) -> dict:
    """Get all messages in a specific conversation.

    Args:
        room_id: The room ID or URL
        limit: Maximum messages to return

    Returns conversation details with full message history.
    """
    cached = cache.get_cached("conversation", room_id)
    if cached is not None:
        conv = dict(cached)
        conv["messages"] = conv["messages"][-limit:]
        return conv

    browser = get_browser()
    await browser.ensure_logged_in()
    page = await browser.get_page()

    # Build URL
    if room_id.startswith("http"):
        url = room_id
    else:
        url = f"https://www.upwork.com/ab/messages/rooms/{room_id}"

    await page.goto(url, wait_until="domcontentloaded")

    conversation = {"room_id": room_id, "messages": []}

    # Contact name (the sidebar room list re-uses this attribute for the open room)
    contact_el = await page.query_selector('span[data-test="room-name"]')
    if contact_el:
        conversation["contact_name"] = (await contact_el.text_content() or "").strip()

    topic_el = await page.query_selector('span[data-test="room-topic-or-subtitle"]')
    if topic_el:
        conversation["related_job"] = (await topic_el.text_content() or "").strip()

    # Extract messages (all of them; caller-requested `limit` is applied after caching)
    message_els = await page.query_selector_all('[data-test="story-message"]')

    for el in message_els:
        try:
            msg = await _extract_message(el)
            if msg:
                conversation["messages"].append(msg)
        except Exception:
            continue

    cache.set_cached("conversation", conversation, room_id)
    conversation["messages"] = conversation["messages"][-limit:]
    return conversation


async def _extract_message(el) -> dict | None:
    """Extract message data from a story-message element."""
    content = (await el.text_content() or "").strip()
    if not content:
        return None
    return {"content": content}


async def send_message(params: SendMessageParams) -> dict:
    """Send a message in a conversation.

    Args:
        params.room_id: Chat room ID or URL
        params.message: Message content

    Returns send status.
    """
    browser = get_browser()
    await browser.ensure_logged_in()
    page = await browser.get_page()

    # Navigate to conversation
    if params.room_id.startswith("http"):
        url = params.room_id
    else:
        url = f"https://www.upwork.com/ab/messages/rooms/{params.room_id}"

    await page.goto(url, wait_until="domcontentloaded")

    # Message input is a Tiptap/ProseMirror contenteditable div, not a textarea
    input_el = await page.query_selector('[contenteditable="true"].ProseMirror')
    if not input_el:
        return {"status": "error", "message": "Message input not found"}

    await input_el.fill(params.message)

    send_btn = await page.query_selector('button[data-test="send-message-button"]')
    if not send_btn:
        await input_el.press("Enter")
    else:
        await send_btn.click()

    # Wait for message to appear
    import asyncio
    await asyncio.sleep(2)

    # Verify message was sent by checking if the contenteditable input is cleared
    input_text = await input_el.text_content()
    if not (input_text or "").strip():
        cache.invalidate("conversation", params.room_id)
        cache.invalidate("messages")
        return {"status": "sent", "message": "Message sent successfully"}

    return {"status": "unknown", "message": "Could not confirm message was sent"}


async def get_unread_count() -> dict:
    """Get count of unread messages.

    Returns total unread message count based on rooms marked unread in the sidebar.
    """
    cached = cache.get_cached("unread_count")
    if cached is not None:
        return cached

    browser = get_browser()
    await browser.ensure_logged_in()
    page = await browser.get_page()

    await page.goto("https://www.upwork.com/ab/messages/rooms/", wait_until="domcontentloaded")

    try:
        await page.wait_for_selector('a[data-test="room-list-item"]', timeout=10000)
    except Exception:
        result = {"unread_count": 0}
        cache.set_cached("unread_count", result)
        return result

    room_els = await page.query_selector_all('a[data-test="room-list-item"]')
    unread = 0
    for el in room_els:
        cls = (await el.get_attribute("class")) or ""
        if "unread" in cls.lower():
            unread += 1

    result = {"unread_count": unread}
    cache.set_cached("unread_count", result)
    return result
