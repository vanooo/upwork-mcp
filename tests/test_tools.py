"""Tests for MCP tool parameter models."""

import pytest
from pydantic import ValidationError


# ============================================================================
# Job Tools
# ============================================================================


def test_job_search_params_defaults():
    """Test JobSearchParams default values."""
    from upwork_mcp.tools.jobs import JobSearchParams

    params = JobSearchParams(query="python developer")
    assert params.query == "python developer"
    assert params.limit == 10
    assert params.experience_level is None
    assert params.job_type is None


def test_job_search_params_with_options():
    """Test JobSearchParams with optional fields."""
    from upwork_mcp.tools.jobs import JobSearchParams

    params = JobSearchParams(
        query="python",
        experience_level="expert",
        job_type="hourly",
        limit=5,
    )
    assert params.experience_level == "expert"
    assert params.job_type == "hourly"
    assert params.limit == 5


def test_job_search_params_invalid_limit():
    """Test JobSearchParams rejects invalid limit."""
    from upwork_mcp.tools.jobs import JobSearchParams

    with pytest.raises(ValidationError):
        JobSearchParams(query="test", limit=100)

    with pytest.raises(ValidationError):
        JobSearchParams(query="test", limit=0)


def test_job_details_params():
    """Test JobDetailsParams validation."""
    from upwork_mcp.tools.jobs import JobDetailsParams

    params = JobDetailsParams(job_url="https://www.upwork.com/jobs/~01234567890")
    assert "upwork.com" in params.job_url

    params = JobDetailsParams(job_url="~01234567890")
    assert params.job_url == "~01234567890"


# ============================================================================
# Proposal Tools
# ============================================================================


def test_proposals_params_defaults():
    """Test ProposalsParams default values."""
    from upwork_mcp.tools.proposals import ProposalsParams

    params = ProposalsParams()
    assert params.status == "active"
    assert params.limit == 20


def test_proposals_params_with_options():
    """Test ProposalsParams with custom values."""
    from upwork_mcp.tools.proposals import ProposalsParams

    params = ProposalsParams(status="archived", limit=10)
    assert params.status == "archived"
    assert params.limit == 10


def test_submit_proposal_params():
    """Test SubmitProposalParams validation."""
    from upwork_mcp.tools.proposals import SubmitProposalParams

    params = SubmitProposalParams(
        job_url="https://www.upwork.com/jobs/~01234",
        cover_letter="I am a great fit for this job.",
    )
    assert params.rate is None
    assert params.bid is None

    params = SubmitProposalParams(
        job_url="https://www.upwork.com/jobs/~01234",
        cover_letter="Cover letter text",
        rate=50.0,
    )
    assert params.rate == 50.0


# ============================================================================
# Message Tools
# ============================================================================


def test_messages_params_defaults():
    """Test MessagesParams default values."""
    from upwork_mcp.tools.messages import MessagesParams

    params = MessagesParams()
    assert params.unread_only is False
    assert params.limit == 20
    assert params.room_id is None


def test_messages_params_with_options():
    """Test MessagesParams with custom values."""
    from upwork_mcp.tools.messages import MessagesParams

    params = MessagesParams(unread_only=True, limit=5)
    assert params.unread_only is True
    assert params.limit == 5


def test_send_message_params():
    """Test SendMessageParams validation."""
    from upwork_mcp.tools.messages import SendMessageParams

    params = SendMessageParams(room_id="room_abc123", message="Hello!")
    assert params.room_id == "room_abc123"
    assert params.message == "Hello!"


# ============================================================================
# Contract Tools
# ============================================================================


def test_contracts_params_defaults():
    """Test ContractsParams default values."""
    from upwork_mcp.tools.contracts import ContractsParams

    params = ContractsParams()
    assert params.status == "active"
    assert params.limit == 20


def test_contracts_params_with_options():
    """Test ContractsParams with custom values."""
    from upwork_mcp.tools.contracts import ContractsParams

    params = ContractsParams(status="ended", limit=5)
    assert params.status == "ended"
    assert params.limit == 5


def test_add_manual_time_params_required_fields():
    """Test AddManualTimeParams requires contract_id, start_time, end_time, memo."""
    from upwork_mcp.tools.contracts import AddManualTimeParams

    params = AddManualTimeParams(
        contract_id="40675862",
        start_time="8:00 PM",
        end_time="9:00 PM",
        memo="backend development",
    )
    assert params.contract_id == "40675862"
    assert params.start_time == "8:00 PM"
    assert params.end_time == "9:00 PM"
    assert params.memo == "backend development"
    assert params.date is None
    assert params.timezone is None


def test_add_manual_time_params_all_fields():
    """Test AddManualTimeParams with all optional fields."""
    from upwork_mcp.tools.contracts import AddManualTimeParams

    params = AddManualTimeParams(
        contract_id="12345",
        start_time="9:00 AM",
        end_time="12:00 PM",
        memo="API integration work",
        date="2026-04-08",
        timezone="Podgorica",
    )
    assert params.date == "2026-04-08"
    assert params.timezone == "Podgorica"


def test_add_manual_time_params_with_url():
    """Test AddManualTimeParams accepts workroom URL as contract_id."""
    from upwork_mcp.tools.contracts import AddManualTimeParams

    params = AddManualTimeParams(
        contract_id="https://www.upwork.com/nx/wm/workroom/40675862/overview",
        start_time="2:00 PM",
        end_time="4:00 PM",
        memo="infrastructure setup",
    )
    assert "workroom" in params.contract_id


def test_add_manual_time_params_missing_memo():
    """Test AddManualTimeParams requires memo."""
    from upwork_mcp.tools.contracts import AddManualTimeParams

    with pytest.raises(ValidationError):
        AddManualTimeParams(
            contract_id="40675862",
            start_time="8:00 PM",
            end_time="9:00 PM",
        )
