"""计划 106 任务 2：事件类型与事件总线。"""

from __future__ import annotations

import asyncio
import logging

import pytest

from gpt_researcher.events import (
    Event,
    EventBus,
    EventKind,
    bind_event_bus,
    get_event_bus,
    has_task_bus,
    new_event_bus,
    reset_event_bus,
)


class ListSink:
    name = "list"

    def __init__(self, seen):
        self.seen = seen

    def emit(self, event):
        self.seen.append(event)

    def flush(self):
        pass


class RaisingSink:
    name = "raising"

    def emit(self, event):
        raise RuntimeError("sink boom")

    def flush(self):
        raise RuntimeError("sink flush boom")


@pytest.mark.asyncio
async def test_span_emits_start_end_with_duration():
    bus = EventBus()
    seen = []
    bus.attach(ListSink(seen))
    async with bus.span("research.sub_query", index=0):
        await asyncio.sleep(0.02)
    kinds = [e.kind for e in seen]
    assert kinds == [EventKind.STEP_START, EventKind.STEP_END]
    assert seen[0].step == "research.sub_query" and seen[0].data["index"] == 0
    assert seen[1].data["seconds"] >= 0.01 and seen[1].data["ok"] is True
    assert seen[1].data["index"] == 0


@pytest.mark.asyncio
async def test_span_emits_failed_end_and_reraises():
    bus = EventBus()
    seen = []
    bus.attach(ListSink(seen))
    with pytest.raises(RuntimeError):
        async with bus.span("report.write"):
            raise RuntimeError("boom")
    assert seen[-1].kind == EventKind.STEP_END
    assert seen[-1].data["ok"] is False and seen[-1].data["error"] == "RuntimeError"


def test_sink_failure_never_breaks_emit(caplog):
    bus = EventBus()
    bus.attach(RaisingSink())
    seen = []
    bus.attach(ListSink(seen))
    with caplog.at_level(logging.WARNING):
        bus.progress("starting_research", "hello")
    assert [e.message for e in seen] == ["hello"]
    assert any("sink" in record.getMessage().lower() or "raising" in record.getMessage() for record in caplog.records)


@pytest.mark.asyncio
async def test_event_bus_is_task_local():
    async def child():
        token = bind_event_bus(EventBus(task_id="b"))
        try:
            await asyncio.sleep(0.01)
            return get_event_bus().task_id
        finally:
            reset_event_bus(token)

    token = bind_event_bus(EventBus(task_id="a"))
    try:
        assert has_task_bus() is True
        assert await child() == "b"
        assert get_event_bus().task_id == "a"
    finally:
        reset_event_bus(token)
    assert has_task_bus() is False
    assert get_event_bus().task_id == ""


def test_new_event_bus_and_emit_defaults():
    bus = new_event_bus(task_id="t1")
    seen = []
    bus.attach(ListSink(seen))
    ev = bus.emit(EventKind.LEGACY, "step.x", "msg", legacy_type="legacy_name", data={"a": 1})
    assert ev.kind is EventKind.LEGACY and ev.legacy_type == "legacy_name"
    assert ev.data == {"a": 1} and ev.to_frontend is True and ev.verbose_only is True
    assert seen == [ev]


def test_flush_calls_every_sink_and_swallows_errors(caplog):
    bus = EventBus()
    bus.attach(RaisingSink())
    seen = []
    bus.attach(ListSink(seen))
    with caplog.at_level(logging.WARNING):
        bus.flush()
    assert seen == []
