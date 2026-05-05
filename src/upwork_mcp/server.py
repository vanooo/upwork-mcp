"""Upwork MCP Server - Main entry point."""

import argparse
import asyncio
from typing import Annotated
from mcp.server.fastmcp import FastMCP
from pydantic import Field

from .browser.client import get_browser, close_browser, UpworkBrowser
from .browser.auth import login_interactive, check_session, logout
from .tools.jobs import (
    JobSearchParams,
    JobDetailsParams,
    search_jobs,
    get_job_details,
    save_search,
    list_saved_searches,
)
from .tools.profile import (
    get_my_profile,
    get_connects_balance,
    get_profile_stats,
    update_profile_overview,
    update_profile_title,
    update_profile_skills,
    update_hourly_rate,
    add_portfolio_item,
    list_specialty_profiles,
    update_specialty_profile,
)
from .tools.proposals import (
    ProposalsParams,
    SubmitProposalParams,
    get_proposals,
    get_proposal_details,
    submit_proposal,
    withdraw_proposal,
)
from .tools.messages import (
    MessagesParams,
    SendMessageParams,
    get_messages,
    get_conversation_messages,
    send_message,
    get_unread_count,
)
from .tools.contracts import (
    ContractsParams,
    get_contracts,
    get_contract_details,
    get_work_diary,
)
from .tools.invitations import (
    DeclineInvitationParams,
    decline_invitation,
    get_invitations,
)

# Initialize FastMCP server
mcp = FastMCP(
    name="upwork-mcp",
    instructions="Upwork MCP Server - Search jobs, manage proposals, messages, and contracts via browser automation",
)


# ============================================================================
# Job Tools
# ============================================================================


@mcp.tool()
async def upwork_search_jobs(
    query: Annotated[str, Field(description="Search keywords")],
    category: Annotated[str | None, Field(description="Job category filter")] = None,
    budget_min: Annotated[int | None, Field(description="Minimum budget in USD")] = None,
    budget_max: Annotated[int | None, Field(description="Maximum budget in USD")] = None,
    experience_level: Annotated[
        str | None, Field(description="Experience level: entry, intermediate, or expert")
    ] = None,
    job_type: Annotated[str | None, Field(description="Job type: hourly or fixed")] = None,
    limit: Annotated[int, Field(description="Maximum number of results", ge=1, le=50)] = 20,
) -> list[dict]:
    """Search for jobs on Upwork matching the specified criteria.

    Returns a list of job summaries with title, budget, client info, and URL.
    """
    params = JobSearchParams(
        query=query,
        category=category,
        budget_min=budget_min,
        budget_max=budget_max,
        experience_level=experience_level,
        job_type=job_type,
        limit=limit,
    )
    return await search_jobs(params)


@mcp.tool()
async def upwork_get_job_details(
    job_url: Annotated[str, Field(description="Full Upwork job URL or job ID")]
) -> dict:
    """Get detailed information about a specific Upwork job posting.

    Returns comprehensive job details including description, client history,
    skills required, and application requirements.
    """
    params = JobDetailsParams(job_url=job_url)
    return await get_job_details(params)


@mcp.tool()
async def upwork_save_search(
    query_params: Annotated[
        dict,
        Field(
            description=(
                "Search dict mirroring JobSearchParams: {query, category, budget_min,"
                " budget_max, experience_level, job_type}"
            ),
        ),
    ],
    name: Annotated[str, Field(description="Human-readable name for the saved search")],
    confirm_send: Annotated[
        bool,
        Field(description="Must be True to actually save; False returns a dry-run preview"),
    ] = False,
) -> dict:
    """Persist a saved search/alert under the freelancer account.

    Returns a preview when confirm_send=False; saves and returns status when True.
    """
    return await save_search(query_params, name, confirm_send)


@mcp.tool()
async def upwork_list_saved_searches() -> list[dict]:
    """List the freelancer's saved searches.

    Read-only.
    """
    return await list_saved_searches()


# ============================================================================
# Invitations
# ============================================================================


@mcp.tool()
async def upwork_get_invitations(
    limit: Annotated[int, Field(description="Maximum invitations", ge=1, le=100)] = 20,
) -> list[dict]:
    """List interview/job invitations from clients.

    Read-only.
    """
    return await get_invitations(limit=limit)


@mcp.tool()
async def upwork_decline_invitation(
    invitation_id: Annotated[
        str, Field(description="Invitation id from upwork_get_invitations")
    ],
    reason: Annotated[str, Field(description="Plain-text reason shown to the client")],
    confirm_send: Annotated[
        bool,
        Field(description="Must be True to actually decline; False returns a dry-run preview"),
    ] = False,
) -> dict:
    """Decline a single invitation with a stated reason.

    Returns a preview when confirm_send=False; declines and returns status when True.
    """
    params = DeclineInvitationParams(
        invitation_id=invitation_id, reason=reason, confirm_send=confirm_send
    )
    return await decline_invitation(params)


# ============================================================================
# Profile Tools
# ============================================================================


@mcp.tool()
async def upwork_get_my_profile() -> dict:
    """Get your Upwork freelancer profile information.

    Returns profile data including name, title, hourly rate, JSS score,
    availability status, and skill tags.
    """
    return await get_my_profile()


@mcp.tool()
async def upwork_get_connects_balance() -> dict:
    """Get current Upwork Connects balance.

    Returns the number of available connects.
    """
    return await get_connects_balance()


@mcp.tool()
async def upwork_get_profile_stats() -> dict:
    """Get profile statistics including earnings and work history.

    Returns stats like total earnings, hours worked, jobs completed.
    """
    return await get_profile_stats()


# ============================================================================
# Profile write tools (each requires confirm_send=True for the actual write)
# ============================================================================


@mcp.tool()
async def upwork_update_profile_overview(
    text: Annotated[str, Field(description="Full overview body to install")],
    confirm_send: Annotated[
        bool,
        Field(description="Must be True to actually save; False returns a dry-run preview"),
    ] = False,
) -> dict:
    """Replace the freelancer profile overview text.

    Returns a preview when confirm_send=False; saves and returns status when True.
    """
    return await update_profile_overview(text, confirm_send)


@mcp.tool()
async def upwork_update_profile_title(
    text: Annotated[str, Field(description="New one-line profile title")],
    confirm_send: Annotated[
        bool,
        Field(description="Must be True to actually save; False returns a dry-run preview"),
    ] = False,
) -> dict:
    """Replace the freelancer profile title (headline).

    Returns a preview when confirm_send=False; saves and returns status when True.
    """
    return await update_profile_title(text, confirm_send)


@mcp.tool()
async def upwork_update_profile_skills(
    skills_list: Annotated[
        list[str], Field(description="Full target list of skill labels (replaces existing chips)")
    ],
    confirm_send: Annotated[
        bool,
        Field(description="Must be True to actually save; False returns a dry-run preview"),
    ] = False,
) -> dict:
    """Replace the freelancer profile skill tags.

    Returns a preview when confirm_send=False; saves and returns status when True.
    """
    return await update_profile_skills(skills_list, confirm_send)


@mcp.tool()
async def upwork_update_hourly_rate(
    rate: Annotated[float, Field(description="Hourly rate in USD; non-negative", ge=0)],
    confirm_send: Annotated[
        bool,
        Field(description="Must be True to actually save; False returns a dry-run preview"),
    ] = False,
) -> dict:
    """Update the published hourly rate (USD).

    Returns a preview when confirm_send=False; saves and returns status when True.
    """
    return await update_hourly_rate(rate, confirm_send)


@mcp.tool()
async def upwork_add_portfolio_item(
    title: Annotated[str, Field(description="Portfolio item title")],
    url: Annotated[str, Field(description="Public-facing project URL (http or https)")],
    description: Annotated[str, Field(description="Plain-text description")] = "",
    confirm_send: Annotated[
        bool,
        Field(description="Must be True to actually save; False returns a dry-run preview"),
    ] = False,
) -> dict:
    """Add a portfolio entry to the freelancer profile.

    Returns a preview when confirm_send=False; saves and returns status when True.
    """
    return await add_portfolio_item(title, url, description, confirm_send)


@mcp.tool()
async def upwork_list_specialty_profiles() -> list[dict]:
    """List the freelancer's specialty (sub) profiles.

    Read-only. Returns one entry per specialty card with id and title.
    """
    return await list_specialty_profiles()


@mcp.tool()
async def upwork_update_specialty_profile(
    specialty_id: Annotated[
        str, Field(description="Specialty card id from upwork_list_specialty_profiles")
    ],
    fields: Annotated[
        dict,
        Field(
            description=(
                "Mapping of {title|overview|rate|skills} to new values; only provided keys are written"
            ),
        ),
    ],
    confirm_send: Annotated[
        bool,
        Field(description="Must be True to actually save; False returns a dry-run preview"),
    ] = False,
) -> dict:
    """Apply field-level edits to one specialty profile.

    Returns a preview when confirm_send=False; saves and returns status when True.
    """
    return await update_specialty_profile(specialty_id, fields, confirm_send)


# ============================================================================
# Proposal Tools
# ============================================================================


@mcp.tool()
async def upwork_get_proposals(
    status: Annotated[
        str, Field(description="Filter by status: active, submitted, archived, or all")
    ] = "active",
    limit: Annotated[int, Field(description="Maximum number of results", ge=1, le=50)] = 20,
) -> list[dict]:
    """Get your submitted proposals on Upwork.

    Returns a list of proposals with job title, status, bid amount, and dates.
    """
    params = ProposalsParams(status=status, limit=limit)
    return await get_proposals(params)


@mcp.tool()
async def upwork_get_proposal_details(
    proposal_url: Annotated[str, Field(description="URL to the proposal")]
) -> dict:
    """Get detailed information about a specific proposal.

    Returns details including cover letter, bid, and any messages.
    """
    return await get_proposal_details(proposal_url)


@mcp.tool()
async def upwork_submit_proposal(
    job_url: Annotated[str, Field(description="Full Upwork job URL")],
    cover_letter: Annotated[str, Field(description="Cover letter content")],
    rate: Annotated[float | None, Field(description="Proposed hourly rate (for hourly jobs)")] = None,
    bid: Annotated[float | None, Field(description="Bid amount (for fixed-price jobs)")] = None,
    answers: Annotated[list[str] | None, Field(description="Answers to screening questions")] = None,
) -> dict:
    """Submit a proposal to an Upwork job.

    IMPORTANT: This is a sensitive action that will spend Connects.
    Make sure the cover letter and rate/bid are correct before submitting.

    Returns submission status and connects used.
    """
    params = SubmitProposalParams(
        job_url=job_url,
        cover_letter=cover_letter,
        rate=rate,
        bid=bid,
        answers=answers,
    )
    return await submit_proposal(params)


@mcp.tool()
async def upwork_withdraw_proposal(
    proposal_url: Annotated[str, Field(description="URL to the proposal to withdraw")]
) -> dict:
    """Withdraw a submitted proposal.

    Returns withdrawal status.
    """
    return await withdraw_proposal(proposal_url)


# ============================================================================
# Message Tools
# ============================================================================


@mcp.tool()
async def upwork_get_messages(
    room_id: Annotated[str | None, Field(description="Specific chat room ID or URL")] = None,
    unread_only: Annotated[bool, Field(description="Only show unread messages")] = False,
    limit: Annotated[int, Field(description="Maximum conversations to return", ge=1, le=50)] = 20,
) -> list[dict]:
    """Get messages from Upwork inbox.

    Returns a list of conversations with last message, sender info, and unread status.
    """
    params = MessagesParams(room_id=room_id, unread_only=unread_only, limit=limit)
    return await get_messages(params)


@mcp.tool()
async def upwork_get_conversation(
    room_id: Annotated[str, Field(description="Chat room ID or URL")],
    limit: Annotated[int, Field(description="Maximum messages to return", ge=1, le=100)] = 50,
) -> dict:
    """Get all messages in a specific conversation.

    Returns conversation details with full message history.
    """
    return await get_conversation_messages(room_id, limit)


@mcp.tool()
async def upwork_send_message(
    room_id: Annotated[str, Field(description="Chat room ID or URL")],
    message: Annotated[str, Field(description="Message content to send")],
) -> dict:
    """Send a message in an Upwork conversation.

    Returns send status.
    """
    params = SendMessageParams(room_id=room_id, message=message)
    return await send_message(params)


@mcp.tool()
async def upwork_get_unread_count() -> dict:
    """Get count of unread messages.

    Returns total unread message count.
    """
    return await get_unread_count()


# ============================================================================
# Contract Tools
# ============================================================================


@mcp.tool()
async def upwork_get_contracts(
    status: Annotated[str, Field(description="Filter by status: active, ended, or all")] = "active",
    limit: Annotated[int, Field(description="Maximum number of results", ge=1, le=50)] = 20,
) -> list[dict]:
    """Get your Upwork contracts.

    Returns a list of contracts with client name, job title, status, and earnings.
    """
    params = ContractsParams(status=status, limit=limit)
    return await get_contracts(params)


@mcp.tool()
async def upwork_get_contract_details(
    contract_url: Annotated[str, Field(description="URL to the contract")]
) -> dict:
    """Get detailed information about a specific contract.

    Returns full contract details including milestones, hours logged, and feedback.
    """
    return await get_contract_details(contract_url)


@mcp.tool()
async def upwork_get_work_diary(
    contract_url: Annotated[str, Field(description="URL to the contract")],
    week_offset: Annotated[int, Field(description="0 for current week, 1 for last week, etc.")] = 0,
) -> dict:
    """Get work diary entries for a contract.

    Returns work diary with daily hours and earnings.
    """
    return await get_work_diary(contract_url, week_offset)


# ============================================================================
# Session Tools
# ============================================================================


@mcp.tool()
async def upwork_check_session() -> dict:
    """Check if the current Upwork session is valid.

    Returns session status and whether re-login is needed.
    """
    browser = get_browser()
    try:
        await browser.start()
        logged_in = await browser.is_logged_in()
        return {
            "logged_in": logged_in,
            "message": "Session is valid" if logged_in else "Session expired. Run 'uvx upwork-mcp --login' to authenticate.",
        }
    except Exception as e:
        return {"logged_in": False, "error": str(e)}


@mcp.tool()
async def upwork_close_session() -> dict:
    """Close browser session and cleanup resources.

    Call this when you're done using Upwork tools to free up resources.
    """
    await close_browser()
    return {"status": "closed", "message": "Browser session closed successfully"}


# ============================================================================
# CLI Entry Point
# ============================================================================


def main():
    """Main entry point for CLI."""
    parser = argparse.ArgumentParser(
        description="Upwork MCP Server - Browser automation for Upwork",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog="""
Examples:
  upwork-mcp --login        Open browser for manual login
  upwork-mcp --check        Check if session is valid
  upwork-mcp --logout       Clear saved session
  upwork-mcp                Start MCP server (default)
        """,
    )

    parser.add_argument(
        "--login",
        action="store_true",
        help="Open browser for manual login to Upwork",
    )
    parser.add_argument(
        "--check",
        action="store_true",
        help="Check if current session is valid",
    )
    parser.add_argument(
        "--logout",
        action="store_true",
        help="Clear saved session",
    )
    parser.add_argument(
        "--no-headless",
        action="store_true",
        help="Show browser window (for debugging)",
    )
    parser.add_argument(
        "--timeout",
        type=int,
        default=30000,
        help="Page timeout in milliseconds (default: 30000)",
    )
    parser.add_argument(
        "--transport",
        choices=["stdio"],
        default="stdio",
        help="MCP transport type (default: stdio)",
    )

    args = parser.parse_args()

    if args.login:
        asyncio.run(login_interactive())
        return

    if args.check:
        async def check():
            result = await check_session()
            if result:
                print("✓ Session is valid")
            else:
                print("✗ Session expired or invalid")
                print("  Run 'uvx upwork-mcp --login' to authenticate")

        asyncio.run(check())
        return

    if args.logout:
        asyncio.run(logout())
        return

    # Initialize browser with settings
    browser = get_browser(
        headless=not args.no_headless,
        timeout=args.timeout,
    )

    # Run MCP server
    mcp.run(transport=args.transport)


if __name__ == "__main__":
    main()
