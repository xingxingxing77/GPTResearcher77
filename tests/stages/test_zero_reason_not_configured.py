"""计划 110 任务 5：all_not_configured 缺口原因与未配置警告。"""

from __future__ import annotations

from types import SimpleNamespace

from gpt_researcher.context.research_context import ResearchContext
from gpt_researcher.events import EventKind, new_event_bus
from gpt_researcher.stages.research_conductor import (
    ResearchConductor,
    _legacy_retriever_signal,
    _plan_retry_sub_queries,
    _plan_variant_retries,
)
from gpt_researcher.tools.contract import ToolStatus


def test_all_not_configured_is_not_retried():
    rc = ResearchContext()
    rc.begin_sub_query("甲")
    entry = rc.finish_sub_query(
        "甲",
        "done",
        retrieval_errors=[],
        retriever_error_signal=False,
        all_not_configured=True,
    )
    assert entry.zero_reason == "not_configured"
    assert _plan_retry_sub_queries(["甲"], {"甲": entry}) == []
    assert _plan_variant_retries(["甲"], {"甲": entry}, "原问题") == []


def test_hard_failure_wins_over_not_configured():
    rc = ResearchContext()
    rc.begin_sub_query("乙")
    entry = rc.finish_sub_query(
        "乙",
        "done",
        retrieval_errors=["HTTP500"],
        retriever_error_signal=True,
        all_not_configured=True,
    )
    assert entry.zero_reason == "retrieval_error"


def test_not_configured_after_confirmed_empty():
    rc = ResearchContext()
    rc.begin_sub_query("丙")
    entry = rc.finish_sub_query(
        "丙",
        "done",
        retrieval_errors=[],
        retriever_error_signal=True,
        all_not_configured=True,
    )
    assert entry.zero_reason == "no_evidence"


def test_legacy_rollback_signal_only_counts_pre_plan110_opt_in():
    class _Migrated:
        error_signal = True
        legacy_error_signal = False

    class _OldOptIn:
        error_signal = True

    class _CustomLike:
        error_signal = True
        legacy_error_signal = True

    assert _legacy_retriever_signal(_Migrated) is False
    assert _legacy_retriever_signal(_OldOptIn) is True
    assert _legacy_retriever_signal(_CustomLike) is True
    from gpt_researcher.retrievers.custom.custom import CustomRetriever
    from gpt_researcher.retrievers.tavily.tavily_search import TavilySearch

    assert _legacy_retriever_signal(CustomRetriever) is True
    assert _legacy_retriever_signal(TavilySearch) is False


class _Sink:
    name = "capture"

    def __init__(self):
        self.events = []

    def emit(self, event):
        self.events.append(event)

    def flush(self):
        pass


def test_warning_once_per_retriever_per_task():
    bus = new_event_bus(task_id="t")
    sink = _Sink()
    bus.attach(sink)
    researcher = SimpleNamespace(events=bus, cfg=SimpleNamespace())
    conductor = ResearchConductor(researcher)
    result = SimpleNamespace(
        status=ToolStatus.NOT_CONFIGURED,
        meta={"config_hint": "TAVILY_API_KEY"},
        error="检索器 tavily 未配置（缺 TAVILY_API_KEY）",
    )
    outcomes = [("tavily", result), ("tavily", result)]
    conductor._warn_retriever_not_configured(outcomes)
    conductor._warn_retriever_not_configured(outcomes)
    warnings = [
        e
        for e in sink.events
        if e.kind is EventKind.WARNING and e.step == "retriever_not_configured"
    ]
    assert len(warnings) == 1
    assert "tavily" in warnings[0].message
    assert "TAVILY_API_KEY" in warnings[0].message
