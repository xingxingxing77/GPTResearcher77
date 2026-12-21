"""计划 112 任务 4：MCP 接入统一工具循环（假工具，不连真实 MCP 服务器）。"""

from __future__ import annotations

from types import SimpleNamespace

import pytest
from langchain_core.messages import AIMessage
from langchain_core.tools import tool

from gpt_researcher.mcp.client import MCPClientManager
from gpt_researcher.mcp.research import MCPResearchSkill
from gpt_researcher.mcp.tool_selector import MCPToolSelector
from gpt_researcher.retrievers.mcp.retriever import MCPRetriever
from gpt_researcher.tools import model_gateway
from gpt_researcher.tools.contract import normalize_tool_payload


def _make_fake_tool():
    @tool
    def fake_mcp_tool(query: str) -> str:
        """返回固定内容的测试工具"""
        return "工具返回的内容"

    return fake_mcp_tool


class _BoundLLM:
    def __init__(self, provider):
        self.provider = provider

    def bind_tools(self, tools, **kwargs):
        return self

    async def ainvoke(self, messages, **kwargs):
        return self.provider.next_plan()


class _FakeProvider:
    def __init__(self):
        self.tool_plans: list = []
        self.reply = ""
        self.last_response_metadata = {}
        self.last_usage_metadata = {}
        self.llm = _BoundLLM(self)

    def next_plan(self):
        if self.tool_plans:
            return self.tool_plans.pop(0)
        return AIMessage(content=self.reply, tool_calls=[])

    async def get_chat_response(self, messages, stream, websocket=None, **kwargs):
        return self.reply


async def _no_sleep(*args, **kwargs):
    return None


def _make_cfg():
    return SimpleNamespace(
        fast_llm_model="fast-model",
        fast_llm_provider="openai",
        fast_token_limit=65536,
        smart_llm_model="smart-model",
        smart_llm_provider="openai",
        smart_token_limit=65536,
        strategic_llm_model="strategic-model",
        strategic_llm_provider="openai",
        strategic_token_limit=65536,
        llm_kwargs={},
    )


class _DirectSelector:
    def __init__(self, tools):
        self.tools = tools

    async def select_relevant_tools(self, query, all_tools, max_tools=3):
        return list(self.tools)


async def run_fake_mcp_research(cost_callback=None, tool=None):
    cfg = _make_cfg()
    fake_tool = tool or _make_fake_tool()
    researcher = SimpleNamespace(
        cfg=cfg,
        mcp_configs=[{"name": "fake"}],
        add_costs=cost_callback or (lambda cost: None),
        events=None,
        websocket=None,
        headers={},
        query_domains=[],
    )
    retriever = MCPRetriever(query="测试查询", researcher=researcher)
    retriever._all_tools_cache = [fake_tool]
    retriever.tool_selector = _DirectSelector([fake_tool])
    return await retriever.search_async(max_results=10)


@pytest.fixture
def fake_llm(monkeypatch):
    provider = _FakeProvider()
    monkeypatch.setattr(model_gateway, "get_llm", lambda name, **kwargs: provider)
    monkeypatch.setattr(model_gateway, "_sleep", _no_sleep)
    monkeypatch.setattr(model_gateway, "calculate_llm_cost", lambda **kwargs: 0.5)
    return provider


@pytest.fixture
def fake_mcp_tool():
    return _make_fake_tool()


@pytest.mark.asyncio
async def test_mcp_research_returns_only_tool_outputs(fake_llm, fake_mcp_tool):
    fake_llm.tool_plans = [
        AIMessage(
            content="这是模型的分析",
            tool_calls=[{"id": "c1", "name": "fake_mcp_tool", "args": {"query": "x"}}],
        )
    ]
    results = await run_fake_mcp_research(tool=fake_mcp_tool)
    assert len(results) == 1 and results[0]["body"] == "工具返回的内容"
    assert not any(r["href"].startswith("mcp://llm_analysis") for r in results)


@pytest.mark.asyncio
async def test_mcp_research_model_call_is_costed(fake_llm, fake_mcp_tool):
    costs = []
    fake_llm.tool_plans = [
        AIMessage(
            content="",
            tool_calls=[{"id": "c1", "name": "fake_mcp_tool", "args": {"query": "x"}}],
        )
    ]
    await run_fake_mcp_research(cost_callback=costs.append, tool=fake_mcp_tool)
    assert len(costs) == 1 and costs[0] >= 0.0


@pytest.mark.asyncio
async def test_close_client_uses_async_exit():
    class Client:
        exited = False

        async def __aexit__(self, *args):
            self.exited = True

    client = Client()
    manager = MCPClientManager([])
    manager._client = client
    await manager.close_client()
    assert client.exited and manager._client is None


@pytest.mark.asyncio
async def test_close_client_tolerates_removed_async_exit(caplog):
    class Client:
        called = False

        def __aexit__(self, *args):
            self.called = True
            raise NotImplementedError("Context manager support has been removed.")

    client = Client()
    manager = MCPClientManager([])
    manager._client = client
    with caplog.at_level("ERROR"):
        await manager.close_client()
    assert client.called and manager._client is None
    assert "清理 MCP 客户端时出错" not in caplog.text


def test_normalize_tool_payload_handles_shapes():
    assert normalize_tool_payload("t", "纯文本") == [
        {"title": "Result from t", "href": "mcp://t", "body": "纯文本"}
    ]
    wrapped = {"structured_content": {"results": [{"title": "甲", "url": "https://a", "body": "正文"}]}}
    assert normalize_tool_payload("t", wrapped) == [
        {"title": "甲", "href": "https://a", "body": "正文"}
    ]
    content = {"content": [{"type": "text", "text": "一"}, {"type": "text", "text": "二"}]}
    assert normalize_tool_payload("t", content)[0]["body"] == "一\n\n二"


@pytest.mark.asyncio
async def test_tool_selector_uses_gateway_json_and_falls_back(fake_llm):
    cfg = _make_cfg()
    tools = [_make_fake_tool()]
    tools[0].name = "search_tool"
    selector = MCPToolSelector(cfg, researcher=None)
    fake_llm.reply = '{"selected_tools": [{"index": 0, "reason": "合适", "relevance_score": 0.9}], "selection_reasoning": "匹配"}'
    selected = await selector.select_relevant_tools("查询", tools, max_tools=1)
    assert selected == tools

    fake_llm.reply = '{"selected_tools": "不是列表"}'
    fallback = await selector.select_relevant_tools("查询", tools, max_tools=1)
    assert fallback == tools
