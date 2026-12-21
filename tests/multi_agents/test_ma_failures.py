"""计划 118 任务 3：七个角色模型调用失败时的行为。"""

from __future__ import annotations

import asyncio
import json

import pytest

from gpt_researcher.events import EventBus
from gpt_researcher.events.bus import bind_event_bus, reset_event_bus
from gpt_researcher.tools.model_gateway import ModelOutcome
from multi_agents.agents import fact_checker as fact_checker_mod
from multi_agents.agents import editor as editor_mod
from multi_agents.agents import orchestrator as orchestrator_mod
from multi_agents.agents import reviewer as reviewer_mod
from multi_agents.agents import reviser as reviser_mod
from multi_agents.agents import visualizer as visualizer_mod
from multi_agents.agents import writer as writer_mod
from multi_agents.agents.editor import EditorAgent, PlanningFailed
from multi_agents.agents.fact_checker import FactCheckerAgent
from multi_agents.agents.fact_review import decide_fact_route
from multi_agents.agents.reviewer import ReviewerAgent
from multi_agents.agents.reviser import ReviserAgent
from multi_agents.agents.visualizer import VisualizerAgent
from multi_agents.agents.writer import WriterAgent, WritingFailed


class _Sink:
    name = "list"

    def __init__(self):
        self.events = []

    def emit(self, event):
        self.events.append(event)

    def flush(self):
        pass


class _WS:
    def __init__(self):
        self.payloads = []

    async def send_json(self, payload):
        self.payloads.append(payload)


def _failed_call(reason="error"):
    async def fake(*args, **kwargs):
        return ModelOutcome(ok=False, reason=reason, error_type="RuntimeError")

    return fake


def _bind():
    bus = EventBus(task_id="failure")
    sink = _Sink()
    bus.attach(sink)
    token = bind_event_bus(bus)
    return bus, sink, token


def _task(**extra):
    task = {
        "query": "测试任务",
        "model": "fake-model",
        "verbose": False,
        "guidelines": ["写作要求一"],
        "follow_guidelines": True,
        "max_sections": 2,
    }
    task.update(extra)
    return task


def test_planner_call_failure_raises_planning_failed(monkeypatch):
    monkeypatch.setattr(editor_mod, "call_model", _failed_call("timeout"))
    with pytest.raises(PlanningFailed) as exc:
        asyncio.run(
            EditorAgent().plan_research(
                {"initial_research": "初研", "task": _task()}
            )
        )
    assert exc.value.reason == "timeout"


def test_reviewer_failure_keeps_draft_and_reports_incomplete(monkeypatch):
    monkeypatch.setattr(reviewer_mod, "call_model", _failed_call())
    bus, sink, token = _bind()
    try:
        state = {
            "task": _task(),
            "draft": {"章节A": "原稿"},
            "review": None,
            "draft_revision_count": 0,
        }
        out = asyncio.run(ReviewerAgent().run(state))
    finally:
        reset_event_bus(token)
    assert out == {"review": None}
    assert not out.get("draft_revision_count")
    assert any("审阅未完成，保留原稿" in e.message for e in sink.events)


def test_reviser_failure_keeps_original_draft(monkeypatch):
    monkeypatch.setattr(reviser_mod, "call_model", _failed_call())
    bus, sink, token = _bind()
    try:
        state = {"task": _task(), "draft": {"章节A": "原稿"}, "review": "意见"}
        out = asyncio.run(ReviserAgent().run(state))
    finally:
        reset_event_bus(token)
    assert out["draft"] == {"章节A": "原稿"}
    assert out["revision_notes"] == "修订未完成：模型没有返回内容，保留原稿"
    assert any("修订未完成" in e.message for e in sink.events)


def test_fact_checker_failure_is_not_reported_as_passed(monkeypatch):
    monkeypatch.setenv("MULTI_AGENTS_STRUCTURED_FACT_CHECK", "true")
    monkeypatch.setattr(fact_checker_mod, "call_model", _failed_call("timeout"))
    bus, sink, token = _bind()
    try:
        state = {"task": _task(), "research_data": {"章节A": "原稿"}}
        out = asyncio.run(FactCheckerAgent().run(state))
    finally:
        reset_event_bus(token)
    assert out["fact_check_summary"] == "check_failed"
    assert out["fact_check_notes"] is None
    assert "fact_check_revision_count" not in out
    assert decide_fact_route({**state, **out}, 3) == "accept"
    assert any("事实核查未完成，按原稿继续" in e.message for e in sink.events)


def test_fact_checker_none_sentinel_success_unchanged(monkeypatch):
    monkeypatch.setenv("MULTI_AGENTS_STRUCTURED_FACT_CHECK", "true")

    async def ok_call(*args, **kwargs):
        return ModelOutcome(ok=True, text="None")

    monkeypatch.setattr(fact_checker_mod, "call_model", ok_call)
    state = {"task": _task(), "research_data": {"章节A": "原稿"}}
    out = asyncio.run(FactCheckerAgent().run(state))
    assert out["fact_check_mode"] == "structured"
    assert out["fact_check_notes"] is None
    assert out["fact_check_summary"] != "check_failed"
    assert decide_fact_route({**state, **out}, 3) == "accept"


def test_visualizer_failure_has_no_diagrams_and_reports_incomplete(monkeypatch):
    monkeypatch.setattr(visualizer_mod, "call_model", _failed_call())
    bus, sink, token = _bind()
    try:
        out = asyncio.run(
            VisualizerAgent().run({"task": _task(), "research_data": {"A": "x"}})
        )
    finally:
        reset_event_bus(token)
    assert out == {"diagrams": []}
    assert any("图表生成未完成" in e.message for e in sink.events)


def test_writer_failure_raises_writing_failed_with_section_count(monkeypatch):
    monkeypatch.setattr(writer_mod, "call_model", _failed_call("invalid"))
    state = {"task": _task(), "title": "标题", "research_data": {"A": "x", "B": "y"}}
    with pytest.raises(WritingFailed) as exc:
        asyncio.run(WriterAgent().run(state))
    assert exc.value.section_count == 2
    assert exc.value.reason == "invalid"


def test_revise_headers_failure_keeps_original_and_warns(monkeypatch):
    monkeypatch.setattr(writer_mod, "call_model", _failed_call())
    bus, sink, token = _bind()
    try:
        headers = {"title": "原标题"}
        out = asyncio.run(WriterAgent().revise_headers(_task(), headers))
    finally:
        reset_event_bus(token)
    assert out == {"headers": {"title": "原标题"}}
    assert any(e.kind == __import__("gpt_researcher.events", fromlist=["EventKind"]).EventKind.WARNING for e in sink.events)


def _run_orchestrator_failure(monkeypatch, exception):
    monkeypatch.chdir(tmp_path := __import__("tempfile").mkdtemp())
    ws = _WS()

    class _Chain:
        async def ainvoke(self, state, config=None):
            raise exception

    class _Team:
        def compile(self):
            return _Chain()

    monkeypatch.setattr(
        orchestrator_mod.ChiefEditorAgent,
        "init_research_team",
        lambda self: _Team(),
    )
    chief = orchestrator_mod.ChiefEditorAgent(
        _task(query="失败的任务"), websocket=ws, stream_output=None
    )
    result = asyncio.run(chief.run_research_task(task_id="fail-1"))
    return result, ws


def test_orchestrator_catches_planning_failed(monkeypatch):
    result, ws = _run_orchestrator_failure(monkeypatch, PlanningFailed("timeout"))
    assert result["failure"] == {"stage": "planner", "reason": "timeout"}
    assert "未能为“失败的任务”生成报告：规划报告章节的模型调用没有成功" in result["report"]
    assert "costs" in result
    assert any(m.get("content") == "error" for m in ws.payloads)


def test_orchestrator_catches_writing_failed(monkeypatch):
    result, ws = _run_orchestrator_failure(monkeypatch, WritingFailed("error", 3))
    assert result["failure"] == {"stage": "writer", "reason": "error"}
    assert "已完成 3 个章节的研究" in result["report"]
    assert "costs" in result
    assert any(m.get("content") == "error" for m in ws.payloads)


def test_orchestrator_reuses_existing_task_bus(monkeypatch):
    monkeypatch.chdir(__import__("tempfile").mkdtemp())
    bus = EventBus(task_id="existing")
    sink = _Sink()
    bus.attach(sink)
    token = bind_event_bus(bus)

    class _Chain:
        async def ainvoke(self, state, config=None):
            from gpt_researcher.events import get_event_bus

            get_event_bus().progress("probe", "图内进度", data={"agent": "EDITOR"})
            return {"report": "完成"}

    class _Team:
        def compile(self):
            return _Chain()

    monkeypatch.setattr(
        orchestrator_mod.ChiefEditorAgent,
        "init_research_team",
        lambda self: _Team(),
    )
    try:
        chief = orchestrator_mod.ChiefEditorAgent(
            _task(), websocket=None, stream_output=None
        )
        result = asyncio.run(chief.run_research_task(task_id="reuse"))
        from gpt_researcher.events import get_event_bus

        assert get_event_bus() is bus
    finally:
        reset_event_bus(token)
    assert result["report"] == "完成"
    assert any(e.step == "probe" and e.message == "图内进度" for e in sink.events)
