"""Browser client for Upwork automation using Patchright."""

import os
import threading
from typing import Any
from patchright.async_api import async_playwright, BrowserContext, Page
from ..utils.config import PROFILE_DIR, BROWSER_HEADLESS, BROWSER_TIMEOUT

# Real Chrome paths by platform
CHROME_PATHS = [
    "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome",  # macOS
    "/usr/bin/google-chrome",  # Linux
    "/usr/bin/chromium-browser",  # Linux Chromium
    "C:\\Program Files\\Google\\Chrome\\Application\\chrome.exe",  # Windows
    "C:\\Program Files (x86)\\Google\\Chrome\\Application\\chrome.exe",  # Windows x86
]


def find_chrome() -> str | None:
    """Find real Chrome/Chromium browser on system."""
    for path in CHROME_PATHS:
        if os.path.exists(path):
            return path
    return None


class UpworkBrowser:
    """Manages browser instance for Upwork automation via persistent profile."""

    def __init__(self, headless: bool = False, timeout: int = 30000):
        self.headless = headless
        self.timeout = timeout
        self._playwright = None
        self._context: BrowserContext | None = None
        self._page: Page | None = None
        self._started = False

    async def start(self) -> Page:
        """Launch Chrome with persistent profile (anti-detection mode)."""
        if self._started and self._page and not self._page.is_closed():
            return self._page

        chrome_path = find_chrome()
        if not chrome_path:
            raise RuntimeError("Google Chrome not found. Please install it.")

        PROFILE_DIR.mkdir(parents=True, exist_ok=True)

        # Remove stale lock files from previous crashed sessions
        for lock_file in ["SingletonLock", "SingletonCookie", "SingletonSocket"]:
            lock_path = PROFILE_DIR / lock_file
            if lock_path.exists():
                lock_path.unlink()

        self._playwright = await async_playwright().start()

        # Launch persistent context — uses real Chrome binary with saved profile.
        # This avoids connect_over_cdp's setDownloadBehavior limitation and
        # keeps anti-detection properties by using the real Chrome.
        self._context = await self._playwright.chromium.launch_persistent_context(
            user_data_dir=str(PROFILE_DIR),
            executable_path=chrome_path,
            headless=self.headless,
            args=[
                "--no-first-run",
                "--no-default-browser-check",
                "--disable-blink-features=AutomationControlled",
            ],
        )

        self._page = self._context.pages[0] if self._context.pages else await self._context.new_page()
        self._page.set_default_timeout(self.timeout)
        self._started = True
        return self._page

    async def get_page(self) -> Page:
        """Get a fresh page from the browser context.

        Creates a new page per call so concurrent tool calls don't race-navigate
        the same tab. Detects a crashed Chrome context and restarts automatically.
        """
        if not self._started or not self._context or self._context.is_closed():
            self._started = False
            self._page = None
            return await self.start()
        page = await self._context.new_page()
        page.set_default_timeout(self.timeout)
        return page

    async def close(self):
        """Close browser context and playwright."""
        if self._context:
            await self._context.close()
        if self._playwright:
            await self._playwright.stop()
            self._playwright = None
        self._context = None
        self._page = None
        self._started = False

    async def is_logged_in(self) -> bool:
        """Check if user is authenticated on Upwork."""
        page = await self.get_page()
        try:
            await page.goto("https://www.upwork.com/nx/find-work/best-matches", wait_until="domcontentloaded")
            await page.wait_for_load_state("networkidle", timeout=20000)

            current_url = page.url.lower()
            title = await page.title()

            if "moment" in title.lower():
                print("Cloudflare challenge detected. Please solve it in the browser window.")
                return False

            if "login" in current_url or "ab/account-security" in current_url:
                return False

            return True
        except Exception as e:
            print(f"Login check error: {e}")
            return False

    async def ensure_logged_in(self) -> bool:
        """Verify login status, raise error if not logged in."""
        if not await self.is_logged_in():
            raise RuntimeError(
                "Not logged in to Upwork. Run 'uvx upwork-mcp --login' to authenticate."
            )
        return True

    async def navigate(self, url: str, wait_until: str = "domcontentloaded") -> Page:
        """Navigate to URL and return page."""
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
        except Exception:
            pass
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

    async def extract_attribute(self, selector: str, attribute: str, default: str = "") -> str:
        """Extract attribute value from selector."""
        page = await self.get_page()
        try:
            element = await page.query_selector(selector)
            if element:
                return (await element.get_attribute(attribute)) or default
        except Exception:
            pass
        return default


# Global browser instance
_browser: UpworkBrowser | None = None
_browser_lock = threading.Lock()


def get_browser(headless: bool = BROWSER_HEADLESS, timeout: int = BROWSER_TIMEOUT) -> UpworkBrowser:
    """Get or create global browser instance. Defaults read from config."""
    global _browser
    with _browser_lock:
        if _browser is None:
            _browser = UpworkBrowser(headless=headless, timeout=timeout)
        elif _browser is not None and not _browser._started:
            _browser.headless = headless
            _browser.timeout = timeout
    return _browser


async def close_browser():
    """Close global browser instance."""
    global _browser
    with _browser_lock:
        if _browser:
            await _browser.close()
            _browser = None
