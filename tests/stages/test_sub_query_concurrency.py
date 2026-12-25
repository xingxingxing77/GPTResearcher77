"""计划 113 任务 3：子查询并发上限与 RunContext 配置读取。"""

from __future__ import annotations

import asyncio
from types import SimpleNamespace

import pytest

from gpt_researcher.events import EventBus
from gpt_researcher.stages.research_conductor import ResearchConductor
from gpt_researcher.tools.executor import RunContext


class _Researcher:
    def __init__(self, limit):
        self.cfg = SimpleNamespace(max_sub_query_concurrency=limit)
        self.run_ctx = SimpleNamespace(max_sub_query_concurrency=limit)
        self.session_reuse = None
        self.parent_query = ""
        self.events = EventBus()


async def _collect(limit: int, n: int = 10):
    researcher = _Researcher(limit)
    conductor = ResearchConductor(researcher)
    stats = {"now": 0, "max": 0}
    sub_queries = [f"q{i}" for i in range(n)]

    async def fake_process(sub_query, scraped_data, query_domains):
        stats["now"] += 1
        stats["max"] = max(stats["max"], stats["now"])
        i = int(sub_query[1:])
        await asyncio.sleep(0.015 * ((i * 7) % 5 + 1))
        stats["now"] -= 1
        return f"ctx-{sub_query}"

    conductor._process_sub_query = fake_process
    out = await conductor._collect_sub_query_contexts(
        sub_queries, [], [], ledger_enabled=False
    )
    return stats, out, sub_queries


@pytest.mark.asyncio
async def test_sub_query_concurrency_limit_three_and_order_preserved():
    stats, out, sub_queries = await _collect(limit=3, n=10)
    assert stats["max"] == 3
    assert out == [f"ctx-{q}" for q in sub_queries]


@pytest.mark.asyncio
async def test_sub_query_concurrency_zero_means_unlimited():
    stats, out, sub_queries = await _collect(limit=0, n=10)
    assert stats["max"] == 10
    assert out == [f"ctx-{q}" for q in sub_queries]


def test_run_context_reads_max_sub_query_concurrency_from_cfg():
    assert RunContext.from_researcher(SimpleNamespace(cfg=SimpleNamespace(max_sub_query_concurrency=3))).max_sub_query_concurrency == 3
    assert RunContext.from_researcher(SimpleNamespace(cfg=SimpleNamespace(max_sub_query_concurrency=0))).max_sub_query_concurrency == 0
    assert RunContext.from_researcher(SimpleNamespace(cfg=SimpleNamespace())).max_sub_query_concurrency == 8


@pytest.mark.asyncio
async def test_single_sub_query_runs_multiple_retrievers_concurrently(monkeypatch):
    import threading
    import time
    from types import SimpleNamespace

    from gpt_researcher.tools.adapters import search as search_mod

    lock = threading.Lock()
    stats = {"now": 0, "max": 0}

    class SlowRetriever:
        delay = 0.1
        calls = 0

        def __init__(self, query, query_domains=None, **kwargs):
            self.query = query

        def search(self, max_results=None):
            with lock:
                stats["now"] += 1
                stats["max"] = max(stats["max"], stats["now"])
            time.sleep(self.delay)
            with lock:
                stats["now"] -= 1
            return [{"href": f"https://example.test/{type(self).__name__}"}]

    classes = {}
    for name in ("SlowA", "SlowB", "SlowC"):
        classes[name] = type(name, (SlowRetriever,), {"__module__": __name__})
    monkeypatch.setattr(search_mod, "retriever_class", lambda spec: classes.get(spec.class_name))

    researcher = SimpleNamespace(
        cfg=SimpleNamespace(max_search_results_per_query=5),
        retrievers=[classes["SlowA"], classes["SlowB"], classes["SlowC"]],
        events=EventBus(),
        research_context=None,
        visited_urls=set(),
        headers={},
        query_domains=[],
        websocket=None,
        mcp_configs=[],
        tool_executor=None,
    )
    conductor = ResearchConductor(researcher)
    urls, prefetched, surfaced = await conductor._search_relevant_source_urls("查询")
    assert stats["max"] == 3
    assert prefetched == []
    assert set(urls) == {
        "https://example.test/SlowA",
        "https://example.test/SlowB",
        "https://example.test/SlowC",
    }
    assert set(surfaced) == set(urls)
