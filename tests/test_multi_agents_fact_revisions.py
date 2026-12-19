import pytest

from multi_agents.agents import fact_review as mod


def test_accept_none_notes():
    assert mod.route_fact_check({"fact_check_notes": None}) == "accept"


def test_revise_until_limit():
    assert mod.route_fact_check(
        {"fact_check_notes": "fix X", "fact_check_revision_count": 1},
        max_fact_check_revisions=2,
    ) == "revise"


def test_raises_at_limit():
    with pytest.raises(mod.MaxFactCheckRevisionsExceededError):
        mod.route_fact_check(
            {"fact_check_notes": "still bad", "fact_check_revision_count": 2},
            max_fact_check_revisions=2,
        )
