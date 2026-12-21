"""计划 118 任务 2：统一入口与事件总线。"""

from __future__ import annotations

import pytest

from gpt_researcher.events import EventBus, EventKind
from gpt_researcher.events.bus import bind_event_bus, reset_event_bus
from gpt_researcher.events.sinks import TimelineSink, WebSocketSink
from gpt_researcher.tools import model_gateway
from gpt_researcher.tools.model_gateway import ModelOutcome
from multi_agents.agents.utils import llms
from multi_agents.agents.utils.views import emit_progress


class _Sink:
    name = "list"

    def __init__(self):
        self.events = []

    def emit(self, event):
        self.events.append(event)

    def flush(self):
        pass


class _Provider:
    def __init__(self, text="ok"):
        self.text = text
        self.last_usage_metadata = {"input_tokens": 3, "output_tokens": 2}
        self.last_response_metadata = {}

    async def get_chat_response(self, messages, stream, websocket=None, **kwargs):
        return self.text


@pytest.mark.asyncio
async def test_singleton_gateway_events_go_to_current_task_bus(monkeypatch):
    calls = []

    def fake_get_llm(provider, **kwargs):
        calls.append(kwargs.get("model"))
        return _Provider()

    monkeypatch.setattr(model_gateway, "get_llm", fake_get_llm)
    monkeypatch.setattr(model_gateway, "calculate_llm_cost", lambda **kwargs: 0.5)
    llms.reset_gateway_for_tests()
    try:
        bus1 = EventBus(task_id="t1")
        sink1 = _Sink()
        timeline1 = TimelineSink(task_id="t1")
        bus1.attach(sink1)
        bus1.attach(timeline1)
        tok1 = bind_event_bus(bus1)
        try:
            out1 = await llms.call_model(
                [{"role": "user", "content": "hi"}],
                model="model-a",
                purpose="ma.test",
            )
        finally:
            reset_event_bus(tok1)
        assert isinstance(out1, ModelOutcome) and out1.ok
        assert out1.cost_usd == 0.5
        assert timeline1.cost_summary() == {
            "total_usd": 0.5,
            "by_step": {"ma.test": 0.5},
        }
        kinds1 = [e.kind for e in sink1.events]
        assert EventKind.MODEL_CALL in kinds1 and EventKind.MODEL_RESULT in kinds1
        assert all(e.step == "ma.test" for e in sink1.events)

        bus2 = EventBus(task_id="t2")
        sink2 = _Sink()
        bus2.attach(sink2)
        tok2 = bind_event_bus(bus2)
        out_before = bool(sink2.events)
        try:
            out2 = await llms.call_model(
                [{"role": "user", "content": "hi"}],
                model="model-b",
                purpose="ma.other",
            )
        finally:
            reset_event_bus(tok2)
        assert not out_before and out2.ok
        assert [e.kind for e in sink2.events] == [
            EventKind.MODEL_CALL,
            EventKind.MODEL_RESULT,
        ]
        assert all(e.step == "ma.other" for e in sink2.events)
        assert calls == ["model-a", "model-b"]
    finally:
        llms.reset_gateway_for_tests()


@pytest.mark.asyncio
async def test_to_frontend_false_progress_not_sent_but_event_emitted():
    bus = EventBus(task_id="t")
    sent = []
    sink = _Sink()
    timeline = TimelineSink(task_id="t")
    ws_sink = WebSocketSink(lambda payload: _capture(sent, payload), verbose=True)
    bus.attach(ws_sink)
    bus.attach(timeline)
    bus.attach(sink)
    token = bind_event_bus(bus)
    try:
        emit_progress("planning_research", "终端消息", "EDITOR", to_frontend=False)
        emit_progress("parallel_research", "前端消息", "EDITOR", to_frontend=True)
    finally:
        reset_event_bus(token)
    await ws_sink.drain()
    assert [e.message for e in sink.events] == ["终端消息", "前端消息"]
    assert sink.events[0].to_frontend is False
    assert len(sent) == 1 and sent[0]["output"] == "前端消息"


async def _capture(sent, payload):
    sent.append(payload)
