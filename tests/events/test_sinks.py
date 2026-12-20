"""计划 106 任务 3：四种订阅者。"""

from __future__ import annotations

import asyncio
import json
import logging

from gpt_researcher.events import Event, EventKind
from gpt_researcher.events.sinks import (
    LoggingSink,
    TaskJsonLogSink,
    TimelineSink,
    WebSocketSink,
)


def test_progress_payload_matches_legacy_logs_shape():
    sent = []

    class WS:
        async def send_json(self, payload):
            sent.append(payload)

    async def run():
        sink = WebSocketSink(WS(), verbose=True)
        sink.emit(Event(EventKind.PROGRESS, "starting_research", "正在启动", {"k": 1}))
        await sink.drain()

    asyncio.run(run())
    assert sent == [
        {
            "type": "logs",
            "content": "starting_research",
            "output": "正在启动",
            "metadata": {"k": 1},
        }
    ]


def test_verbose_only_event_not_sent_when_verbose_false():
    sent = []

    class WS:
        async def send_json(self, payload):
            sent.append(payload)

    async def run():
        sink = WebSocketSink(WS(), verbose=False)
        sink.emit(Event(EventKind.PROGRESS, "starting_research", "正在启动"))
        sink.emit(Event(EventKind.ERROR, "error", "出错了"))
        await sink.drain()

    asyncio.run(run())
    assert sent == [{"type": "logs", "content": "error", "output": "出错了"}]


def test_error_payload_shape():
    sent = []

    class WS:
        async def send_json(self, payload):
            sent.append(payload)

    async def run():
        sink = WebSocketSink(WS(), verbose=True)
        sink.emit(Event(EventKind.ERROR, "any_step", "出错了"))
        await sink.drain()

    asyncio.run(run())
    assert sent == [{"type": "logs", "content": "error", "output": "出错了"}]


def test_to_frontend_false_not_sent():
    sent = []

    class WS:
        async def send_json(self, payload):
            sent.append(payload)

    async def run():
        sink = WebSocketSink(WS(), verbose=True)
        sink.emit(Event(EventKind.PROGRESS, "step", "hidden", to_frontend=False))
        sink.emit(Event(EventKind.PROGRESS, "step", "shown"))
        await sink.drain()

    asyncio.run(run())
    assert [p["output"] for p in sent] == ["shown"]


def test_timeline_aggregates_steps_and_model_calls():
    sink = TimelineSink(task_id="t1")
    sink.emit(Event(EventKind.STEP_START, "research.sub_query", mono=0.0))
    sink.emit(
        Event(
            EventKind.STEP_END,
            "research.sub_query",
            data={"seconds": 2.0, "ok": True},
            mono=2.0,
        )
    )
    sink.emit(Event(EventKind.STEP_START, "research.sub_query", mono=2.0))
    sink.emit(
        Event(
            EventKind.STEP_END,
            "research.sub_query",
            data={"seconds": 3.0, "ok": True},
            mono=5.0,
        )
    )
    sink.emit(
        Event(
            EventKind.MODEL_RESULT,
            "plan.coverage",
            data={"seconds": 1.5, "ok": True, "cost_usd": 0.25},
            mono=6.5,
        )
    )
    sink.emit(
        Event(
            EventKind.MODEL_RESULT,
            "plan.coverage",
            data={"seconds": 0.5, "ok": False, "cost_usd": 0.0},
            mono=7.0,
        )
    )
    snap = sink.snapshot()
    assert snap["task_id"] == "t1"
    assert snap["steps"] == [
        {
            "step": "research.sub_query",
            "calls": 2,
            "total_seconds": 5.0,
            "max_seconds": 3.0,
        }
    ]
    assert snap["model"] == [
        {
            "step": "plan.coverage",
            "calls": 2,
            "total_seconds": 2.0,
            "failures": 1,
            "cost_usd": 0.25,
        }
    ]
    assert sink.cost_summary() == {"total_usd": 0.25, "by_step": {"plan.coverage": 0.25}}


def test_timeline_write(tmp_path):
    sink = TimelineSink(task_id="t1")
    sink.emit(Event(EventKind.STEP_END, "x", data={"seconds": 1.0, "ok": True}))
    path = tmp_path / "timeline.json"
    sink.write(str(path))
    data = json.loads(path.read_text(encoding="utf-8"))
    assert data["steps"][0]["step"] == "x"


class FakeHandler:
    def __init__(self):
        self.legacy = []
        self.records = []

    def log_event(self, event_type, data):
        self.legacy.append((event_type, data))

    def record(self, payload):
        self.records.append(payload)


def test_task_json_log_sink_legacy_progress_and_new_kinds():
    handler = FakeHandler()
    sink = TaskJsonLogSink(handler, progress_as_event=True, verbose=True)
    sink.emit(Event(EventKind.LEGACY, "s", data={"x": 1}, legacy_type="context.recall"))
    sink.emit(Event(EventKind.PROGRESS, "starting_research", "hi", {"k": 1}))
    sink.emit(Event(EventKind.IMAGES, "selected_images", "[]", {"images": []}))
    sink.emit(Event(EventKind.MODEL_RESULT, "report.write", "done", {"ok": True}))
    assert handler.legacy[0] == ("context.recall", {"x": 1})
    assert handler.records[0] == {
        "type": "logs",
        "content": "starting_research",
        "output": "hi",
        "metadata": {"k": 1},
    }
    assert handler.records[1]["type"] == "images"
    assert handler.legacy[1] == (
        "model.result",
        {"ok": True, "step": "report.write", "message": "done"},
    )


def test_task_json_log_sink_verbose_false_skips_progress():
    handler = FakeHandler()
    sink = TaskJsonLogSink(handler, progress_as_event=True, verbose=False)
    sink.emit(Event(EventKind.PROGRESS, "starting_research", "hi"))
    sink.emit(Event(EventKind.ERROR, "error", "bad"))
    # 进度类在详细模式关闭时不落盘；错误消息照落（旧 CustomLogsHandler 行为）
    assert handler.records == [{"type": "logs", "content": "error", "output": "bad"}]
    assert handler.legacy == []


def test_task_json_log_sink_without_progress_as_event():
    handler = FakeHandler()
    sink = TaskJsonLogSink(handler, progress_as_event=False, verbose=True)
    sink.emit(Event(EventKind.PROGRESS, "starting_research", "hi"))
    assert handler.records == []


def test_logging_sink_routes_levels(caplog):
    logger = logging.getLogger("test.events.sink")
    sink = LoggingSink(logger)
    with caplog.at_level(logging.INFO, logger=logger.name):
        sink.emit(Event(EventKind.PROGRESS, "step", "进度"))
        sink.emit(Event(EventKind.WARNING, "step", "警告"))
        sink.emit(Event(EventKind.ERROR, "step", "错误"))
        sink.emit(Event(EventKind.STEP_END, "x", data={"ok": False, "error": "RuntimeError"}))
    messages = [(r.levelname, r.getMessage()) for r in caplog.records]
    assert ("INFO", "进度") in messages
    assert ("WARNING", "警告") in messages
    assert ("ERROR", "错误") in messages
    assert any(level == "WARNING" and "x" in msg for level, msg in messages)


def test_websocket_sink_without_running_loop_drops(caplog):
    class WS:
        async def send_json(self, payload):
            pass

    sink = WebSocketSink(WS(), verbose=True)
    with caplog.at_level(logging.WARNING):
        sink.emit(Event(EventKind.PROGRESS, "step", "no loop"))
    assert any("事件循环" in r.getMessage() or "丢弃" in r.getMessage() for r in caplog.records)
