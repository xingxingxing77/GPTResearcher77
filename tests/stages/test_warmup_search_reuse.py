"""计划 114 任务 5：预热搜索结果复用（SearchCache）。"""

from __future__ import annotations

import random
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "context"))

from golden_harness import (  # noqa: E402
    FakeRetriever,
    ORIGINAL_QUERY,
    RANDOM_SEED,
    SUB_QUERIES,
    build_web_researcher,
    install_fake_llm,
    reset_loop_fakes,
)
from gpt_researcher.tools.adapters.search import SearchTool  # noqa: E402
from gpt_researcher.tools.contract import ToolCall, ToolResult, ToolStatus  # noqa: E402
from gpt_researcher.tools.executor import SearchCache  # noqa: E402
from gpt_researcher.tools.registry import (  # noqa: E402
    RetrieverSpec,
    retriever_caps,
    retriever_name,
)


async def _run_research(monkeypatch):
    monkeypatch.setenv("MEMORY_ENABLED", "false")
    monkeypatch.setenv("TAVILY_API_KEY", "")
    random.seed(RANDOM_SEED)
    reset_loop_fakes()
    install_fake_llm(monkeypatch)
    researcher = build_web_researcher(monkeypatch)
    await researcher.conduct_research()
    return researcher


@pytest.mark.asyncio
async def test_original_query_warmup_result_is_reused(monkeypatch):
    researcher = await _run_research(monkeypatch)
    assert FakeRetriever.calls_per_query[ORIGINAL_QUERY] == 1
    assert FakeRetriever.calls_per_query[SUB_QUERIES[0]] == 1
    assert FakeRetriever.calls_per_query[SUB_QUERIES[1]] == 1

    cache = researcher.run_ctx.search_cache
    assert isinstance(cache, SearchCache) and len(cache.entries) == 1
    cached_result = next(iter(cache.entries.values()))
    assert isinstance(cached_result, ToolResult)
    assert cached_result.meta.get("urls") == ["https://docs.example.com/golden-4"]
    assert cached_result.meta.get("prefetched") == []

    conductor = researcher.research_conductor
    ctx = conductor._tool_context([])
    spec = RetrieverSpec(
        name=retriever_name(FakeRetriever),
        import_path=FakeRetriever.__module__,
        class_name=FakeRetriever.__name__,
        caps=retriever_caps(FakeRetriever),
    )
    call = ToolCall(
        tool=f"search.{spec.name}",
        args={
            "query": ORIGINAL_QUERY,
            "query_domains": [],
            "max_results": researcher.cfg.max_search_results_per_query,
        },
    )
    hit = await SearchTool(spec).run(call, ctx)
    assert hit.cached is True
    assert FakeRetriever.calls_per_query[ORIGINAL_QUERY] == 1


@pytest.mark.asyncio
async def test_different_query_or_other_retriever_does_not_hit_cache(monkeypatch):
    researcher = await _run_research(monkeypatch)
    conductor = researcher.research_conductor
    ctx = conductor._tool_context([])
    max_results = researcher.cfg.max_search_results_per_query

    spec = RetrieverSpec(
        name=retriever_name(FakeRetriever),
        import_path=FakeRetriever.__module__,
        class_name=FakeRetriever.__name__,
        caps=retriever_caps(FakeRetriever),
    )
    different_query = ORIGINAL_QUERY + "吗"
    await SearchTool(spec).run(
        ToolCall(
            tool=f"search.{spec.name}",
            args={
                "query": different_query,
                "query_domains": [],
                "max_results": max_results,
            },
        ),
        ctx,
    )
    assert FakeRetriever.calls_per_query[different_query] == 1

    other_spec = RetrieverSpec(
        name="second",
        import_path=FakeRetriever.__module__,
        class_name=FakeRetriever.__name__,
        caps=retriever_caps(FakeRetriever),
    )
    await SearchTool(other_spec).run(
        ToolCall(
            tool="search.second",
            args={
                "query": ORIGINAL_QUERY,
                "query_domains": [],
                "max_results": max_results,
            },
        ),
        ctx,
    )
    assert FakeRetriever.calls_per_query[ORIGINAL_QUERY] == 2


def test_search_cache_returns_copy_marked_cached():
    cache = SearchCache()
    key = cache.key(
        "search.a",
        {"query": "q", "query_domains": ["x.com"], "max_results": 5},
    )
    original = ToolResult(
        status=ToolStatus.OK,
        raw=[{"href": "https://a"}],
        meta={"urls": ["https://a"], "prefetched": []},
    )
    cache.put(key, original)
    hit = cache.get(key)
    assert hit is not original and hit.cached is True
    assert hit.raw == original.raw and hit.meta == original.meta
    assert cache.get(cache.key("search.a", {"query": "q2", "query_domains": ["x.com"], "max_results": 5})) is None
    assert cache.get(cache.key("search.b", {"query": "q", "query_domains": ["x.com"], "max_results": 5})) is None
