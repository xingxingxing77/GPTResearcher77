"""计划 116 任务 6：选角色开关（默认 off = 不再调用模型，直接用默认角色文字）。"""

from __future__ import annotations

import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "context"))

from golden_harness import build_web_researcher  # noqa: E402

from gpt_researcher.actions import agent_creator  # noqa: E402
from gpt_researcher.actions.agent_creator import handle_json_error  # noqa: E402


def _make_researcher(monkeypatch, *, role_selection: str, agent=None, role=None):
    monkeypatch.setenv("MEMORY_ENABLED", "false")
    monkeypatch.setenv("TAVILY_API_KEY", "")
    monkeypatch.setenv("ROLE_SELECTION", role_selection)
    return build_web_researcher(monkeypatch, agent=agent, role=role)


def _patch_research(researcher, context_text="测试上下文"):
    async def fake_research():
        return context_text

    researcher.research_conductor.conduct_research = fake_research


@pytest.mark.asyncio
async def test_no_role_switch_off_skips_choose_agent_and_uses_default_role(monkeypatch):
    calls = []

    async def fake_choose_agent(**kwargs):
        calls.append(kwargs)
        return "研究员", "选出来的角色"

    monkeypatch.setattr("gpt_researcher.agent.choose_agent", fake_choose_agent)
    researcher = _make_researcher(monkeypatch, role_selection="off")
    _patch_research(researcher)
    await researcher.conduct_research()
    assert calls == []
    assert researcher.role == agent_creator.DEFAULT_ROLE_PROMPT
    assert researcher.agent == "默认智能体"


@pytest.mark.asyncio
async def test_no_role_switch_on_calls_choose_agent_once(monkeypatch):
    calls = []

    async def fake_choose_agent(**kwargs):
        calls.append(kwargs)
        return "研究员", "选出来的角色"

    monkeypatch.setattr("gpt_researcher.agent.choose_agent", fake_choose_agent)
    researcher = _make_researcher(monkeypatch, role_selection="on")
    _patch_research(researcher)
    await researcher.conduct_research()
    assert len(calls) == 1
    assert researcher.agent == "研究员" and researcher.role == "选出来的角色"


@pytest.mark.asyncio
@pytest.mark.parametrize("switch", ["off", "on"])
async def test_passed_role_never_calls_choose_agent(monkeypatch, switch):
    calls = []

    async def fake_choose_agent(**kwargs):
        calls.append(kwargs)
        return "研究员", "选出来的角色"

    monkeypatch.setattr("gpt_researcher.agent.choose_agent", fake_choose_agent)
    researcher = _make_researcher(monkeypatch, role_selection=switch, agent="自定义智能体", role="自定义角色")
    _patch_research(researcher)
    await researcher.conduct_research()
    assert calls == []
    assert researcher.agent == "自定义智能体" and researcher.role == "自定义角色"


@pytest.mark.asyncio
async def test_handle_json_error_default_matches_constant():
    agent, role = await handle_json_error(None)
    assert agent == "默认智能体"
    assert role == agent_creator.DEFAULT_ROLE_PROMPT


@pytest.mark.asyncio
async def test_multi_agent_researcher_skips_role_selection(monkeypatch):
    from multi_agents.agents import researcher as researcher_mod

    calls = []

    async def fake_choose_agent(**kwargs):
        calls.append(kwargs)
        return "研究员", "选出来的角色"

    monkeypatch.setattr("gpt_researcher.agent.choose_agent", fake_choose_agent)
    monkeypatch.setenv("ROLE_SELECTION", "off")
    inner = _make_researcher(monkeypatch, role_selection="off")
    _patch_research(inner, "多智能体子主题上下文")

    async def fake_write(self, *args, **kwargs):
        return "多智能体子主题报告"

    monkeypatch.setattr(type(inner), "write_report", fake_write)
    monkeypatch.setattr(researcher_mod, "GPTResearcher", lambda **kwargs: inner)
    worker = researcher_mod.ResearchAgent()
    report, snapshot = await worker._research_with_snapshot("测试子主题")
    assert report == "多智能体子主题报告"
    assert calls == []
    assert inner.role == agent_creator.DEFAULT_ROLE_PROMPT
    assert snapshot is None or "role" in snapshot


@pytest.mark.asyncio
async def test_write_report_receives_default_role_when_switch_off(monkeypatch):
    from gpt_researcher.stages import report_writer as writer_mod

    monkeypatch.setattr("gpt_researcher.agent.choose_agent", _unexpected_choice)
    researcher = _make_researcher(monkeypatch, role_selection="off")
    _patch_research(researcher)
    await researcher.conduct_research()
    captured = {}

    async def fake_generate(**kwargs):
        captured["agent_role_prompt"] = kwargs.get("agent_role_prompt")
        return "默认角色报告"

    monkeypatch.setattr(writer_mod, "generate_report", fake_generate)
    reporter = writer_mod.ReportGenerator(researcher)
    monkeypatch.setattr(reporter, "_check_answer_coverage", _noop_async)
    result = await reporter.write_report()
    assert result.startswith("默认角色报告")
    assert captured["agent_role_prompt"] == agent_creator.DEFAULT_ROLE_PROMPT


@pytest.mark.asyncio
async def test_write_report_receives_custom_role_when_passed(monkeypatch):
    from gpt_researcher.stages import report_writer as writer_mod

    monkeypatch.setattr("gpt_researcher.agent.choose_agent", _unexpected_choice)
    researcher = _make_researcher(monkeypatch, role_selection="off", agent="自定义智能体", role="自定义角色文字")
    _patch_research(researcher)
    await researcher.conduct_research()
    captured = {}

    async def fake_generate(**kwargs):
        captured["agent_role_prompt"] = kwargs.get("agent_role_prompt")
        return "自定义角色报告"

    monkeypatch.setattr(writer_mod, "generate_report", fake_generate)
    reporter = writer_mod.ReportGenerator(researcher)
    monkeypatch.setattr(reporter, "_check_answer_coverage", _noop_async)
    result = await reporter.write_report()
    assert result.startswith("自定义角色报告")
    assert captured["agent_role_prompt"] == "自定义角色文字"


async def _unexpected_choice(**kwargs):
    raise AssertionError("开关关闭时不应调用 choose_agent")


async def _noop_async(*args, **kwargs):
    return None


@pytest.mark.asyncio
async def test_switch_off_emits_no_role_selection_model_call(monkeypatch):
    from gpt_researcher.events import EventBus, EventKind, bind_event_bus, reset_event_bus

    events = []

    class _Sink:
        name = "spy"

        def emit(self, event):
            events.append(event)

        def flush(self):
            pass

    bus = EventBus(task_id="role-switch")
    bus.attach(_Sink())
    token = bind_event_bus(bus)
    try:
        researcher = _make_researcher(monkeypatch, role_selection="off")
        _patch_research(researcher)
        await researcher.conduct_research()
    finally:
        reset_event_bus(token)
    assert [e for e in events if e.kind == EventKind.MODEL_CALL and e.step == "agent.select_role"] == []
    assert [e for e in events if e.step == "agent.selection"] == []
    assert researcher.role == agent_creator.DEFAULT_ROLE_PROMPT
