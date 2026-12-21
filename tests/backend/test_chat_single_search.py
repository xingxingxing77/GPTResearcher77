"""计划 112 任务 3：追问不再为补元数据重复搜索。"""

from __future__ import annotations

import importlib
from types import SimpleNamespace

import pytest


def _chat_mod():
    return importlib.import_module("backend.chat.chat")


class _Config:
    smart_llm_model = "fake-model"
    smart_llm_provider = "openai"
    llm_kwargs = {}
    smart_token_limit = 65536


class _TavilyStub:
    def __init__(self, raw):
        self.raw = raw
        self.calls = []

    def search(self, query, max_results=5):
        self.calls.append((query, max_results))
        return self.raw


RAW_SEARCH = {
    "results": [
        {
            "title": "来源一",
            "url": "https://example.test/1",
            "content": "长" * 250,
        },
        {
            "title": "来源二",
            "url": "https://example.test/2",
            "content": "短正文",
        },
    ]
}

EXPECTED_METADATA = {
    "tool": "quick_search",
    "query": "问题",
    "search_metadata": {
        "query": "问题",
        "sources": [
            {
                "title": "来源一",
                "url": "https://example.test/1",
                "content": "长" * 200 + "...",
            },
            {
                "title": "来源二",
                "url": "https://example.test/2",
                "content": "短正文",
            },
        ],
    },
}


@pytest.mark.asyncio
async def test_chat_search_metadata_comes_from_single_search(monkeypatch):
    chat = _chat_mod()
    agent = chat.ChatAgentWithMemory.__new__(chat.ChatAgentWithMemory)
    agent.config = _Config()
    agent.search_metadata = None
    agent.tavily_client = _TavilyStub(RAW_SEARCH)
    captured_kwargs = {}

    async def _fake_tools(**kwargs):
        captured_kwargs.update(kwargs)
        # 模拟统一循环真实执行一次 search_tool：调用 quick_search，再把原始返回交给回调。
        agent.quick_search("问题")
        on_tool_result = kwargs.get("on_tool_result")
        if on_tool_result is not None:
            on_tool_result("search_tool", {"query": "问题"}, RAW_SEARCH)
        return "工具回答", [
            {
                "tool": "search_tool",
                "args": {"query": "问题"},
                "call_id": "c1",
                "result": "搜索结果摘要",
            }
        ]

    monkeypatch.setattr(chat, "create_chat_completion_with_tools", _fake_tools)

    response, metadata = await agent.process_chat_completion(
        [{"role": "user", "content": "问题"}]
    )

    assert response == "工具回答"
    assert len(agent.tavily_client.calls) == 1
    assert "on_tool_result" in captured_kwargs
    assert metadata == [EXPECTED_METADATA]
    assert agent.search_metadata == EXPECTED_METADATA["search_metadata"]


def test_search_metadata_from_result_handles_errors(monkeypatch):
    chat = _chat_mod()
    agent = chat.ChatAgentWithMemory.__new__(chat.ChatAgentWithMemory)
    agent.search_metadata = None

    missing = agent._search_metadata_from_result(
        "q", {"error": "网络搜索不可用：未配置 TAVILY_API_KEY", "results": []}
    )
    assert missing == {
        "query": "q",
        "sources": [],
        "error": "网络搜索不可用：未配置 TAVILY_API_KEY",
    }
    failed = agent._search_metadata_from_result(
        "q", {"error": "网络搜索失败，请稍后重试。", "results": []}
    )
    assert failed == {"error": "网络搜索失败，请稍后重试。", "results": []}


@pytest.mark.asyncio
async def test_process_chat_completion_through_unified_loop(monkeypatch):
    from langchain_core.messages import AIMessage

    from gpt_researcher.tools import model_gateway

    chat = _chat_mod()
    state = {"tool_calls": 0, "plain_calls": 0}

    class _BoundLLM:
        def bind_tools(self, tools, **kwargs):
            return self

        async def ainvoke(self, messages, **kwargs):
            state["tool_calls"] += 1
            return AIMessage(
                content="",
                tool_calls=[{"id": "c1", "name": "search_tool", "args": {"query": "问题"}}],
            )

    class _Provider:
        last_response_metadata = {}
        last_usage_metadata = {}

        def __init__(self):
            self.llm = _BoundLLM()

        async def get_chat_response(self, messages, stream, websocket=None, **kwargs):
            state["plain_calls"] += 1
            return "基于搜索的回答"

    provider = _Provider()
    monkeypatch.setattr(model_gateway, "get_llm", lambda name, **kwargs: provider)
    monkeypatch.setattr(model_gateway, "calculate_llm_cost", lambda **kwargs: 0.0)

    agent = chat.ChatAgentWithMemory.__new__(chat.ChatAgentWithMemory)
    agent.config = _Config()
    agent.search_metadata = None
    agent.tavily_client = _TavilyStub(RAW_SEARCH)

    response, metadata = await agent.process_chat_completion(
        [{"role": "user", "content": "问题"}]
    )

    assert response == "基于搜索的回答"
    assert state == {"tool_calls": 1, "plain_calls": 1}
    assert len(agent.tavily_client.calls) == 1
    assert metadata == [EXPECTED_METADATA]

