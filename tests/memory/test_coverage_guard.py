"""plan/42：多事实覆盖补卡守卫与关系型词表单测。"""

from __future__ import annotations

from gpt_researcher.memory.episodic_memory import (
    _coverage_selected_allowed,
    _looks_relationship,
)


def test_rejected_card_not_reintroduced_by_coverage():
    allowed, blocked = _coverage_selected_allowed(
        ["a", "b", "c"], judged_ids={"a", "b"}, approved_set={"a"},
    )
    assert allowed == ["a", "c"]
    assert blocked == ["b"]


def test_unjudged_cards_still_allowed():
    allowed, blocked = _coverage_selected_allowed(
        ["x", "y"], judged_ids={"a"}, approved_set=set(),
    )
    assert allowed == ["x", "y"]
    assert blocked == []


def test_all_selected_rejected_yields_empty():
    allowed, blocked = _coverage_selected_allowed(
        ["a"], judged_ids={"a"}, approved_set=set(),
    )
    assert allowed == []
    assert blocked == ["a"]


def test_approved_card_passes():
    allowed, blocked = _coverage_selected_allowed(
        ["a"], judged_ids={"a"}, approved_set={"a"},
    )
    assert allowed == ["a"]
    assert blocked == []


def test_relationship_pattern_covers_gen():
    assert _looks_relationship(
        "数字欧元如果2029年发行，跟香港持牌法币稳定币在跨境零售支付上会是什么关系？"
    )


def test_relationship_pattern_plain_fact_query_is_false():
    assert not _looks_relationship("2025年诺贝尔物理学奖的三位得主是谁？")
