"""计划 106 任务 5：任务日志处理器内存化与节流写盘。"""

from __future__ import annotations

import asyncio
import json
from pathlib import Path

import pytest

from backend.server.server_utils import CustomLogsHandler
from gpt_researcher.utils.logging_config import JSONResearchHandler


def test_custom_logs_handler_throttles_writes_and_flushes_complete_file(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    handler = CustomLogsHandler(None, "t")  # 真实连接为空
    for i in range(50):
        asyncio.run(handler.send_json({"type": "logs", "content": "c", "output": str(i)}))
    before = json.loads(Path(handler.log_file).read_text(encoding="utf-8"))
    handler.flush()
    after = json.loads(Path(handler.log_file).read_text(encoding="utf-8"))
    assert len(after["events"]) == 50  # flush 之后一条不少
    assert len(before["events"]) <= 50  # 节流期间允许落后


def test_custom_logs_handler_merges_writes_within_window(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    handler = CustomLogsHandler(None, "t")
    writes = {"n": 0}
    original = handler._write

    def counting():
        writes["n"] += 1
        original()

    monkeypatch.setattr(handler, "_write", counting)
    for i in range(50):
        handler.record({"type": "logs", "content": "c", "output": str(i)})
    assert writes["n"] < 50  # 节流把多条事件合并成少量写盘
    handler.flush()
    data = json.loads(Path(handler.log_file).read_text(encoding="utf-8"))
    assert len(data["events"]) == 50


@pytest.mark.asyncio
async def test_record_does_not_forward_but_send_json_forwards_once(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)

    class RealWS:
        def __init__(self):
            self.sent = []

        async def send_json(self, payload):
            self.sent.append(payload)

    ws = RealWS()
    handler = CustomLogsHandler(ws, "t")
    payload = {"type": "logs", "content": "c", "output": "x"}
    handler.record(payload)
    assert ws.sent == []
    await handler.send_json(payload)
    assert ws.sent == [payload]
    handler.flush()
    data = json.loads(Path(handler.log_file).read_text(encoding="utf-8"))
    assert len(data["events"]) == 2


def test_json_research_handler_throttles_and_flushes(tmp_path):
    handler = JSONResearchHandler(str(tmp_path / "research.json"))
    writes = {"n": 0}
    original = handler._save_json

    def counting():
        writes["n"] += 1
        original()

    handler._save_json = counting
    for i in range(50):
        handler.log_event("context.observe", {"i": i})
    assert writes["n"] < 50
    handler.flush()
    data = json.loads((tmp_path / "research.json").read_text(encoding="utf-8"))
    assert len(data["events"]) == 50
