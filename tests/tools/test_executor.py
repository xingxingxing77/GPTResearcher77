"""计划 107 任务 3：运行上下文、执行器与预算记录。"""

from __future__ import annotations

import asyncio

import pytest

from gpt_researcher.events import EventBus, EventKind
from gpt_researcher.tools.contract import Caps, ToolCall, ToolKind, ToolResult, ToolStatus
from gpt_researcher.tools.executor import BudgetRecorder, RunContext, ToolExecutor


class ListSink:
    name = "list"

    def __init__(self, seen):
        self.seen = seen

    def emit(self, event):
        self.seen.append(event)

    def flush(self):
        pass


def make_ctx(bus):
    from types import SimpleNamespace

    return RunContext(
        cfg=SimpleNamespace(),
        ledger=SimpleNamespace(),
        events=bus,
        visited_urls=set(),
        headers={},
        query_domains=[],
    )


class _Ok:
    name = "x"
    kind = ToolKind.SEARCH
    caps = Caps()

    def __init__(self):
        self.calls = 0

    async def run(self, call, ctx):
        self.calls += 1
        return ToolResult(status=ToolStatus.OK, raw=["a"])


class _Boom:
    name = "boom"
    kind = ToolKind.SEARCH
    caps = Caps()

    async def run(self, call, ctx):
        raise ValueError("nope")


@pytest.mark.asyncio
async def test_executor_turns_exceptions_into_failed_result():
    bus = EventBus()
    seen = []
    bus.attach(ListSink(seen))
    result = await ToolExecutor(bus).run(_Boom(), ToolCall(tool="boom"), ctx=make_ctx(bus))
    assert result.status is ToolStatus.FAILED and result.error_type == "ValueError"
    assert seen[-1].kind is EventKind.TOOL_RESULT
    assert seen[-1].data["status"] == "failed"


@pytest.mark.asyncio
async def test_executor_emits_call_and_result_events():
    bus = EventBus()
    seen = []
    bus.attach(ListSink(seen))
    await ToolExecutor(bus).run(_Ok(), ToolCall(tool="x"), ctx=make_ctx(bus))
    assert [e.kind for e in seen] == [EventKind.TOOL_CALL, EventKind.TOOL_RESULT]
    assert seen[1].data["status"] == "ok" and seen[1].data["tool"] == "x"


@pytest.mark.asyncio
async def test_run_many_preserves_input_order():
    bus = EventBus()
    a, b = _Ok(), _Ok()
    out = await ToolExecutor(bus).run_many(
        [(a, ToolCall(tool="a")), (b, ToolCall(tool="b"))], ctx=make_ctx(bus)
    )
    assert [r.status for r in out] == [ToolStatus.OK, ToolStatus.OK] and a.calls == b.calls == 1


def test_budget_recorder_counts_without_limit():
    rec = BudgetRecorder()
    for _ in range(100):
        rec.record("search", "search.tavily", 0.1, "ok")
    assert rec.snapshot()["search"]["search.tavily"] == {"calls": 100, "seconds": 10.0, "ok": 100}


@pytest.mark.asyncio
async def test_executor_measures_seconds_and_keeps_result():
    bus = EventBus()

    class Slow:
        name = "slow"
        kind = ToolKind.SEARCH
        caps = Caps()

        async def run(self, call, ctx):
            await asyncio.sleep(0.01)
            return ToolResult(status=ToolStatus.EMPTY)

    result = await ToolExecutor(bus).run(Slow(), ToolCall(tool="slow"), ctx=make_ctx(bus))
    assert result.status is ToolStatus.EMPTY and result.seconds >= 0.01


@pytest.mark.asyncio
async def test_executor_uses_ctx_events_when_bus_is_none():
    bus = EventBus()
    seen = []
    bus.attach(ListSink(seen))
    ctx = make_ctx(bus)
    await ToolExecutor(None).run(_Ok(), ToolCall(tool="x"), ctx=ctx)
    assert [e.kind for e in seen] == [EventKind.TOOL_CALL, EventKind.TOOL_RESULT]


class _TimedTool:
    name = "timed"
    kind = ToolKind.SEARCH
    caps = Caps()

    def __init__(self, delay, stats):
        self.delay = delay
        self.stats = stats

    async def run(self, call, ctx):
        self.stats["now"] += 1
        self.stats["max"] = max(self.stats["max"], self.stats["now"])
        await asyncio.sleep(self.delay)
        self.stats["now"] -= 1
        return ToolResult(status=ToolStatus.OK, raw=call.args.get("i"))


@pytest.mark.asyncio
async def test_run_many_runs_concurrently_and_keeps_order():
    import time

    bus = EventBus()
    stats = {"now": 0, "max": 0}
    jobs = [
        (_TimedTool(delay, stats), ToolCall(tool=f"t{i}", args={"i": i}))
        for i, delay in enumerate([0.12, 0.06, 0.09])
    ]
    started = time.monotonic()
    out = await ToolExecutor(bus).run_many(jobs, ctx=make_ctx(bus))
    elapsed = time.monotonic() - started
    assert elapsed < 0.25
    assert stats["max"] == 3
    assert [r.raw for r in out] == [0, 1, 2]


@pytest.mark.asyncio
async def test_run_many_honors_concurrency_limit_and_keeps_order():
    bus = EventBus()
    stats = {"now": 0, "max": 0}
    jobs = [
        (_TimedTool(0.05, stats), ToolCall(tool=f"t{i}", args={"i": i}))
        for i in range(6)
    ]
    out = await ToolExecutor(bus).run_many(jobs, ctx=make_ctx(bus), concurrency=2)
    assert stats["max"] == 2
    assert [r.raw for r in out] == list(range(6))


@pytest.mark.asyncio
async def test_executor_event_args_are_json_serializable_for_object_args():
    """同开检查回归：memory.write 的参数是 RunSnapshot 等对象，事件数据必须可 JSON 序列化。"""
    import json

    from gpt_researcher.memory.memory_models import RunSnapshot

    class _Echo:
        name = "memory.write"
        kind = ToolKind.MEMORY
        caps = Caps()

        async def run(self, call, ctx):
            return ToolResult(status=ToolStatus.OK)

    bus = EventBus()
    seen = []
    bus.attach(ListSink(seen))
    snapshot = RunSnapshot(
        run_id="r1",
        query="q",
        sub_queries=["s1"],
        context_text="x" * 5000,
        source_urls=["http://example.invalid/a"],
    )
    await ToolExecutor(bus).run(
        _Echo(), ToolCall(tool="memory.write", args={"snapshot": snapshot}), ctx=make_ctx(bus)
    )
    call_event = next(e for e in seen if e.kind is EventKind.TOOL_CALL)
    dumped = json.dumps(call_event.data, ensure_ascii=False)
    assert "RunSnapshot" not in dumped or isinstance(call_event.data["args"]["snapshot"], (dict, str))
    assert len(dumped) < 4000
