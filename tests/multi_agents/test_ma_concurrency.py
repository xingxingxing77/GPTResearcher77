"""计划 118 任务 4：章节并行并发上限与消息顺序。"""

from __future__ import annotations

import asyncio

import pytest

from gpt_researcher.events import EventBus
from gpt_researcher.events.bus import bind_event_bus, reset_event_bus
from multi_agents.agents import editor as editor_mod
from multi_agents.agents.editor import EditorAgent


class _Sink:
    name = "list"

    def __init__(self):
        self.events = []

    def emit(self, event):
        self.events.append(event)

    def flush(self):
        pass


def _make_chain(stats, *, delay=0.03):
    class _Chain:
        async def ainvoke(self, state, config=None):
            topic = state.get("topic")
            stats["now"] += 1
            stats["max"] = max(stats["max"], stats["now"])
            from gpt_researcher.events import get_event_bus

            get_event_bus().progress(
                "depth_research", f"正在研究：{topic}", data={"agent": "RESEARCHER"}
            )
            await asyncio.sleep(delay)
            stats["now"] -= 1
            return {"draft": {topic: f"草稿-{topic}"}}

    return _Chain()


def _run(monkeypatch, *, sections, limit):
    monkeypatch.setenv("MAX_PARALLEL_SECTIONS", str(limit))
    stats = {"now": 0, "max": 0}
    chain = _make_chain(stats)

    class _Workflow:
        def compile(self):
            return chain

    monkeypatch.setattr(EditorAgent, "_create_workflow", lambda self: _Workflow())
    bus = EventBus(task_id="conc")
    sink = _Sink()
    bus.attach(sink)
    token = bind_event_bus(bus)
    try:
        state = {
            "sections": sections,
            "title": "标题",
            "research_data": {},
            "task": {"query": "q"},
        }
        out = asyncio.run(EditorAgent().run_parallel_research(state))
    finally:
        reset_event_bus(token)
    return stats, out, sink.events


def test_section_concurrency_limit_and_order(monkeypatch):
    sections = [f"章节{i}" for i in range(1, 8)]
    stats, out, events = _run(monkeypatch, sections=sections, limit=4)
    assert stats["max"] == 4
    assert list(out["research_data"].keys()) == sections
    assert all(out["research_data"][s] == f"草稿-{s}" for s in sections)


def test_section_concurrency_zero_is_unlimited(monkeypatch):
    sections = [f"章节{i}" for i in range(1, 8)]
    stats, out, events = _run(monkeypatch, sections=sections, limit=0)
    assert stats["max"] == 7
    assert list(out["research_data"].keys()) == sections


def test_parallel_start_message_arrives_before_section_messages(monkeypatch):
    sections = ["章节1", "章节2"]
    stats, out, events = _run(monkeypatch, sections=sections, limit=4)
    steps = [event.step for event in events if event.kind.value == "ui.progress"]
    assert steps[0] == "parallel_research"
    assert steps.count("depth_research") == 2
