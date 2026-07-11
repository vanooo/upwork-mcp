"""Browser client for Upwork automation using Patchright with CDP."""

import asyncio
import logging
import os
import socket
import subprocess
from pathlib import Path
from typing import Any
from urllib.parse import urlparse

from patchright.async_api import async_playwright, Browser, BrowserContext, Page

logger = logging.getLogger("upwork-mcp.browser")

PROFILE_DIR = Path.home() / ".upwork-mcp" / "chrome-profile"
# The chosen CDP port is randomized per install and persisted here so that a
# subsequent process can re-attach to an already-running Chrome instance.
PORT_FILE = PROFILE_DIR / ".cdp-port"

# Cache the resolved port for the lifetime of this process.
_cdp_port: int | None = None

# How long a positive login check stays trusted before we re-verify.
LOGIN_CACHE_TTL = 300  # seconds

# Only these hosts may be navigated to. Prevents an attacker-controlled or
# prompt-injected URL from steering the authenticated browser off-site
# (SSRF / navigation injection / file:// reads).
ALLOWED_HOST_SUFFIX = ".upwork.com"
ALLOWED_HOSTS = {"upwork.com", "www.upwork.com"}

# Real Chrome paths by platform
CHROME_PATHS = [
    "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome",  # macOS
    "/usr/bin/google-chrome",  # Linux
    "/usr/bin/chromium-browser",  # Linux Chromium
    "C:\\Program Files\\Google\\Chrome\\Application\\chrome.exe",  # Windows
    "C:\\Program Files (x86)\\Google\\Chrome\\Application\\chrome.exe",  # Windows x86
]


def validate_upwork_url(url: str) -> str:
    """Return url unchanged if it is a safe Upwork https(s) URL, else raise.

    Guards every navigation so untrusted input (job/proposal/contract URLs,
    room IDs) cannot redirect the authenticated session to an arbitrary host
    or a non-web scheme such as file:// or javascript:.
    """
    if not isinstance(url, str) or not url.strip():
        raise ValueError("Empty or invalid URL")

    parsed = urlparse(url.strip())
    if parsed.scheme not in ("http", "https"):
        raise ValueError(f"Refusing to navigate to non-http(s) URL: {url!r}")

    host = (parsed.hostname or "").lower()
    if host not in ALLOWED_HOSTS and not host.endswith(ALLOWED_HOST_SUFFIX):
        raise ValueError(f"Refusing to navigate outside upwork.com: {url!r}")

    return url


def find_chrome() -> str | None:
    """Find real Chrome/Chromium browser on system."""
    for path in CHROME_PATHS:
        if os.path.exists(path):
            return path
    return None


def _pick_free_port() -> int:
    """Ask the OS for a free ephemeral port bound to loopback."""
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def _read_saved_port() -> int | None:
    """Read the persisted CDP port, if any."""
    try:
        return int(PORT_FILE.read_text().strip())
    except Exception:
        return None


def _save_port(port: int) -> None:
    """Persist the chosen CDP port next to the browser profile."""
    try:
        PROFILE_DIR.mkdir(parents=True, exist_ok=True)
        PORT_FILE.write_text(str(port))
    except Exception as e:
        logger.warning("Could not persist CDP port: %s", e)


def is_chrome_running_with_debug(port: int | None = None) -> bool:
    """Check if Chrome is reachable on the given (or saved) debug port."""
    if port is None:
        port = _read_saved_port()
        if port is None:
            return False

    import urllib.request

    try:
        with urllib.request.urlopen(
            f"http://127.0.0.1:{port}/json/version", timeout=2
        ) as resp:
            return resp.status == 200
    except Exception:
        return False


def get_cdp_port() -> int | None:
    """Return a live CDP port to attach to, or None if Chrome isn't running.

    Resolution order: the port chosen earlier this process, then the persisted
    port (if Chrome is still listening on it).
    """
    global _cdp_port
    if _cdp_port is not None and is_chrome_running_with_debug(_cdp_port):
        return _cdp_port

    saved = _read_saved_port()
    if saved is not None and is_chrome_running_with_debug(saved):
        _cdp_port = saved
        return _cdp_port

    return None


def start_chrome_with_debug() -> int | None:
    """Start Chrome with remote debugging on a random loopback port.

    Returns the port Chrome is listening on, or None on failure. Reuses an
    already-running instance if one is reachable on the saved port.
    """
    global _cdp_port

    # Reuse an existing instance if present.
    existing = get_cdp_port()
    if existing is not None:
        return existing

    chrome_path = find_chrome()
    if not chrome_path:
        return None

    PROFILE_DIR.mkdir(parents=True, exist_ok=True)

    port = _pick_free_port()

    # Start Chrome with a randomized debugging port bound to loopback only.
    # A well-known port (9222) plus an unauthenticated CDP endpoint lets any
    # local process hijack the logged-in session; randomizing raises the bar.
    subprocess.Popen(
        [
            chrome_path,
            f"--remote-debugging-port={port}",
            "--remote-debugging-address=127.0.0.1",
            f"--user-data-dir={PROFILE_DIR}",
            "--no-first-run",
            "--no-default-browser-check",
        ],
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )

    # Wait for Chrome to start listening.
    import time

    for _ in range(20):
        if is_chrome_running_with_debug(port):
            _cdp_port = port
            _save_port(port)
            return port
        time.sleep(0.5)

    if is_chrome_running_with_debug(port):
        _cdp_port = port
        _save_port(port)
        return port

    return None


class UpworkBrowser:
    """Manages browser instance for Upwork automation via CDP."""

    def __init__(self, headless: bool = False, timeout: int = 30000):
        self.headless = headless  # Ignored for CDP mode (attaches to real Chrome)
        self.timeout = timeout
        self._playwright = None
        self._browser: Browser | None = None
        self._context: BrowserContext | None = None
        self._page: Page | None = None
        self._started = False
        # Serializes tool access to the single shared page. asyncio.Lock is not
        # reentrant, so callers must acquire it at the tool boundary only.
        self._lock = asyncio.Lock()
        # Monotonic timestamp of the last successful login verification.
        self._login_verified_at: float | None = None

    @property
    def lock(self) -> asyncio.Lock:
        """Lock guarding the shared page; acquire once per top-level tool call."""
        return self._lock

    async def start(self) -> Page:
        """Connect to Chrome via CDP."""
        if self._started and self._page:
            return self._page

        # Ensure Chrome is running with a debug port.
        port = get_cdp_port()
        if port is None:
            logger.info("Starting Chrome with debug port...")
            port = start_chrome_with_debug()
            if port is None:
                raise RuntimeError(
                    "Could not start Chrome. Please ensure Google Chrome is "
                    "installed, or start it manually with "
                    "--remote-debugging-port=<port>."
                )
            await asyncio.sleep(2)

        self._playwright = await async_playwright().start()

        # Connect via CDP
        self._browser = await self._playwright.chromium.connect_over_cdp(
            f"http://127.0.0.1:{port}"
        )

        contexts = self._browser.contexts
        if contexts:
            self._context = contexts[0]
            self._page = (
                self._context.pages[0]
                if self._context.pages
                else await self._context.new_page()
            )
        else:
            self._context = await self._browser.new_context()
            self._page = await self._context.new_page()

        self._page.set_default_timeout(self.timeout)
        self._started = True
        return self._page

    async def get_page(self) -> Page:
        """Get or create page instance."""
        if not self._started or not self._page:
            return await self.start()
        return self._page

    async def close(self):
        """Disconnect from browser (doesn't close Chrome)."""
        if self._playwright:
            await self._playwright.stop()
            self._playwright = None
        self._browser = None
        self._context = None
        self._page = None
        self._started = False
        self._login_verified_at = None

    async def is_logged_in(self) -> bool:
        """Check if user is authenticated on Upwork (always hits the network)."""
        page = await self.get_page()
        try:
            await page.goto(
                "https://www.upwork.com/nx/find-work/best-matches",
                wait_until="domcontentloaded",
            )

            # Wait for page to stabilize (Cloudflare or content)
            for _ in range(10):
                await asyncio.sleep(2)
                title = await page.title()
                if "moment" not in title.lower():
                    break

            current_url = page.url.lower()
            title = await page.title()

            # Check for Cloudflare (still showing)
            if "moment" in title.lower():
                logger.warning(
                    "Cloudflare challenge detected. Solve it in the browser window."
                )
                return False

            # Check for login redirect
            if "login" in current_url or "ab/account-security" in current_url:
                return False

            return True
        except Exception as e:
            logger.warning("Login check error: %s", e)
            return False

    async def ensure_logged_in(self) -> bool:
        """Verify login status, raising if not logged in.

        Uses a short-lived cache so back-to-back tool calls don't each pay a
        full navigation + Cloudflare wait.
        """
        now = asyncio.get_running_loop().time()
        if (
            self._login_verified_at is not None
            and (now - self._login_verified_at) < LOGIN_CACHE_TTL
        ):
            return True

        if not await self.is_logged_in():
            self._login_verified_at = None
            raise RuntimeError(
                "Not logged in to Upwork. Run 'uvx upwork-mcp --login' to authenticate."
            )
        self._login_verified_at = now
        return True

    def invalidate_login_cache(self) -> None:
        """Force the next ensure_logged_in() to re-verify against the network."""
        self._login_verified_at = None

    async def navigate(self, url: str, wait_until: str = "domcontentloaded") -> Page:
        """Navigate to a validated Upwork URL and return page."""
        validate_upwork_url(url)
        page = await self.get_page()
        await page.goto(url, wait_until=wait_until)
        return page

    async def wait_for_selector(self, selector: str, timeout: int | None = None) -> Any:
        """Wait for element to appear."""
        page = await self.get_page()
        return await page.wait_for_selector(selector, timeout=timeout or self.timeout)

    async def extract_text(self, selector: str, default: str = "") -> str:
        """Extract text content from selector."""
        page = await self.get_page()
        try:
            element = await page.query_selector(selector)
            if element:
                return (await element.text_content() or "").strip()
        except Exception as e:
            logger.debug("extract_text(%r) failed: %s", selector, e)
        return default

    async def extract_texts(self, selector: str) -> list[str]:
        """Extract text from all matching elements."""
        page = await self.get_page()
        elements = await page.query_selector_all(selector)
        texts = []
        for el in elements:
            text = await el.text_content()
            if text:
                texts.append(text.strip())
        return texts

    async def extract_attribute(
        self, selector: str, attribute: str, default: str = ""
    ) -> str:
        """Extract attribute value from selector."""
        page = await self.get_page()
        try:
            element = await page.query_selector(selector)
            if element:
                return (await element.get_attribute(attribute)) or default
        except Exception as e:
            logger.debug("extract_attribute(%r, %r) failed: %s", selector, attribute, e)
        return default


# Global browser instance
_browser: UpworkBrowser | None = None


def get_browser(headless: bool = False, timeout: int = 30000) -> UpworkBrowser:
    """Get or create global browser instance."""
    global _browser
    if _browser is None:
        _browser = UpworkBrowser(headless=headless, timeout=timeout)
    return _browser


async def close_browser():
    """Close global browser instance."""
    global _browser
    if _browser:
        await _browser.close()
        _browser = None
