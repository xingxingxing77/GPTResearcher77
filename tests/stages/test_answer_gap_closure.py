"""计划 117 任务 2：答案缺口分类函数。"""

from __future__ import annotations

import pytest

from gpt_researcher.context.context_model import FacetStatus, SubQueryStatus
from gpt_researcher.context.research_context import ResearchContext
from gpt_researcher.stages.answer_gap_closure import (
    KIND_RESEARCH_THEN_REWRITE,
    KIND_REWRITE_ONLY,
    KIND_SKIP,
    plan_closure,
)
from gpt_researcher.stages.report_writer import _no_source_refusal


def _make_ctx(facets, sub_queries=None, *, source="llm", measured=True, query="测试任务"):
    ctx = ResearchContext()
    ctx.state.core_query = query
    ctx.state.facets = list(facets)
    ctx.state.sub_queries = list(sub_queries or [])
    ctx.record_answer_coverage_meta(
        source=source,
        measured=measured,
        seconds=0.1,
        error="",
        retry={},
    )
    return ctx


def _facet(fid, *, answer="missing", evidence="missing", covered_by=None, text=None):
    return FacetStatus(
        facet_id=fid,
        text=text or f"方面{fid}是什么？",
        answer_status=answer,
        evidence_status=evidence,
        covered_by=list(covered_by or []),
    )


def _sub(qid, zero_reason="", text=None):
    return SubQueryStatus(
        query_id=qid,
        text=text or f"查询{qid}",
        status="done",
        zero_reason=zero_reason,
    )


def test_switch_off_not_triggered():
    ctx = _make_ctx([_facet(1, evidence="covered")])
    decision = plan_closure(ctx, report="报告", enabled=False)
    assert not decision.triggered and decision.reason == "off"


def test_answer_coverage_not_measured():
    ctx = _make_ctx([_facet(1, evidence="covered")], source="fallback", measured=False)
    decision = plan_closure(ctx, report="报告", enabled=True)
    assert not decision.triggered and decision.reason == "not_measured"


def test_no_missing_facets():
    ctx = _make_ctx([_facet(1, answer="answered", evidence="covered")])
    decision = plan_closure(ctx, report="报告", enabled=True)
    assert not decision.triggered and decision.reason == "no_missing"


def test_refusal_report_not_triggered():
    ctx = _make_ctx([_facet(1, evidence="covered")], query="测试任务")
    decision = plan_closure(ctx, report=_no_source_refusal("测试任务"), enabled=True)
    assert not decision.triggered and decision.reason == "refusal"


def test_missing_facet_with_evidence_is_rewrite_only():
    ctx = _make_ctx([_facet(1, evidence="covered")])
    decision = plan_closure(ctx, report="报告", enabled=True)
    assert decision.triggered and decision.reason == "ok"
    assert decision.kinds[KIND_REWRITE_ONLY] == [1]
    assert decision.kinds[KIND_RESEARCH_THEN_REWRITE] == []
    assert decision.kinds[KIND_SKIP] == []


def test_missing_facet_with_retrieval_error_goes_research_then_rewrite():
    ctx = _make_ctx(
        [_facet(1, evidence="missing", covered_by=[1])],
        [_sub(1, "retrieval_error")],
    )
    decision = plan_closure(ctx, report="报告", enabled=True)
    assert decision.kinds[KIND_RESEARCH_THEN_REWRITE] == [1]
    assert decision.kinds[KIND_SKIP] == []
    assert decision.triggered


def test_no_evidence_and_weak_evidence_go_skip():
    ctx = _make_ctx(
        [
            _facet(1, evidence="missing", covered_by=[1]),
            _facet(2, evidence="missing", covered_by=[2]),
        ],
        [_sub(1, "no_evidence"), _sub(2, "weak_evidence")],
    )
    decision = plan_closure(ctx, report="报告", enabled=True)
    assert decision.kinds[KIND_SKIP] == [1, 2]
    assert decision.kinds[KIND_RESEARCH_THEN_REWRITE] == []
    assert not decision.triggered


def test_mixed_no_evidence_and_processing_error_goes_research():
    ctx = _make_ctx(
        [_facet(1, evidence="missing", covered_by=[1, 2])],
        [_sub(1, "no_evidence"), _sub(2, "processing_error")],
    )
    decision = plan_closure(ctx, report="报告", enabled=True)
    assert decision.kinds[KIND_RESEARCH_THEN_REWRITE] == [1]


def test_research_candidates_capped_at_three_and_ids_recorded():
    facets = [_facet(i, evidence="missing", covered_by=[i]) for i in range(1, 6)]
    subs = [_sub(i, "retrieval_error") for i in range(1, 6)]
    ctx = _make_ctx(facets, subs)
    decision = plan_closure(ctx, report="报告", enabled=True)
    assert decision.kinds[KIND_RESEARCH_THEN_REWRITE] == [1, 2, 3]
    assert decision.kinds[KIND_SKIP] == [4, 5]
    assert decision.capped_facet_ids == [4, 5]
    assert decision.reason == "too_many"


def test_rewrite_targets_only_with_evidence_and_research_candidates():
    ctx = _make_ctx(
        [
            _facet(1, evidence="covered"),
            _facet(2, evidence="missing", covered_by=[2]),
            _facet(3, evidence="missing", covered_by=[3]),
        ],
        [_sub(2, "retrieval_error"), _sub(3, "no_evidence")],
    )
    decision = plan_closure(ctx, report="报告", enabled=True)
    assert decision.kinds[KIND_REWRITE_ONLY] == [1]
    assert decision.kinds[KIND_RESEARCH_THEN_REWRITE] == [2]
    assert decision.kinds[KIND_SKIP] == [3]


@pytest.mark.parametrize(
    "facet_text",
    [
        "这个方案的成本是多少？",
        "请谈谈未来的发展方向。",
        "How does this method compare with alternatives?",
        "甲公司和乙公司的交付条款有什么区别？",
    ],
)
def test_classification_is_text_shape_independent(facet_text):
    ctx = _make_ctx(
        [_facet(1, evidence="missing", covered_by=[1], text=facet_text)],
        [_sub(1, "retrieval_error")],
    )
    decision = plan_closure(ctx, report="报告", enabled=True)
    assert decision.kinds[KIND_RESEARCH_THEN_REWRITE] == [1]
