"""计划 107 任务 4：搜索、抓取、记忆三类适配器。"""

from __future__ import annotations

import threading
from types import SimpleNamespace

import pytest

from gpt_researcher.context.context_model import Origin
from gpt_researcher.tools.adapters.fetch import FetchTool
from gpt_researcher.tools.adapters.memory import MemoryRecallTool, MemoryWriteTool
from gpt_researcher.tools.adapters.search import SearchTool
from gpt_researcher.tools.contract import Caps, ToolCall, ToolStatus
from gpt_researcher.tools.executor import RunContext
from gpt_researcher.tools.registry import RetrieverSpec


class _FakeRetriever:
    hits: list = [{"href": "https://a.test/1", "title": "甲", "body": "摘要一"}]
    error: Exception | None = None
    last_error = None
    seen_threads: list = []
    seen_kwargs: list = []

    def __init__(self, query, **kwargs):
        type(self).seen_kwargs.append(kwargs)
        if type(self).error is not None:
            raise type(self).error
        self.query = query

    def search(self, max_results=None):
        type(self).seen_threads.append(threading.current_thread() is not threading.main_thread())
        self.last_error = type(self).last_error
        return list(type(self).hits)


class _MCPFakeRetriever(_FakeRetriever):
    pass


def _spec(cls, name="fake", caps=Caps()):
    return RetrieverSpec(
        name=name,
        import_path=cls.__module__,
        class_name=cls.__name__,
        caps=caps,
    )


def _ctx(owner=None):
    return RunContext(
        cfg=SimpleNamespace(max_search_results_per_query=5),
        headers={"k": "v"},
        query_domains=["example.com"],
        owner=owner,
    )


@pytest.fixture(autouse=True)
def _reset_fake():
    _FakeRetriever.hits = [{"href": "https://a.test/1", "title": "甲", "body": "摘要一"}]
    _FakeRetriever.error = None
    _FakeRetriever.last_error = None
    _FakeRetriever.seen_threads = []
    _FakeRetriever.seen_kwargs = []
    yield


@pytest.mark.asyncio
async def test_search_ok_urls_order_and_thread():
    _FakeRetriever.hits = [
        {"href": "https://a.test/1", "title": "甲", "body": "摘要一"},
        {"href": "https://b.test/2", "title": "乙", "body": "摘要二"},
    ]
    tool = SearchTool(_spec(_FakeRetriever))
    result = await tool.run(
        ToolCall(tool=tool.name, args={"query": "q", "query_domains": ["example.com"], "max_results": 5}),
        _ctx(),
    )
    assert result.status is ToolStatus.OK
    assert result.meta["urls"] == ["https://a.test/1", "https://b.test/2"]
    assert result.meta["prefetched"] == []
    assert _FakeRetriever.seen_threads == [True]


@pytest.mark.asyncio
async def test_search_empty_and_failed():
    _FakeRetriever.hits = []
    tool = SearchTool(_spec(_FakeRetriever))
    empty = await tool.run(ToolCall(tool=tool.name, args={"query": "q"}), _ctx())
    assert empty.status is ToolStatus.EMPTY

    _FakeRetriever.error = RuntimeError("boom")
    failed = await tool.run(ToolCall(tool=tool.name, args={"query": "q"}), _ctx())
    assert failed.status is ToolStatus.FAILED and failed.error_type == "RuntimeError"


@pytest.mark.asyncio
async def test_search_splits_full_content_hits_and_records_last_error():
    _FakeRetriever.hits = [
        {"url": "https://full.test/1", "raw_content": "x" * 101, "title": "全文"},
        {"url": "https://full.test/2", "raw_content": "x" * 100, "title": "太短"},
        {"href": "https://plain.test/3", "body": "摘要"},
        {"title": "没有链接", "body": "丢弃"},
    ]
    _FakeRetriever.last_error = {"type": "RuntimeError", "message": "模拟失败", "status": 500}
    sources = []
    owner = SimpleNamespace(add_research_sources=lambda items: sources.extend(items))
    tool = SearchTool(_spec(_FakeRetriever))
    result = await tool.run(ToolCall(tool=tool.name, args={"query": "q"}), _ctx(owner))
    assert [item["url"] for item in result.meta["prefetched"]] == ["https://full.test/1"]
    assert result.meta["urls"] == ["https://full.test/2", "https://plain.test/3"]
    assert result.meta["last_error"] == {"type": "RuntimeError", "message": "模拟失败", "status": 500}
    assert sources == [{"url": "https://full.test/1"}]
    assert result.status is ToolStatus.OK


@pytest.mark.asyncio
async def test_search_needs_run_context_passes_owner_and_context():
    owner = SimpleNamespace()
    tool = SearchTool(
        _spec(_MCPFakeRetriever, name="mcp", caps=Caps(needs_run_context=True, rate_class="mcp"))
    )
    await tool.run(
        ToolCall(tool=tool.name, args={"query": "q", "query_domains": ["example.com"], "max_results": 5}),
        _ctx(owner),
    )
    kwargs = _FakeRetriever.seen_kwargs[-1]
    assert kwargs["researcher"] is owner
    assert kwargs["headers"] == {"k": "v"}
    assert kwargs["query_domains"] == ["example.com"]
    assert "websocket" in kwargs


@pytest.mark.asyncio
async def test_fetch_tool_calls_browse_urls():
    calls = []

    async def browse(urls):
        calls.append(urls)
        return [{"url": u, "raw_content": "c"} for u in urls]

    owner = SimpleNamespace(scraper_manager=SimpleNamespace(browse_urls=browse))
    tool = FetchTool()
    result = await tool.run(ToolCall(tool=tool.name, args={"urls": ["https://a.test"]}), _ctx(owner))
    assert calls == [["https://a.test"]]
    assert result.status is ToolStatus.OK and result.raw == [{"url": "https://a.test", "raw_content": "c"}]


@pytest.mark.asyncio
async def test_memory_tools():
    from gpt_researcher.context.context_model import SourceDocument

    docs = [SourceDocument(url="m://1", title="记忆", content="内容", origin=Origin.MEMORY)]
    seen = []

    async def recall(query):
        seen.append(query)
        return SimpleNamespace(documents=list(docs), gaps=["缺"])

    async def write_run(snapshot):
        seen.append(snapshot)
        return "ok"

    owner = SimpleNamespace(episodic_memory=SimpleNamespace(recall=recall, write_run=write_run))
    recall_tool = MemoryRecallTool()
    r = await recall_tool.run(ToolCall(tool=recall_tool.name, args={"query": "q"}), _ctx(owner))
    assert r.status is ToolStatus.OK and r.items == docs and r.raw.gaps == ["缺"]

    write_tool = MemoryWriteTool()
    w = await write_tool.run(ToolCall(tool=write_tool.name, args={"snapshot": {"run_id": "x"}}), _ctx(owner))
    assert w.status is ToolStatus.OK and w.raw == "ok"
    assert seen == ["q", {"run_id": "x"}]


@pytest.mark.asyncio
async def test_memory_recall_empty_when_no_documents():
    async def recall(query):
        return SimpleNamespace(documents=[], gaps=[])

    owner = SimpleNamespace(episodic_memory=SimpleNamespace(recall=recall))
    tool = MemoryRecallTool()
    r = await tool.run(ToolCall(tool=tool.name, args={"query": "q"}), _ctx(owner))
    assert r.status is ToolStatus.EMPTY
