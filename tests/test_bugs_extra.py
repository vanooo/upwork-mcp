"""Tests proving bugs 3-12 exist in upwork-mcp.

Each test asserts the CORRECT behavior.
FAIL = bug confirmed. PASS = bug fixed.
"""

import ast
import inspect
import re
import pytest


# ---------------------------------------------------------------------------
# Bug 3: search_jobs ignores category, budget_min, budget_max
# JobSearchParams has the fields, server.py passes them, but search_jobs()
# never reads params.category / params.budget_min / params.budget_max
# when building query_params. They have ZERO effect on the search URL.
# ---------------------------------------------------------------------------


def test_bug3_search_jobs_adds_category_to_url():
    from upwork_mcp.tools.jobs import search_jobs

    source = inspect.getsource(search_jobs)
    tree = ast.parse(source)
    func = tree.body[0]

    category_in_query = False
    for node in ast.walk(func):
        if isinstance(node, ast.Attribute):
            if isinstance(node.value, ast.Name) and node.value.id == "params":
                if node.attr == "category":
                    category_in_query = True

    assert category_in_query, (
        "Bug3: params.category exists in model but is never read in "
        "search_jobs() — the category filter has zero effect on search results"
    )


def test_bug3_search_jobs_adds_budget_min_to_url():
    from upwork_mcp.tools.jobs import search_jobs

    source = inspect.getsource(search_jobs)
    assert "params.budget_min" in source, (
        "Bug3: params.budget_min exists in model but is never read in "
        "search_jobs() — the minimum budget filter has zero effect"
    )


def test_bug3_search_jobs_adds_budget_max_to_url():
    from upwork_mcp.tools.jobs import search_jobs

    source = inspect.getsource(search_jobs)
    assert "params.budget_max" in source, (
        "Bug3: params.budget_max exists in model but is never read in "
        "search_jobs() — the maximum budget filter has zero effect"
    )


def test_bug3_server_passes_category_but_tool_ignores_it():
    import upwork_mcp.server as server_mod
    from upwork_mcp.tools.jobs import search_jobs

    server_source = inspect.getsource(server_mod.upwork_search_jobs)
    tool_source = inspect.getsource(search_jobs)

    server_passes = "category" in server_source
    tool_uses = "params.category" in tool_source

    assert not server_passes or tool_uses, (
        "Bug3: server.py passes category=... to JobSearchParams, but "
        "search_jobs() never reads params.category — end-to-end dead param"
    )


# ---------------------------------------------------------------------------
# Bug 4: get_job_details parses ALL p, span, div elements on the page.
# Line 159: query_selector_all("p, span, div") matches thousands of elements.
# Extremely slow + false positives for budget detection (any $ in any element).
# ---------------------------------------------------------------------------


def test_bug4_get_job_details_uses_targeted_selectors():
    from upwork_mcp.tools.jobs import get_job_details

    source = inspect.getsource(get_job_details)
    lines = source.split("\n")

    for i, line in enumerate(lines):
        stripped = line.strip()
        if 'query_selector_all("p, span, div")' in stripped:
            assert False, (
                f"Bug4: get_job_details uses query_selector_all('p, span, div') "
                f"which matches ALL paragraphs, spans, and divs on the page — "
                f"thousands of elements, extremely slow + false positive budget matches"
            )


def test_bug4_budget_detection_is_not_too_broad():
    from upwork_mcp.tools.jobs import get_job_details

    source = inspect.getsource(get_job_details)
    tree = ast.parse(source)
    func = tree.body[0]

    broad_selectors = []
    for node in ast.walk(func):
        if isinstance(node, ast.Constant) and isinstance(node.value, str):
            val = node.value
            if val in ("p, span, div", "p", "span", "div"):
                if "query_selector_all" in source:
                    broad_selectors.append(val)

    assert not broad_selectors, (
        f"Bug4: get_job_details uses overly broad CSS selectors {broad_selectors} "
        f"via query_selector_all — matches thousands of elements per page"
    )


def test_bug4_get_job_details_has_explicit_budget_selector():
    from upwork_mcp.tools.jobs import get_job_details

    source = inspect.getsource(get_job_details)

    has_broad_all = 'query_selector_all("p, span, div")' in source
    has_targeted_budget = (
        '[data-test="budget"]' in source or "[data-test='budget']" in source
    )

    assert not has_broad_all or has_targeted_budget, (
        "Bug4: get_job_details uses query_selector_all('p, span, div') to "
        "find budget but has no targeted [data-test='budget'] selector — "
        "relies on matching any element with '$' in text (false positives)"
    )
    if "query_selector_all" in source:
        assert has_targeted_budget, (
            "Bug4: get_job_details uses query_selector_all on broad selectors "
            "instead of targeted [data-test='budget'] or similar selectors"
        )


# ---------------------------------------------------------------------------
# Bug 5: upwork_check_session breaks the global browser.
# server.py:294-305 calls browser.close() but NOT close_browser().
# Global _browser still points to the closed instance — next call crashes.
# ---------------------------------------------------------------------------


def test_bug5_check_session_calls_close_browser_not_just_close():
    import upwork_mcp.server as server_mod

    source = inspect.getsource(server_mod.upwork_check_session)
    has_close_browser = "close_browser" in source
    has_browser_close = "browser.close" in source or ".close()" in source

    assert has_close_browser, (
        "Bug5: upwork_check_session calls browser.close() but not "
        "close_browser() — global _browser still references closed instance, "
        "next tool call will crash with 'Target closed' error"
    )


def test_bug5_check_session_does_not_leave_stale_browser_reference():
    import upwork_mcp.server as server_mod

    source = inspect.getsource(server_mod.upwork_check_session)

    if "browser.close()" in source or "await browser.close()" in source:
        assert "close_browser" in source, (
            "Bug5: browser.close() is called but _browser global is not "
            "set to None — subsequent get_browser() returns stale closed instance"
        )


# ---------------------------------------------------------------------------
# Bug 6: BROWSER_HEADLESS and BROWSER_TIMEOUT in config.py are never used.
# get_browser() accepts headless/timeout directly as parameters instead
# of reading from the config values defined at config.py:24-25.
# ---------------------------------------------------------------------------


def test_bug6_get_browser_uses_config_values():
    import upwork_mcp.browser.client as client_mod
    import upwork_mcp.utils.config as config_mod

    source = inspect.getsource(client_mod.get_browser)
    uses_config = "config" in source and (
        "BROWSER_HEADLESS" in source or "BROWSER_TIMEOUT" in source
    )

    assert uses_config or ("BROWSER_HEADLESS" not in inspect.getsource(config_mod)), (
        "Bug6: config.py defines BROWSER_HEADLESS and BROWSER_TIMEOUT but "
        "get_browser() never reads them — dead config variables"
    )


def test_bug6_config_browser_headless_is_used_somewhere():
    import upwork_mcp.utils.config as config_mod

    assert hasattr(config_mod, "BROWSER_HEADLESS"), (
        "Config should define BROWSER_HEADLESS"
    )

    import upwork_mcp.browser.client as client_mod

    client_source = inspect.getsource(client_mod)

    assert "BROWSER_HEADLESS" in client_source, (
        "Bug6: config.py:24 defines BROWSER_HEADLESS but browser/client.py "
        "never imports or references it — dead configuration"
    )


def test_bug6_config_browser_timeout_is_used_somewhere():
    import upwork_mcp.utils.config as config_mod

    assert hasattr(config_mod, "BROWSER_TIMEOUT"), (
        "Config should define BROWSER_TIMEOUT"
    )

    import upwork_mcp.browser.client as client_mod

    client_source = inspect.getsource(client_mod)

    assert "BROWSER_TIMEOUT" in client_source, (
        "Bug6: config.py:25 defines BROWSER_TIMEOUT but browser/client.py "
        "never imports or references it — dead configuration"
    )


# ---------------------------------------------------------------------------
# Bug 7: No concurrency protection — all tools share _browser without locks.
# Parallel MCP tool calls can race on get_browser() → two browser instances.
# ---------------------------------------------------------------------------


def test_bug7_client_module_has_lock_mechanism():
    import upwork_mcp.browser.client as client_mod

    source = inspect.getsource(client_mod)
    tree = ast.parse(source)

    has_lock_import = False
    has_lock_usage = False

    for node in ast.walk(tree):
        if isinstance(node, ast.ImportFrom):
            if node.module and ("threading" in node.module or "asyncio" in node.module):
                for alias in node.names:
                    if "Lock" in alias.name:
                        has_lock_import = True
        if isinstance(node, ast.Import):
            for alias in node.names:
                if "Lock" in alias.name:
                    has_lock_import = True

    if not has_lock_import:
        for node in ast.walk(tree):
            if isinstance(node, ast.Attribute):
                if "lock" in node.attr.lower():
                    has_lock_usage = True

    assert has_lock_import or has_lock_usage, (
        "Bug7: browser/client.py uses a global _browser without any "
        "lock/mutex — concurrent tool calls can create multiple browser "
        "instances or race on the shared state"
    )


def test_bug7_get_browser_is_thread_safe():
    from upwork_mcp.browser.client import get_browser

    source = inspect.getsource(get_browser)
    has_sync_mechanism = any(
        kw in source for kw in ["lock", "Lock", "Semaphore", "acquire", "async with"]
    )

    assert has_sync_mechanism, (
        "Bug7: get_browser() checks and mutates global _browser without "
        "synchronization — two concurrent calls both see _browser=None and "
        "create separate browser instances"
    )


# ---------------------------------------------------------------------------
# Bug 8: get_work_diary fragile URL construction.
# contract_url.replace("/contracts/", "/work-diary/") silently produces
# a wrong URL if the original path doesn't contain "/contracts/" exactly.
# ---------------------------------------------------------------------------


def test_bug8_work_diary_does_not_use_naive_replace():
    from upwork_mcp.tools.contracts import get_work_diary

    source = inspect.getsource(get_work_diary)
    assert '.replace("/contracts/", "/work-diary/")' not in source, (
        'Bug8: get_work_diary uses contract_url.replace("/contracts/", '
        '"/work-diary/") — silently breaks if URL has different path format '
        "(e.g. /contract/ instead of /contracts/). Should use urllib.parse."
    )


def test_bug8_work_diary_handles_non_standard_url():
    from upwork_mcp.tools.contracts import get_work_diary

    source = inspect.getsource(get_work_diary)

    has_replace = '.replace("/contracts/", "/work-diary/")' in source
    has_urlparse = "urlparse" in source or "urllib.parse" in source

    assert not has_replace or has_urlparse, (
        "Bug8: get_work_diary uses naive str.replace for URL manipulation "
        "instead of proper URL parsing — breaks on non-standard contract URLs"
    )


def test_bug8_replace_produces_correct_url():
    url1 = "https://www.upwork.com/contract/12345"
    result1 = url1.replace("/contracts/", "/work-diary/")
    assert "/work-diary/" not in result1, (
        'Bug8: str.replace("/contracts/", "/work-diary/") wrongly succeeds '
        f'on URL "{url1}" — expected no match but got substitution'
    )


# ---------------------------------------------------------------------------
# Bug 9: send_message unreliable send verification.
# input_value() does NOT work with contenteditable divs — returns empty
# string always, so the check `if not input_value` always thinks message
# was sent successfully.
# ---------------------------------------------------------------------------


def test_bug9_send_message_does_not_use_input_value_for_verification():
    from upwork_mcp.tools.messages import send_message

    source = inspect.getsource(send_message)
    assert "input_value" not in source, (
        "Bug9: send_message uses input_value() to verify message was sent, "
        "but input_value() returns '' for contenteditable divs — the check "
        "always passes even if the message failed to send"
    )


def test_bug9_send_message_has_robust_verification():
    from upwork_mcp.tools.messages import send_message

    source = inspect.getsource(send_message)
    has_input_value = "input_value" in source
    has_dom_check = (
        "query_selector" in source
        and "sent" not in source.split("input_value")[0].split("\n")[-1]
    )

    assert not has_input_value, (
        "Bug9: send_message verifies sending with input_value() which always "
        "returns '' for contenteditable elements — false positive on every call"
    )


# ---------------------------------------------------------------------------
# Bug 10: get_connects_balance double navigation.
# If connects balance is not found on the first page, it navigates to a
# second page — but continues searching for pending_connects using
# selectors from the FIRST page (which is gone now).
# ---------------------------------------------------------------------------


def test_bug10_pending_connects_searched_on_correct_page():
    from upwork_mcp.tools.profile import get_connects_balance

    source = inspect.getsource(get_connects_balance)
    tree = ast.parse(source)
    func = tree.body[0]

    pending_selector = None
    for node in ast.walk(func):
        if isinstance(node, ast.Constant) and isinstance(node.value, str):
            if "pending" in node.value and "connects" in node.value.lower():
                pending_selector = node

    assert pending_selector is not None, "Should have pending_connects selector"

    all_ifs = []
    for node in ast.walk(func):
        if isinstance(node, ast.If):
            all_ifs.append(node)

    pending_inside_available_guard = False
    for if_node in all_ifs:
        for child in ast.walk(if_node):
            if child is pending_selector:
                pending_inside_available_guard = True

    assert pending_inside_available_guard, (
        "Bug10: pending_connects query is outside the 'if available not in connects' "
        "block — runs on the wrong page (find-work instead of connects/balance) "
        "when the first page didn't have available connects"
    )


def test_bug10_pending_connects_search_after_page_navigation():
    from upwork_mcp.tools.profile import get_connects_balance

    source = inspect.getsource(get_connects_balance)
    tree = ast.parse(source)
    func = tree.body[0]

    gotos = []
    pending_queries = []

    for node in ast.walk(func):
        if isinstance(node, ast.Expr) and isinstance(node.value, ast.Await):
            call = node.value.value
            if isinstance(call, ast.Call):
                if isinstance(call.func, ast.Attribute):
                    if call.func.attr == "goto":
                        gotos.append(node.lineno)
        if isinstance(node, ast.Attribute) and node.attr == "query_selector":
            for child in ast.walk(func):
                if isinstance(child, ast.Constant) and isinstance(child.value, str):
                    if "pending" in child.value.lower():
                        pending_queries.append(child.lineno)

    if len(gotos) >= 2 and pending_queries:
        last_goto = max(gotos)
        first_pending = min(pending_queries)
        assert first_pending > last_goto, (
            "Bug10: get_connects_balance searches for pending_connects "
            "before the second page.goto — if the first page didn't have "
            "available connects, it navigates away but pending_connects "
            "selectors are from the old page"
        )


# ---------------------------------------------------------------------------
# Bug 11: README describes CDP architecture but code uses
# launch_persistent_context. Dead CDP references in README.
# ---------------------------------------------------------------------------


def test_bug11_readme_does_not_claim_cdp():
    from pathlib import Path

    readme_path = Path(__file__).parent.parent / "README.md"
    readme = readme_path.read_text()

    assert "Chrome DevTools Protocol" not in readme and "CDP" not in readme, (
        "Bug11: README.md describes 'Chrome DevTools Protocol (CDP)' and "
        "mentions CDP multiple times, but the actual code uses "
        "launch_persistent_context — the README is misleading"
    )


def test_bug11_readme_does_not_mention_debug_port():
    from pathlib import Path

    readme_path = Path(__file__).parent.parent / "README.md"
    readme = readme_path.read_text()

    assert (
        "remote-debugging-port" not in readme
        and "--remote-debugging-port" not in readme
    ), (
        "Bug11: README mentions --remote-debugging-port=9222 (CDP feature) "
        "but the code uses launch_persistent_context — no debug port is used"
    )


def test_bug11_readme_matches_actual_browser_code():
    from pathlib import Path

    readme_path = Path(__file__).parent.parent / "README.md"
    readme = readme_path.read_text()

    readme_says_persistent = (
        "persistent" in readme.lower() or "launch_persistent" in readme
    )
    readme_says_cdp = "CDP" in readme or "DevTools Protocol" in readme

    assert not readme_says_cdp or readme_says_persistent, (
        "Bug11: README describes CDP/DevTools Protocol but code uses "
        "launch_persistent_context — architecture documentation is wrong"
    )


# ---------------------------------------------------------------------------
# Bug 12: load_dotenv() is called at module level in config.py (line 8).
# This means it runs on ANY import — even during tests. Transitive import
# chain: logging.py → config.py → load_dotenv().
# ---------------------------------------------------------------------------


def test_bug12_load_dotenv_not_called_at_module_level():
    import upwork_mcp.utils.config as config_mod

    source = inspect.getsource(config_mod)
    tree = ast.parse(source)

    module_level_calls = []
    for node in ast.iter_child_nodes(tree):
        if isinstance(node, ast.Expr) and isinstance(node.value, ast.Call):
            call = node.value
            if isinstance(call.func, ast.Name) and call.func.id == "load_dotenv":
                module_level_calls.append(node.lineno)

    assert not module_level_calls, (
        f"Bug12: config.py calls load_dotenv() at module level (line "
        f"{module_level_calls[0]}) — runs on every import including tests. "
        f"Should be inside a function or explicitly triggered."
    )


def test_bug12_load_dotenv_not_in_import_chain():
    import upwork_mcp.utils.logging as logging_mod

    source = inspect.getsource(logging_mod)
    has_config_import = "from .config" in source or "import config" in source

    if has_config_import:
        import upwork_mcp.utils.config as config_mod

        config_source = inspect.getsource(config_mod)
        assert "load_dotenv()" not in config_source.split("\n")[0:15], (
            "Bug12: logging.py imports config.py which calls load_dotenv() "
            "at module level — .env is loaded even in test environments"
        )


def test_bug12_dotenv_import_is_lazy():
    import upwork_mcp.utils.config as config_mod

    source = inspect.getsource(config_mod)
    lines = source.split("\n")

    in_function = False
    for line in lines:
        stripped = line.strip()
        if stripped.startswith("def ") or stripped.startswith("async def "):
            in_function = True
        if not in_function and "load_dotenv()" in stripped:
            assert False, (
                "Bug12: load_dotenv() is called at module level in config.py — "
                "transitively loaded via logging.py → config.py, so .env "
                "is loaded even during test imports"
            )
