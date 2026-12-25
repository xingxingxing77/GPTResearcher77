"""计划 108 任务 6：报告正文两次生成都失败时返回固定说明，不返回空报告。"""

from __future__ import annotations

import re

import pytest

from gpt_researcher.actions.report_generation import (
    _generation_failure_notice,
    _is_generation_failure_notice,
    generate_report,
)
from gpt_researcher.context.context_model import FacetStatus
from gpt_researcher.context.research_context import ResearchContext
from gpt_researcher.events import EventBus, EventKind, bind_event_bus, reset_event_bus
from gpt_researcher.stages.report_writer import ReportGenerator, _no_source_refusal
from gpt_researcher.tools import model_gateway
from gpt_researcher.utils.enum import Tone


class _Cfg:
    smart_llm_model = "test-model"
    smart_llm_provider = "openai"
    smart_token_limit = 65536
    fast_llm_model = "test-fast"
    fast_llm_provider = "openai"
    fast_token_limit = 65536
    llm_kwargs = {}
    report_format = "APA"
    total_words = 800
    language = "chinese"
    agent_role = ""
    temperature = 0.4
    max_context_tokens = 0
    working_memory_ledger = True
    working_memory_plan_coverage = True
    working_memory_answer_coverage = True
    working_memory_declaration_gate = False


class _EmptyProvider:
    last_response_metadata = {}
    last_usage_metadata = {}

    def __init__(self):
        self.calls = 0

    async def get_chat_response(self, messages, stream, websocket=None, **kwargs):
        self.calls += 1
        return ""


class _ListSink:
    name = "list"

    def __init__(self, events):
        self.events = events

    def emit(self, event):
        self.events.append(event)

    def flush(self):
        pass


async def _no_sleep(*args, **kwargs):
    return None


def _install_empty_provider(monkeypatch):
    provider = _EmptyProvider()
    monkeypatch.setattr(
        model_gateway, "get_llm", lambda name, **kwargs: provider
    )
    monkeypatch.setattr(model_gateway, "_sleep", _no_sleep)
    return provider


@pytest.mark.asyncio
async def test_double_failure_returns_notice_without_citations(monkeypatch):
    provider = _install_empty_provider(monkeypatch)
    events = []
    bus = EventBus()
    bus.attach(_ListSink(events))
    token = bind_event_bus(bus)
    try:
        report = await generate_report(
            query="Q",
            context="来源：https://src.example/\n标题：来源一\n内容：正文\n",
            agent_role_prompt="角色",
            report_type="research_report",
            tone=Tone.Objective,
            report_source="web",
            websocket=None,
            cfg=_Cfg(),
        )
    finally:
        reset_event_bus(token)

    assert provider.calls == 20  # 正文两次尝试，每次最多 10 次
    assert report == _generation_failure_notice("Q", 1)
    assert not re.search(r"\[\d+\]", report)
    assert "References" not in report
    assert any(
        e.kind == EventKind.WARNING and e.step == "report_generation_failed"
        for e in events
    )


class _Researcher:
    query = "Q"
    role = "分析员"
    report_type = "research_report"
    report_source = "web"
    tone = Tone.Objective
    websocket = None
    headers = {}
    verbose = False
    kwargs = {}
    subtopics = []
    parent_query = ""
    context = ["来源：https://src.example/\n标题：来源一\n内容：正文\n"]

    def __init__(self):
        self.cfg = _Cfg()
        self.research_context = ResearchContext(core_query="Q")
        self.research_context.set_facets(
            [
                FacetStatus(
                    facet_id=1,
                    text="方面甲",
                    covered_by=[],
                    status="uncovered",
                    reason="no_candidate",
                )
            ]
        )

    def get_research_images(self):
        return []

    def add_costs(self, *args, **kwargs):
        return None


@pytest.mark.asyncio
async def test_write_report_skips_declaration_and_answer_coverage_for_notice(monkeypatch):
    provider = _install_empty_provider(monkeypatch)
    events = []
    bus = EventBus()
    bus.attach(_ListSink(events))
    token = bind_event_bus(bus)
    researcher = _Researcher()
    try:
        report = await ReportGenerator(researcher).write_report()
    finally:
        reset_event_bus(token)

    notice = _generation_failure_notice("Q", 1)
    assert report == notice
    assert "未覆盖/未完成方面" not in report
    assert not re.search(r"\[\d+\]", report)
    assert provider.calls == 20
    assert researcher.research_context.state.answer_coverage_source == "skipped"
    assert any(
        e.kind == EventKind.WARNING and e.step == "report_generation_failed"
        for e in events
    )


def test_notice_detection_only_matches_fixed_notice():
    notice = _generation_failure_notice("任意问题", 3)
    assert _is_generation_failure_notice(notice)
    assert "3 条来源" in notice
    assert not _is_generation_failure_notice(_no_source_refusal("任意问题"))
    assert not _is_generation_failure_notice("# 正常报告 [1]")
    assert notice != _no_source_refusal("任意问题")
    assert not re.search(r"\[\d+\]", notice)
