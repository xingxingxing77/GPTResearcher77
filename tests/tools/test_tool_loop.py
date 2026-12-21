"""计划 112 任务 2：统一工具循环。"""

from __future__ import annotations

from types import SimpleNamespace

import pytest
from langchain_core.messages import AIMessage
from pydantic import BaseModel

from gpt_researcher.events import EventBus
from gpt_researcher.tools import model_gateway
from gpt_researcher.tools.contract import ToolCall, ToolKind, ToolResult, ToolStatus
from gpt_researcher.tools.executor import RunContext, ToolExecutor
from gpt_researcher.tools.model_gateway import ModelGateway
from gpt_researcher.tools.tool_loop import FunctionLoopTool, run_tool_loop


class _FakeToolChatModel:
    def __init__(self, provider):
        self.provider = provider

    def bind_tools(self, tools, **kwargs):
        return self

    async def ainvoke(self, messages, **kwargs):
        return self.provider.next_plan()


class _ToolProvider:
    def __init__(self):
        self.tool_plans: list = []
        self.error = None
        self.last_response_metadata = {}
        self.last_usage_metadata = {}
        self.llm = _FakeToolChatModel(self)
        self.final_reply = "最终回答"

    def next_plan(self):
        if self.error is not None:
            raise self.error
        if self.tool_plans:
            return self.tool_plans.pop(0)
        return AIMessage(content=self.final_reply, tool_calls=[])

    async def get_chat_response(self, messages, stream, websocket=None, **kwargs):
        if self.error is not None:
            raise self.error
        return self.final_reply


async def _no_sleep(*args, **kwargs):
    return None


def _make_cfg():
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


class _EchoArgs(BaseModel):
    text: str


class _EmptyArgs(BaseModel):
    pass


class _EchoTool(FunctionLoopTool):
    def __init__(self):
        super().__init__("echo", "回声工具", _EchoArgs, lambda args: args["text"], kind=ToolKind.SEARCH)
        self.calls = 0

    async def run(self, call: ToolCall, ctx: RunContext) -> ToolResult:
        self.calls += 1
        return await super().run(call, ctx)


class _LoopHarness:
    def __init__(self, gateway, tools, messages=None):
        self.gateway = gateway
        self.tools = tools
        self.ctx = RunContext(cfg=_make_cfg())
        self.messages = messages or [{"role": "user", "content": "hi"}]

    async def run(self, max_rounds: int, **kwargs):
        return await run_tool_loop(
            self.gateway,
            ToolExecutor(EventBus()),
            self.ctx,
            messages=self.messages,
            tools=self.tools,
            max_rounds=max_rounds,
            purpose="test.loop",
            **kwargs,
        )


@pytest.fixture
def fake_llm(monkeypatch):
    provider = _ToolProvider()
    monkeypatch.setattr(model_gateway, "get_llm", lambda name, **kwargs: provider)
    monkeypatch.setattr(model_gateway, "_sleep", _no_sleep)
    monkeypatch.setattr(model_gateway, "calculate_llm_cost", lambda **kwargs: 0.0)
    return provider


@pytest.fixture
def echo_tool():
    return _EchoTool()


@pytest.fixture
def boom_tool():
    def _boom(args):
        raise ValueError("boom")

    return FunctionLoopTool("boom", "会失败的工具", _EmptyArgs, _boom, kind=ToolKind.SEARCH)


@pytest.fixture
def loop(fake_llm, echo_tool, boom_tool):
    gateway = ModelGateway(_make_cfg())
    return _LoopHarness(gateway, [echo_tool, boom_tool])


@pytest.mark.asyncio
async def test_no_tool_call_finishes_in_one_round(fake_llm, loop):
    fake_llm.tool_plans = [AIMessage(content="直接回答", tool_calls=[])]
    out = await loop.run(max_rounds=3)
    assert out.text == "直接回答" and out.stop_reason == "final" and len(out.rounds) == 0


@pytest.mark.asyncio
async def test_one_tool_round_then_final(fake_llm, loop, echo_tool):
    fake_llm.tool_plans = [
        AIMessage(content="", tool_calls=[{"id": "c1", "name": "echo", "args": {"text": "hi"}}]),
        AIMessage(content="用工具结果回答", tool_calls=[]),
    ]
    out = await loop.run(max_rounds=3)
    assert out.stop_reason == "final" and out.text == "用工具结果回答"
    assert len(out.rounds) == 1 and out.rounds[0].results[0].raw == "hi"
    assert echo_tool.calls == 1


@pytest.mark.asyncio
async def test_max_rounds_stops_loop(fake_llm, loop, echo_tool):
    fake_llm.tool_plans = [
        AIMessage(content="", tool_calls=[{"id": f"c{i}", "name": "echo", "args": {"text": "x"}}])
        for i in range(5)
    ]
    out = await loop.run(max_rounds=2)
    assert out.stop_reason == "max_rounds" and len(out.rounds) == 2


@pytest.mark.asyncio
async def test_tool_error_becomes_message_not_crash(fake_llm, loop, boom_tool):
    fake_llm.tool_plans = [
        AIMessage(content="", tool_calls=[{"id": "c1", "name": "boom", "args": {}}]),
        AIMessage(content="降级回答", tool_calls=[]),
    ]
    out = await loop.run(max_rounds=2)
    assert out.text == "降级回答" and out.rounds[0].results[0].status is ToolStatus.FAILED


@pytest.mark.asyncio
async def test_model_failure_stops_loop(fake_llm, loop):
    fake_llm.error = RuntimeError("down")
    out = await loop.run(max_rounds=3)
    assert out.stop_reason == "model_failed" and out.text == ""


@pytest.mark.asyncio
async def test_missing_tool_becomes_failed_result(fake_llm, loop):
    fake_llm.tool_plans = [
        AIMessage(content="", tool_calls=[{"id": "c1", "name": "nope", "args": {}}]),
        AIMessage(content="换一种说法", tool_calls=[]),
    ]
    out = await loop.run(max_rounds=2)
    assert out.text == "换一种说法"
    assert out.rounds[0].results[0].status is ToolStatus.FAILED
    assert "未找到" in out.rounds[0].results[0].error


@pytest.mark.asyncio
async def test_finalize_disabled_does_not_call_second_model(fake_llm, loop, echo_tool):
    fake_llm.tool_plans = [
        AIMessage(content="分析", tool_calls=[{"id": "c1", "name": "echo", "args": {"text": "x"}}])
    ]
    out = await loop.run(max_rounds=1, finalize_without_tools=False)
    assert out.stop_reason == "max_rounds" and out.text == "" and len(out.model_outcomes) == 1
