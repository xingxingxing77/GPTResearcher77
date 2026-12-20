"""并发任务 trace 隔离：每个任务写自己的 JSON 文件。"""

import asyncio
import json
from pathlib import Path

import pytest

from gpt_researcher.utils.logging_config import (
    get_task_json_handler,
    reset_task_json_handler,
    set_task_json_handler,
)

ROOT = Path(__file__).resolve().parents[1]


def _load_custom_logs_handler(monkeypatch):
    monkeypatch.syspath_prepend(str(ROOT / "backend"))
    from backend.server.server_utils import CustomLogsHandler

    return CustomLogsHandler


@pytest.mark.asyncio
async def test_concurrent_tasks_write_isolated_trace_events(tmp_path, monkeypatch):
    CustomLogsHandler = _load_custom_logs_handler(monkeypatch)
    monkeypatch.chdir(tmp_path)
    (tmp_path / "outputs").mkdir()
    handler_a = CustomLogsHandler(None, "trace-task-a")
    handler_b = CustomLogsHandler(None, "trace-task-b")

    async def work(handler, name, delay):
        token = set_task_json_handler(handler)
        try:
            await asyncio.sleep(delay)
            get_task_json_handler().log_event("context.observe", {"task": name})
        finally:
            reset_task_json_handler(token)

    await asyncio.gather(
        work(handler_a, "a", 0.01),
        work(handler_b, "b", 0.0),
    )

    with open(handler_a.log_file, encoding="utf-8") as f:
        events_a = json.load(f)["events"]
    with open(handler_b.log_file, encoding="utf-8") as f:
        events_b = json.load(f)["events"]

    assert [event["type"] for event in events_a] == ["context.observe"]
    assert [event["data"]["task"] for event in events_a] == ["a"]
    assert [event["type"] for event in events_b] == ["context.observe"]
    assert [event["data"]["task"] for event in events_b] == ["b"]


@pytest.mark.asyncio
async def test_run_agent_binds_and_resets_task_handler(tmp_path, monkeypatch):
    CustomLogsHandler = _load_custom_logs_handler(monkeypatch)
    monkeypatch.chdir(tmp_path)
    (tmp_path / "outputs").mkdir()
    from backend.server import websocket_manager

    class FakeBasicReport:
        def __init__(self, **kwargs):
            self.gpt_researcher = None

        async def run(self):
            get_task_json_handler().log_event("context.observe", {"wired": True})
            return "report"

    monkeypatch.setattr(websocket_manager, "BasicReport", FakeBasicReport)
    handler = CustomLogsHandler(None, "wired-task")

    report = await websocket_manager.run_agent(
        task="wired-task",
        report_type="research_report",
        report_source="web",
        source_urls=[],
        document_urls=[],
        tone=websocket_manager.Tone.Objective,
        websocket=None,
        logs_handler=handler,
    )

    assert report == "report"
    with open(handler.log_file, encoding="utf-8") as f:
        events = json.load(f)["events"]
    assert events[-1]["type"] == "context.observe"
    assert events[-1]["data"] == {"wired": True}
    assert get_task_json_handler() is not handler
    # 任务级总线在 run_agent 内绑定、结束后解绑
    from gpt_researcher.events import has_task_bus
    assert has_task_bus() is False
