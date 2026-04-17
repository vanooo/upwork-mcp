"""Messaging tools for Upwork MCP."""

from pydantic import BaseModel, Field
from ..browser.client import get_browser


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
    browser = get_browser()
    await browser.ensure_logged_in()
    page = await browser.get_page()

    await page.goto("https://www.upwork.com/ab/messages/rooms/", wait_until="domcontentloaded")

    conversations = await page.evaluate('''(limit) => {
        const results = [];
        const links = document.querySelectorAll('a[href*="/ab/messages/rooms/room_"]');

        for (const link of links) {
            if (results.length >= limit) break;

            const conv = {};
            const href = link.getAttribute('href');
            conv.room_url = href.startsWith('http') ? href : 'https://www.upwork.com' + href;

            const roomMatch = href.match(/rooms\\/(room_[a-f0-9]+)/);
            if (roomMatch) conv.room_id = roomMatch[1];

            // Contact name from .item-title or URL pageTitle
            const nameEl = link.querySelector('.item-title');
            if (nameEl) {
                conv.contact_name = nameEl.textContent.trim();
            } else {
                const titleMatch = href.match(/pageTitle=([^&]+)/);
                if (titleMatch) conv.contact_name = decodeURIComponent(titleMatch[1]).replace(/\\+/g, ' ');
            }

            // Timestamp from .timestamp
            const tsEl = link.querySelector('.timestamp');
            if (tsEl) conv.timestamp = tsEl.textContent.trim();

            // Job title from .item-subtitle
            const jobEl = link.querySelector('.item-subtitle');
            if (jobEl) conv.related_job = jobEl.textContent.trim();

            // Last message from .item-description
            const msgEl = link.querySelector('.item-description');
            if (msgEl) conv.last_message = msgEl.textContent.trim();

            // Unread indicator
            const unreadEl = link.querySelector('[class*="unread"], .badge');
            conv.unread = !!unreadEl;

            if (conv.contact_name) results.push(conv);
        }
        return results;
    }''', params.limit)

    return conversations or []


async def get_conversation_messages(room_id: str, limit: int = 50) -> dict:
    """Get all messages in a specific conversation.

    Args:
        room_id: The room ID or URL
        limit: Maximum messages to return

    Returns conversation details with full message history.
    """
    browser = get_browser()
    await browser.ensure_logged_in()
    page = await browser.get_page()

    if room_id.startswith("http"):
        url = room_id
    else:
        url = f"https://www.upwork.com/ab/messages/rooms/{room_id}"

    await page.goto(url, wait_until="domcontentloaded")

    conversation = await page.evaluate('''(limit) => {
        const result = {messages: []};

        // Contact name from header heading
        const header = document.querySelector('header h2, header h3');
        // Actually the structure has the heading inside a region > header
        const regions = document.querySelectorAll('region, [role="region"], main');

        // Try to find contact name in header area
        const headings = document.querySelectorAll('h2, h3');
        for (const h of headings) {
            const text = h.textContent.trim();
            if (text && text !== 'Messages' && !text.includes('Footer') && text.length < 60) {
                result.contact_name = text;
                break;
            }
        }

        // Related job - look for job title text near header
        const headerEl = document.querySelector('header');
        if (headerEl) {
            const spans = headerEl.querySelectorAll('span, div, a');
            for (const s of spans) {
                const t = s.textContent.trim();
                if (t && t !== result.contact_name && t.length > 10 && !t.includes('GMT') && !t.includes('PM') && !t.includes('AM')) {
                    result.related_job = t;
                    break;
                }
            }
        }

        // Messages - each message is a generic block containing sender, timestamp, content
        // They are inside the main element of the conversation region
        const mainEl = document.querySelector('main') || document.querySelector('[role="main"]');
        if (!mainEl) return result;

        const msgBlocks = mainEl.querySelectorAll(':scope > div, :scope > span');

        for (const block of msgBlocks) {
            const children = block.querySelectorAll(':scope > div, :scope > span, :scope > p');
            if (children.length < 2) continue;

            const texts = [];
            for (const child of children) {
                texts.push(child.textContent.trim());
            }

            // Check if this looks like a message (has sender name and timestamp)
            const hasTimestamp = texts.some(t => t.match(/\\d{4}\\s+at\\s+\\d+:\\d+/));
            if (!hasTimestamp) continue;

            const msg = {};
            // First text that doesn't look like a timestamp is the sender
            for (const t of texts) {
                if (t.match(/\\d{4}\\s+at\\s+\\d+:\\d+/)) {
                    msg.timestamp = t;
                } else if (!msg.sender && t.length < 50 && !t.includes('.png') && !t.includes('.jpg')) {
                    msg.sender = t;
                } else if (msg.sender && msg.timestamp && !msg.content) {
                    msg.content = t;
                }
            }

            // Collect remaining texts as content
            if (msg.sender && !msg.content) {
                const contentTexts = texts.filter(t => t !== msg.sender && t !== msg.timestamp);
                if (contentTexts.length) msg.content = contentTexts.join('\\n');
            }

            if (msg.content) {
                // Check if it's from me
                msg.is_mine = (msg.sender || '').includes('Dmitrii') || (msg.sender || '').includes('Mashkov');
                result.messages.push(msg);
            }
        }

        // Keep only last N messages
        if (result.messages.length > limit) {
            result.messages = result.messages.slice(-limit);
        }

        return result;
    }''', limit)

    conversation["room_id"] = room_id
    return conversation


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

    # Find message input
    input_el = await page.query_selector('[data-test="message-input"], textarea[name*="message"], .message-input textarea')
    if not input_el:
        return {"status": "error", "message": "Message input not found"}

    # Type message
    await input_el.fill(params.message)

    # Find and click send button
    send_btn = await page.query_selector('[data-test="send-button"], button[type="submit"]:has-text("Send"), button:has-text("Send")')
    if not send_btn:
        # Try pressing Enter
        await input_el.press("Enter")
    else:
        await send_btn.click()

    # Wait for message to appear
    import asyncio
    await asyncio.sleep(2)

    # Verify message was sent by checking if input is cleared
    input_value = await input_el.input_value()
    if not input_value:
        return {"status": "sent", "message": "Message sent successfully"}

    return {"status": "unknown", "message": "Could not confirm message was sent"}


async def get_unread_count() -> dict:
    """Get count of unread messages.

    Returns total unread message count.
    """
    browser = get_browser()
    await browser.ensure_logged_in()
    page = await browser.get_page()

    # Check messages badge in header
    await page.goto("https://www.upwork.com/nx/find-work/", wait_until="domcontentloaded")

    unread_el = await page.query_selector('[data-test="messages-badge"], .messages-count, .unread-count')
    if unread_el:
        text = (await unread_el.text_content() or "").strip()
        import re
        numbers = re.findall(r'\d+', text)
        if numbers:
            return {"unread_count": int(numbers[0])}

    return {"unread_count": 0}
