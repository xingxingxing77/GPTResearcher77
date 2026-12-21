"""计划 108 任务 1：模型调用统一入口与旧入口封装。"""

from __future__ import annotations

import asyncio
import time
from types import SimpleNamespace

import pytest
from pydantic import BaseModel

from gpt_researcher.events import EventBus, EventKind
from gpt_researcher.tools import model_gateway
from gpt_researcher.tools.model_gateway import ModelGateway, ModelOutcome, ModelTier


class ListSink:
    name = "list"

    def __init__(self, seen):
        self.seen = seen

    def emit(self, event):
        self.seen.append(event)

    def flush(self):
        pass


class _FakeToolChatModel:
    def __init__(self, provider):
        self.provider = provider
        self.bound_tools = None

    def bind_tools(self, tools, **kwargs):
        self.bound_tools = tools
        return self

    async def ainvoke(self, messages, **kwargs):
        if self.provider.error is not None:
            raise self.provider.error
        return self.provider.tool_response


class FakeProvider:
    def __init__(self):
        self.responses = []
        self.error = None
        self.sleep = 0.0
        self.calls = 0
        self.last_response_metadata = {}
        self.last_usage_metadata = {}
        self.tool_response = None
        self.llm = _FakeToolChatModel(self)

    async def get_chat_response(self, messages, stream, websocket=None, **kwargs):
        self.calls += 1
        if self.sleep:
            await asyncio.sleep(self.sleep)
        if self.error is not None:
            raise self.error
        if self.responses:
            value = self.responses.pop(0)
        else:
            value = ""
        return value


def make_cfg():
    return SimpleNamespace(
        fast_llm_model="fast-model",
        fast_llm_provider="openai",
        fast_token_limit=1000,
        smart_llm_model="smart-model",
        smart_llm_provider="openai",
        smart_token_limit=2000,
        strategic_llm_model="strategic-model",
        strategic_llm_provider="openai",
        strategic_token_limit=3000,
        llm_kwargs={},
    )


@pytest.fixture
def fake_llm(monkeypatch):
    provider = FakeProvider()
    provider_obj = provider
    monkeypatch.setattr(model_gateway, "get_llm", lambda provider, **kwargs: provider_obj)
    monkeypatch.setattr(model_gateway, "_sleep", _no_sleep)
    monkeypatch.setattr(model_gateway, "calculate_llm_cost", lambda **kwargs: 0.5)
    return provider


fake_schema_tool = {
    "type": "function",
    "function": {
        "name": "s",
        "description": "测试工具",
        "parameters": {"type": "object", "properties": {"query": {"type": "string"}}},
    },
}


@pytest.fixture
def bus():
    bus = EventBus()
    bus.events = []
    bus.attach(ListSink(bus.events))
    return bus


async def _no_sleep(*args, **kwargs):
    return None


@pytest.mark.asyncio
async def test_tools_returns_tool_calls_and_counts_cost(fake_llm, bus):
    costs = []
    from langchain_core.messages import AIMessage

    fake_llm.tool_response = AIMessage(
        content="", tool_calls=[{"id": "1", "name": "s", "args": {"query": "q"}}]
    )
    out = await ModelGateway(make_cfg(), events=bus, cost_callback=costs.append).tools(
        "smart", [{"role": "user", "content": "hi"}], tools=[fake_schema_tool], purpose="chat.answer"
    )
    assert out.ok and out.data["tool_calls"] == [{"id": "1", "name": "s", "args": {"query": "q"}}]
    assert costs and [e.kind for e in bus.events][-2:] == [
        EventKind.MODEL_CALL,
        EventKind.MODEL_RESULT,
    ]


@pytest.mark.asyncio
async def test_tools_failure_returns_not_ok(fake_llm):
    fake_llm.error = RuntimeError("down")
    out = await ModelGateway(make_cfg()).tools("smart", [], tools=[], purpose="p")
    assert not out.ok and out.reason == "error"


@pytest.mark.asyncio
async def test_tools_uses_tier_default_max_tokens(fake_llm, monkeypatch):
    seen = []

    def fake_get_llm(provider, **kwargs):
        seen.append(kwargs)
        return fake_llm

    monkeypatch.setattr(model_gateway, "get_llm", fake_get_llm)
    from langchain_core.messages import AIMessage

    fake_llm.tool_response = AIMessage(content="ok", tool_calls=[])
    out = await ModelGateway(make_cfg()).tools("strategic", [], tools=[], purpose="p")
    assert out.ok and seen[0]["max_tokens"] == 3000


@pytest.mark.asyncio
async def test_text_success_calls_cost_callback_and_emits_events(fake_llm, bus):
    fake_llm.responses = ["正文"]
    costs = []
    gateway = ModelGateway(make_cfg(), events=bus, cost_callback=costs.append)
    out = await gateway.text(ModelTier.SMART, [{"role": "user", "content": "hi"}], purpose="report.write")
    assert out.ok and out.text == "正文" and out.attempts == 1
    assert [e.kind for e in bus.events] == [EventKind.MODEL_CALL, EventKind.MODEL_RESULT]
    assert bus.events[0].step == "report.write" and costs == [0.5]


@pytest.mark.asyncio
async def test_empty_then_text_counts_two_attempts(fake_llm):
    fake_llm.responses = ["", "正文"]
    out = await ModelGateway(make_cfg()).text("fast", [], purpose="p")
    assert out.ok and out.text == "正文" and out.attempts == 2


@pytest.mark.asyncio
async def test_always_empty_returns_reason_empty_after_legacy_attempts(fake_llm):
    fake_llm.responses = [""]
    out = await ModelGateway(make_cfg()).text("fast", [], purpose="p")
    assert not out.ok and out.reason == "empty" and out.attempts == 10


@pytest.mark.asyncio
async def test_exception_returns_reason_error(fake_llm):
    fake_llm.error = ValueError("bad")
    out = await ModelGateway(make_cfg()).text("fast", [], purpose="p")
    assert not out.ok and out.reason == "error" and out.error_type == "ValueError"


@pytest.mark.asyncio
async def test_timeout_returns_reason_timeout(fake_llm):
    fake_llm.responses = ["慢"]
    fake_llm.sleep = 0.2
    out = await ModelGateway(make_cfg()).text("fast", [], purpose="p", timeout=0.01)
    assert not out.ok and out.reason == "timeout"


@pytest.mark.asyncio
async def test_json_parses_and_validates_schema(fake_llm):
    class Plan(BaseModel):
        facets: list[str]

    fake_llm.responses = ['{"facets": ["a"]}']
    out = await ModelGateway(make_cfg()).json("fast", [], purpose="p", schema=Plan)
    assert out.ok and out.data == Plan(facets=["a"])
    fake_llm.responses = ['{"facets": "不是列表"}']
    out = await ModelGateway(make_cfg()).json("fast", [], purpose="p", schema=Plan)
    assert not out.ok and out.reason == "invalid" and out.data is None


@pytest.mark.asyncio
async def test_tier_defaults_and_explicit_model(fake_llm, monkeypatch):
    seen = []

    def fake_get_llm(provider, **kwargs):
        seen.append((provider, kwargs))
        return fake_llm

    monkeypatch.setattr(model_gateway, "get_llm", fake_get_llm)
    fake_llm.responses = ["a", "b", "c"]
    gateway = ModelGateway(make_cfg())
    await gateway.text("fast", [], purpose="p")
    await gateway.text("smart", [], purpose="p")
    await gateway.text("strategic", [], purpose="p", model="explicit-model")
    assert seen[0][1]["model"] == "fast-model" and seen[0][1]["max_tokens"] == 1000
    assert seen[1][1]["model"] == "smart-model" and seen[1][1]["max_tokens"] == 2000
    assert seen[2][1]["model"] == "explicit-model" and seen[2][1]["max_tokens"] == 3000


@pytest.mark.asyncio
async def test_explicit_none_max_tokens_means_unlimited(fake_llm, monkeypatch):
    seen = []

    def fake_get_llm(provider, **kwargs):
        seen.append(kwargs)
        return fake_llm

    monkeypatch.setattr(model_gateway, "get_llm", fake_get_llm)
    fake_llm.responses = ["ok"]
    await ModelGateway(make_cfg()).text("strategic", [], purpose="p", max_tokens=None)
    assert seen[0]["max_tokens"] is None


def test_legacy_wrapper_keeps_signature_and_raises(monkeypatch):
    import gpt_researcher.utils.llm as llm_mod

    fake = FakeProvider()
    fake.responses = ["ok"]
    monkeypatch.setattr(llm_mod, "get_llm", lambda provider, **kwargs: fake)
    monkeypatch.setattr(model_gateway, "get_llm", lambda provider, **kwargs: fake)
    monkeypatch.setattr(model_gateway, "_sleep", _no_sleep)
    out = asyncio.run(
        llm_mod.create_chat_completion(
            messages=[{"role": "user", "content": "hi"}], model="m", llm_provider="openai"
        )
    )
    assert out == "ok"

    fake.error = ValueError("bad")
    with pytest.raises(RuntimeError):
        asyncio.run(
            llm_mod.create_chat_completion(
                messages=[{"role": "user", "content": "hi"}], model="m", llm_provider="openai"
            )
        )
