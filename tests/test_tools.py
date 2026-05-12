"""Tests for MCP tools."""

import pytest
from pydantic import ValidationError


def test_clean_skill_drops_ui_noise():
    from upwork_mcp.tools.jobs import _clean_skill

    assert _clean_skill("Skip skills") is None
    assert _clean_skill("Previous skills. Update list") is None
    assert _clean_skill("Close the tooltip") is None
    assert _clean_skill("Show more") is None
    assert _clean_skill("Show less") is None
    assert _clean_skill("") is None
    assert _clean_skill("a") is None
    assert _clean_skill("X" * 80) is None


def test_clean_skill_keeps_real_skills():
    from upwork_mcp.tools.jobs import _clean_skill

    assert _clean_skill("Golang") == "Golang"
    assert _clean_skill("  Python  ") == "Python"
    assert _clean_skill("Model Context Protocol") == "Model Context Protocol"


def test_dedupe_preserve_order():
    from upwork_mcp.tools.jobs import _dedupe_preserve_order

    out = _dedupe_preserve_order(["Go", "Python", "Go", "AWS"])
    assert out == ["Go", "Python", "AWS"]


def test_looks_like_settings_page():
    from upwork_mcp.tools.profile import _looks_like_settings_page

    assert _looks_like_settings_page("Settings", None) is True
    assert _looks_like_settings_page("settings", None) is True
    assert _looks_like_settings_page(None, "Profile") is True
    assert _looks_like_settings_page("Jason Lian", "Senior Backend Engineer") is False
    assert _looks_like_settings_page(None, None) is False


def test_extract_profile_from_next_data_basic():
    from upwork_mcp.tools.profile import _extract_profile_from_next_data

    payload = {
        "props": {
            "pageProps": {
                "freelancer": {
                    "firstName": "Jason",
                    "lastName": "Lian",
                    "title": "Senior Backend Engineer",
                    "description": "Go and Python distributed systems.",
                    "hourlyRate": {"amount": 95, "currency": "USD"},
                    "skills": [
                        "Go",
                        {"name": "Python"},
                        {"preferredLabel": "PostgreSQL"},
                    ],
                    "jobSuccessScore": 100,
                }
            }
        }
    }
    extracted = _extract_profile_from_next_data(payload)
    assert extracted["name"] == "Jason Lian"
    assert extracted["title"] == "Senior Backend Engineer"
    assert extracted["overview"].startswith("Go and Python")
    assert extracted["hourly_rate"] == "95 USD"
    assert extracted["skills"] == ["Go", "Python", "PostgreSQL"]
    assert extracted["job_success_score"] == "100%"


def test_extract_profile_from_next_data_handles_missing_keys():
    from upwork_mcp.tools.profile import _extract_profile_from_next_data

    assert _extract_profile_from_next_data({}) == {}
    assert _extract_profile_from_next_data({"props": {"pageProps": {}}}) == {}


def test_job_search_params_validation():
    """Test JobSearchParams validation."""
    from upwork_mcp.tools.jobs import JobSearchParams

    # Valid params
    params = JobSearchParams(query="python developer")
    assert params.query == "python developer"
    assert params.limit == 20

    # With optional params
    params = JobSearchParams(
        query="python",
        budget_min=100,
        experience_level="expert",
        limit=10,
    )
    assert params.budget_min == 100
    assert params.experience_level == "expert"
    assert params.limit == 10

    # Invalid limit
    with pytest.raises(ValidationError):
        JobSearchParams(query="test", limit=100)


def test_job_details_params_validation():
    """Test JobDetailsParams validation."""
    from upwork_mcp.tools.jobs import JobDetailsParams

    # Valid URL
    params = JobDetailsParams(job_url="https://www.upwork.com/jobs/~01234567890")
    assert "upwork.com" in params.job_url

    # Job ID only
    params = JobDetailsParams(job_url="~01234567890")
    assert params.job_url == "~01234567890"


def test_proposals_params_validation():
    """Test ProposalsParams validation."""
    from upwork_mcp.tools.proposals import ProposalsParams

    params = ProposalsParams()
    assert params.status == "active"
    assert params.limit == 20

    params = ProposalsParams(status="archived", limit=10)
    assert params.status == "archived"


def test_messages_params_validation():
    """Test MessagesParams validation."""
    from upwork_mcp.tools.messages import MessagesParams

    params = MessagesParams()
    assert params.unread_only is False
    assert params.limit == 20

    params = MessagesParams(unread_only=True)
    assert params.unread_only is True


def test_contracts_params_validation():
    """Test ContractsParams validation."""
    from upwork_mcp.tools.contracts import ContractsParams

    params = ContractsParams()
    assert params.status == "active"

    params = ContractsParams(status="ended")
    assert params.status == "ended"
