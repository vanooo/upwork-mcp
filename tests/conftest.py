"""Pytest configuration and fixtures for Upwork MCP tests."""

import pytest
import sys
from pathlib import Path

# Add src to path
sys.path.insert(0, str(Path(__file__).parent.parent / "src"))


@pytest.fixture
async def browser():
    """Create browser instance for tests."""
    from upwork_mcp.browser.client import UpworkBrowser

    browser = UpworkBrowser(headless=True, timeout=30000)
    yield browser
    await browser.close()
