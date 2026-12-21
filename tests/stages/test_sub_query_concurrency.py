"""计划 113 任务 3：子查询并发上限与 RunContext 配置读取。"""

from __future__ import annotations

import asyncio
from types import SimpleNamespace

import pytest

from gpt_researcher.events import EventBus
from gpt_researcher.stages.researcher import ResearchConductor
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
