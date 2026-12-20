"""计划 106 审查修复：直接传 websocket 的兼容、图片消息类型、日志落盘与时间线。"""

from __future__ import annotations

import asyncio
import json
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent))

from golden_harness import (  # noqa: E402
    FakeWebSocket,
    build_web_researcher,
    install_fake_llm,
    reset_loop_fakes,
)

from gpt_researcher.events import (  # noqa: E402
    Event,
    EventBus,
    EventKind,
    WebSocketSink,
    bind_event_bus,
    get_event_bus,
    has_task_bus,
    new_event_bus,
    reset_event_bus,
)
from gpt_researcher.events.sinks import TaskJsonLogSink, frontend_payload  # noqa: E402


@pytest.mark.asyncio
async def test_direct_websocket_caller_still_gets_progress(monkeypatch, tmp_path):
    """没有任务总线时，直接传 websocket 的调用者仍应收到进度消息。"""
    monkeypatch.setenv("MEMORY_ENABLED", "false")
    monkeypatch.setenv("TAVILY_API_KEY", "")
    monkeypatch.chdir(tmp_path)
    reset_loop_fakes()
    install_fake_llm(monkeypatch)
    ws = FakeWebSocket()
    researcher = build_web_researcher(
        monkeypatch, short_content=True, websocket=ws, verbose=True
    )
    assert has_task_bus() is False
    await researcher.conduct_research()
    assert any(p.get("content") == "starting_research" for p in ws.payloads)


def test_generated_images_keeps_legacy_frontend_type():
    event = Event(
        EventKind.IMAGES,
        "inline_images",
        "[]",
        [],
        frontend_type="generated_images",
    )
    assert frontend_payload(event) == {
        "type": "generated_images",
        "content": "inline_images",
        "output": "[]",
        "metadata": [],
    }


@pytest.mark.asyncio
async def test_images_respect_verbose_when_marked_verbose_only():
    sent = []

    class WS:
        async def send_json(self, payload):
            sent.append(payload)

    async def run():
        sink = WebSocketSink(WS(), verbose=False)
        sink.emit(Event(EventKind.IMAGES, "inline_images", "[]", [], verbose_only=True))
        sink.emit(Event(EventKind.IMAGES, "selected_images", "[]", [], verbose_only=False))
        await sink.drain()

    await run()
    assert [p["content"] for p in sent] == ["selected_images"]


def test_task_json_sink_records_error_even_when_verbose_false():
    class Handler:
        def __init__(self):
            self.records = []

        def record(self, payload):
            self.records.append(payload)

    handler = Handler()
    sink = TaskJsonLogSink(handler, progress_as_event=True, verbose=False)
    sink.emit(Event(EventKind.ERROR, "error", "bad"))
    assert handler.records == [{"type": "logs", "content": "error", "output": "bad"}]


def test_normalize_snapshot_drops_new_event_kinds():
    from golden_harness import normalize_snapshot

    snapshot = {
        "events": [
            {"type": "context.observe", "data": {"a": 1}},
            {"type": "step.start", "data": {"step": "plan"}},
            {"type": "model.result", "data": {"seconds": 1}},
            {"type": "tool.result", "data": {"tool": "x"}},
            {"type": "gap.detected", "data": {}},
            {"type": "content_found", "data": {"b": 2}},
        ]
    }
    out = normalize_snapshot(snapshot)
    assert [e["type"] for e in out["events"]] == ["context.observe", "content_found"]


@pytest.mark.asyncio
async def test_task_json_sink_real_handler_records_progress_and_filters_new_kinds(tmp_path):
    from gpt_researcher.utils.logging_config import JSONResearchHandler

    handler = JSONResearchHandler(str(tmp_path / "task.json"))
    sink = TaskJsonLogSink(handler, progress_as_event=True, verbose=True)
    sink.emit(Event(EventKind.PROGRESS, "starting_research", "启动"))
    sink.emit(Event(EventKind.STEP_START, "plan.sub_queries", data={"step": "x"}))
    handler.flush()
    data = json.loads((tmp_path / "task.json").read_text(encoding="utf-8"))
    assert [e["type"] for e in data["events"]] == ["event", "step.start"]
    assert data["events"][0]["data"] == {
        "type": "logs",
        "content": "starting_research",
        "output": "启动",
        "metadata": {},
    }


@pytest.mark.asyncio
async def test_compat_stream_output_generated_images_keeps_type():
    from gpt_researcher.actions.utils import stream_output

    bus = new_event_bus(task_id="compat")
    seen = []

    class Sink:
        name = "seen"

        def emit(self, event):
            seen.append(event)

        def flush(self):
            pass

    bus.attach(Sink())
    token = bind_event_bus(bus)
    try:
        await stream_output(
            "generated_images", "inline_images", "[]", websocket=None, metadata=[]
        )
    finally:
        reset_event_bus(token)
    assert seen[0].kind is EventKind.IMAGES
    assert seen[0].frontend_type == "generated_images"
    assert frontend_payload(seen[0])["type"] == "generated_images"


@pytest.mark.asyncio
async def test_run_agent_with_custom_logs_handler_as_websocket_does_not_double_record(tmp_path, monkeypatch):
    from backend.server import websocket_manager
    from backend.server.server_utils import CustomLogsHandler

    monkeypatch.chdir(tmp_path)
    (tmp_path / "outputs").mkdir()

    class Raw:
        def __init__(self):
            self.sent = []

        async def send_json(self, payload):
            self.sent.append(payload)

    raw = Raw()
    handler = CustomLogsHandler(raw, "double-task")

    class FakeBasicReport:
        def __init__(self, **kwargs):
            self.gpt_researcher = None

        async def run(self):
            from gpt_researcher.events import get_event_bus

            get_event_bus().progress("starting_research", "hello")
            return "report"

    monkeypatch.setattr(websocket_manager, "BasicReport", FakeBasicReport)
    await websocket_manager.run_agent(
        task="double-task",
        report_type="research_report",
        report_source="web",
        source_urls=[],
        document_urls=[],
        tone=websocket_manager.Tone.Objective,
        websocket=handler,
        logs_handler=handler,
    )
    # 前端只收到一次，日志文件也只记一次
    logs = [p for p in raw.sent if p.get("content") == "starting_research"]
    assert len(logs) == 1
    data = json.loads(Path(handler.log_file).read_text(encoding="utf-8"))
    recorded = [e for e in data["events"] if e.get("data", {}).get("content") == "starting_research"]
    assert len(recorded) == 1
    # 时间线写在与日志文件同目录
    timeline_path = Path(websocket_manager.timeline_path_for(handler.log_file))
    assert timeline_path.is_file()


@pytest.mark.asyncio
async def test_run_agent_finally_resets_bus_when_drain_fails(tmp_path, monkeypatch):
    from backend.server import websocket_manager
    from backend.server.server_utils import CustomLogsHandler
    from gpt_researcher.events import has_task_bus

    monkeypatch.chdir(tmp_path)
    (tmp_path / "outputs").mkdir()
    handler = CustomLogsHandler(None, "drain-fail-task")

    class FakeBasicReport:
        def __init__(self, **kwargs):
            self.gpt_researcher = None

        async def run(self):
            return "report"

    class BadWS:
        async def send_json(self, payload):
            raise RuntimeError("ws down")

    async def bad_drain():
        raise RuntimeError("drain failed")

    original = websocket_manager.WebSocketSink

    class BadSink(original):
        async def drain(self):
            await bad_drain()

    monkeypatch.setattr(websocket_manager, "BasicReport", FakeBasicReport)
    monkeypatch.setattr(websocket_manager, "WebSocketSink", BadSink)
    report = await websocket_manager.run_agent(
        task="drain-fail-task",
        report_type="research_report",
        report_source="web",
        source_urls=[],
        document_urls=[],
        tone=websocket_manager.Tone.Objective,
        websocket=BadWS(),
        logs_handler=handler,
    )
    assert report == "report"
    assert has_task_bus() is False


def test_custom_logs_handler_drains_pending_sink_before_report_chunk(tmp_path, monkeypatch):
    import asyncio

    from backend.server.server_utils import CustomLogsHandler

    monkeypatch.chdir(tmp_path)
    (tmp_path / "outputs").mkdir()
    order = []

    class Raw:
        async def send_json(self, payload):
            order.append(payload["type"])

    handler = CustomLogsHandler(Raw(), "order-task")

    async def pending():
        order.append("drained")

    handler._pending_drain = pending
    asyncio.run(handler.send_json({"type": "report", "output": "chunk"}))
    assert order == ["drained", "report"]
