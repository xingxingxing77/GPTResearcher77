import importlib.util
from pathlib import Path

import pytest


PLAN_REVIEW_PATH = (
    Path(__file__).resolve().parents[1] /
    "multi_agents" / "agents" / "plan_review.py"
)
spec = importlib.util.spec_from_file_location(
    "plan_review",
    PLAN_REVIEW_PATH,
)
plan_review = importlib.util.module_from_spec(spec)
spec.loader.exec_module(plan_review)


def test_human_feedback_route_accepts_when_no_feedback():
    assert plan_review.route_human_feedback({"human_feedback": None}) == "accept"


def test_human_feedback_route_revises_until_limit():
    assert plan_review.route_human_feedback({
        "human_feedback": "add a section",
        "plan_revision_count": 2,
    }, max_plan_revisions=2) == "revise"


def test_human_feedback_route_raises_after_limit():
    with pytest.raises(plan_review.MaxPlanRevisionsExceededError):
        plan_review.route_human_feedback({
            "human_feedback": "try again",
            "plan_revision_count": 3,
        }, max_plan_revisions=2)


def test_human_feedback_route_can_disable_limit():
    assert plan_review.route_human_feedback({
        "human_feedback": "keep revising",
        "plan_revision_count": 99,
    }, max_plan_revisions=None) == "revise"


def test_is_no_feedback_accepts_common_tokens():
    for text in [
        "no",
        "No.",
        "none",
        "无",
        "无。",
        "没有",
        "无反馈",
        "没有反馈",
        "不需要",
        "不用",
        "否",
        "无需",
    ]:
        assert plan_review.is_no_feedback(text), text


def test_is_no_feedback_rejects_substantive_feedback():
    for text in [
        "not sure",
        "没有问题，但请增加一节",
        "add a section",
        "",
        None,
    ]:
        assert not plan_review.is_no_feedback(text), text
