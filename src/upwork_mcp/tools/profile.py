"""Profile and connects tools for Upwork MCP."""

from ..browser.client import get_browser


async def get_my_profile() -> dict:
    """Get your Upwork freelancer profile information.

    Returns profile data including name, title, hourly rate, JSS score,
    availability status, and skill tags.
    """
    browser = get_browser()
    await browser.ensure_logged_in()
    page = await browser.get_page()

    profile = {}

    # Get name and title from find-work sidebar
    await page.goto("https://www.upwork.com/nx/find-work/best-matches", wait_until="domcontentloaded")

    sidebar_data = await page.evaluate('''() => {
        const result = {};

        // Name: find heading with link to /freelancers/
        const allHeadings = document.querySelectorAll('h1, h2, h3, h4');
        for (const h of allHeadings) {
            const link = h.querySelector('a[href*="/freelancers/"]');
            if (link) {
                result.name = link.textContent.trim();
                result.profile_url = link.getAttribute('href');
                // Title is the next sibling element after the heading
                let next = h.nextElementSibling;
                while (next) {
                    const t = next.textContent.trim();
                    if (t.length > 10 && !next.querySelector('a')) {
                        result.title = t;
                        break;
                    }
                    next = next.nextElementSibling;
                }
                break;
            }
        }

        // Fallback: name from nav Account Settings button
        if (!result.name) {
            const navEls = document.querySelectorAll('button span, button div');
            for (const el of navEls) {
                const t = el.textContent.trim();
                // Look for "FirstName LastName" pattern (2+ words, each capitalized)
                if (t.match(/^[A-Z][a-z]+\\s+[A-Z][a-z]+/) && t.length < 40) {
                    result.name = t;
                    break;
                }
            }
        }

        // Profile completeness
        const progressbar = document.querySelector('[role="progressbar"]');
        if (progressbar) {
            const val = progressbar.getAttribute('aria-valuenow');
            if (val) result.profile_completeness = val + '%';
        }
        // Fallback: look for "100%" near "Complete"
        if (!result.profile_completeness) {
            const spans = document.querySelectorAll('span, div');
            for (const s of spans) {
                const t = s.textContent.trim();
                if (t === '100%' && s.children.length === 0) {
                    result.profile_completeness = t;
                    break;
                }
            }
        }

        return result;
    }''')
    profile.update(sidebar_data or {})

    # Now get stats from my-stats page
    await page.goto("https://www.upwork.com/nx/my-stats/", wait_until="domcontentloaded")

    stats_data = await page.evaluate('''() => {
        const result = {};
        const main = document.querySelector('main, [role="main"]') || document.body;

        // All leaf-ish text elements in main
        const allEls = main.querySelectorAll('h2, h3, h4, span, div, p');

        // 12-month earnings: heading then sibling with $ amount
        const headings = main.querySelectorAll('h2, h3, h4');
        for (const h of headings) {
            const ht = h.textContent.trim();
            if (ht.includes('12-month earnings')) {
                // Search siblings and parent descendants
                let parent = h.parentElement;
                for (let i = 0; i < 3 && parent; i++) {
                    const els = parent.querySelectorAll('span, div, p');
                    for (const el of els) {
                        const t = el.textContent.trim();
                        if (t.match(/^\\$[\\d,.]+[KMB]?$/) && el.children.length === 0) {
                            result.earnings_12_months = t;
                            break;
                        }
                    }
                    if (result.earnings_12_months) break;
                    parent = parent.parentElement;
                }
            }
            if (ht.includes('Job Success Score') && !result.job_success_score) {
                // JSS percentage is a sibling element, may be several levels up
                let parent = h.parentElement;
                for (let i = 0; i < 4 && parent; i++) {
                    const els = parent.querySelectorAll('span, div, p');
                    for (const el of els) {
                        const t = el.textContent.trim();
                        if (t.match(/^\\d+%$/) && el.children.length === 0) {
                            result.job_success_score = t;
                            break;
                        }
                    }
                    if (result.job_success_score) break;
                    parent = parent.parentElement;
                }
            }
            const connectsMatch = ht.match(/Connects:\\s*(\\d+)/);
            if (connectsMatch) result.connects = parseInt(connectsMatch[1]);
        }

        // Badge
        const badges = ['Expert-Vetted', 'Top Rated Plus', 'Top Rated', 'Rising Talent'];
        for (const el of allEls) {
            const t = el.textContent.trim();
            if (badges.includes(t) && el.children.length <= 1) {
                result.badge = t;
                break;
            }
        }

        return result;
    }''')

    if stats_data:
        if stats_data.get("earnings_12_months"):
            profile["earnings_12_months"] = stats_data["earnings_12_months"]
        if stats_data.get("job_success_score"):
            profile["job_success_score"] = stats_data["job_success_score"]
        if stats_data.get("connects") is not None:
            profile["connects"] = {"available": stats_data["connects"]}
        if stats_data.get("badge"):
            profile["badge"] = stats_data["badge"]

    return profile


async def get_connects_balance() -> dict:
    """Get current Upwork Connects balance and usage.

    Returns the number of available connects, pending connects,
    and connects balance details.
    """
    browser = get_browser()
    await browser.ensure_logged_in()
    page = await browser.get_page()

    connects = {}

    # Navigate to connects history page
    await page.goto("https://www.upwork.com/nx/plans/connects/history/", wait_until="domcontentloaded")

    # Balance from heading "N Connects"
    balance = await page.evaluate('''() => {
        const headings = document.querySelectorAll('h1, h2, h3');
        for (const h of headings) {
            const match = h.textContent.match(/(\\d+)\\s*Connects/);
            if (match) return parseInt(match[1]);
        }
        return null;
    }''')
    if balance is not None:
        connects["available"] = balance

    return connects


async def get_profile_stats() -> dict:
    """Get profile statistics including earnings and work history.

    Returns stats like total earnings, hours worked, jobs completed.
    """
    browser = get_browser()
    await browser.ensure_logged_in()
    page = await browser.get_page()

    await page.goto("https://www.upwork.com/nx/my-stats/", wait_until="domcontentloaded")

    stats = {}

    # Extract all stats via JS
    data = await page.evaluate('''() => {
        const result = {};
        const main = document.querySelector('main, [role="main"]') || document.body;
        const headings = main.querySelectorAll('h2, h3, h4');

        for (const h of headings) {
            const ht = h.textContent.trim();

            // 12-month earnings
            if (ht.includes('12-month earnings') && !result.earnings_12_months) {
                let parent = h.parentElement;
                for (let i = 0; i < 3 && parent; i++) {
                    const els = parent.querySelectorAll('span, div, p');
                    for (const el of els) {
                        const t = el.textContent.trim();
                        if (t.match(/^\\$[\\d,.]+[KMB]?$/) && el.children.length === 0) {
                            result.earnings_12_months = t;
                            break;
                        }
                    }
                    if (result.earnings_12_months) break;
                    parent = parent.parentElement;
                }
            }

            // JSS
            if (ht.includes('Job Success Score') && !result.job_success_score) {
                let parent = h.parentElement;
                for (let i = 0; i < 4 && parent; i++) {
                    const els = parent.querySelectorAll('span, div, p');
                    for (const el of els) {
                        const t = el.textContent.trim();
                        if (t.match(/^\\d+%$/) && el.children.length === 0) {
                            result.job_success_score = t;
                            break;
                        }
                    }
                    if (result.job_success_score) break;
                    parent = parent.parentElement;
                }
            }

            // Profile views
            const pvMatch = ht.match(/(\\d+)\\s*profile views/);
            if (pvMatch) result.profile_views = parseInt(pvMatch[1]);

            // Proposals sent
            const psMatch = ht.match(/(\\d+)\\s*proposals sent/);
            if (psMatch) result.proposals_sent = parseInt(psMatch[1]);

            // Connects
            const cMatch = ht.match(/Connects:\\s*(\\d+)/);
            if (cMatch) result.connects = parseInt(cMatch[1]);
        }

        // Badge
        const badges = ['Expert-Vetted', 'Top Rated Plus', 'Top Rated', 'Rising Talent'];
        const allEls = main.querySelectorAll('span, div');
        for (const el of allEls) {
            const t = el.textContent.trim();
            if (badges.includes(t) && el.children.length <= 1) {
                result.badge = t;
                break;
            }
        }

        return result;
    }''')

    stats.update(data or {})
    return stats
