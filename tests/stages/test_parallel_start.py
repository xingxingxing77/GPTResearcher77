"""计划 114 任务 2：选角色与研究同时进行。"""

from __future__ import annotations

import asyncio
import logging
import sys
import time
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "context"))

from golden_harness import build_web_researcher  # noqa: E402


def _make_researcher(monkeypatch):
    monkeypatch.setenv("MEMORY_ENABLED", "false")
    monkeypatch.setenv("TAVILY_API_KEY", "")
    # 计划 116 阶段二 A 后默认不再选角色；这些用例量的是计划 114 的并行/取消行为，显式开回选角色。
    monkeypatch.setenv("ROLE_SELECTION", "on")
    return build_web_researcher(monkeypatch, agent=None, role=None)


@pytest.mark.asyncio
async def test_role_selection_overlaps_research(monkeypatch):
    intervals = {"role": [], "research": []}

    async def fake_choose_agent(**kwargs):
        started = time.monotonic()
        await asyncio.sleep(0.05)
        intervals["role"].append((started, time.monotonic()))
        return "研究员", "并行角色提示词"

    researcher = _make_researcher(monkeypatch)
    monkeypatch.setattr("gpt_researcher.agent.choose_agent", fake_choose_agent)

    async def fake_research():
        started = time.monotonic()
        await asyncio.sleep(0.05)
        intervals["research"].append((started, time.monotonic()))
        return "并行研究上下文"

    researcher.research_conductor.conduct_research = fake_research
    started = time.monotonic()
    context = await researcher.conduct_research()
    elapsed = time.monotonic() - started
    assert context == "并行研究上下文"
    assert researcher.agent == "研究员" and researcher.role == "并行角色提示词"
    assert elapsed < 0.09
    (r0, r1), (s0, s1) = intervals["role"][0], intervals["research"][0]
    assert r0 < s1 and s0 < r1


@pytest.mark.asyncio
async def test_role_task_cancelled_when_research_raises(monkeypatch):
    started = asyncio.Event()
    state = {"cancelled": False}

    async def fake_choose_agent(**kwargs):
        started.set()
        try:
            await asyncio.sleep(5)
        except asyncio.CancelledError:
            state["cancelled"] = True
            raise
        return "研究员", "角色"

    researcher = _make_researcher(monkeypatch)
    monkeypatch.setattr("gpt_researcher.agent.choose_agent", fake_choose_agent)

    async def boom():
        await started.wait()
        raise RuntimeError("研究失败")

    researcher.research_conductor.conduct_research = boom
    with pytest.raises(RuntimeError):
        await researcher.conduct_research()
    await asyncio.sleep(0)
    assert state["cancelled"] is True


@pytest.mark.asyncio
async def test_research_parallel_off_runs_role_before_research(monkeypatch):
    order: list[str] = []

    async def fake_choose_agent(**kwargs):
        order.append("role_start")
        await asyncio.sleep(0.02)
        order.append("role_end")
        return "研究员", "角色"

    monkeypatch.setenv("RESEARCH_PARALLEL", "off")
    researcher = _make_researcher(monkeypatch)
    monkeypatch.setattr("gpt_researcher.agent.choose_agent", fake_choose_agent)

    async def fake_research():
        order.append("research_start")
        await asyncio.sleep(0.02)
        return "上下文"

    researcher.research_conductor.conduct_research = fake_research
    await researcher.conduct_research()
    assert order == ["role_start", "role_end", "research_start"]
    assert researcher.role == "角色"


@pytest.mark.asyncio
async def test_role_task_cancelled_when_research_is_cancelled(monkeypatch, caplog):
    started = asyncio.Event()
    state = {"cancelled": False}

    async def fake_choose_agent(**kwargs):
        started.set()
        try:
            await asyncio.sleep(5)
        except asyncio.CancelledError:
            state["cancelled"] = True
            raise
        return "研究员", "角色"

    researcher = _make_researcher(monkeypatch)
    monkeypatch.setattr("gpt_researcher.agent.choose_agent", fake_choose_agent)

    async def slow_research():
        await started.wait()
        await asyncio.sleep(5)
        return "上下文"

    researcher.research_conductor.conduct_research = slow_research
    with caplog.at_level(logging.WARNING):
        task = asyncio.create_task(researcher.conduct_research())
        await started.wait()
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task
        await asyncio.sleep(0)
    assert state["cancelled"] is True
    assert "Task was destroyed" not in caplog.text
    assert "Task exception was never retrieved" not in caplog.text
