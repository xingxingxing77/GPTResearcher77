"""计划 114 任务 4：MCP 预热与规划同时进行。"""

from __future__ import annotations

import asyncio
import time
from types import SimpleNamespace

import pytest

from gpt_researcher.events import EventBus
from gpt_researcher.stages.research_conductor import ResearchConductor


class _Researcher:
    def __init__(self):
        self.cfg = SimpleNamespace()
        self.query = "测试查询"
        self.report_type = "research_report"
        self.parent_query = ""
        self.events = EventBus()
        self.episodic_memory = None
        self.retrievers = [_DummyRetriever]
        self.research_context = SimpleNamespace(
            state=SimpleNamespace(core_query="测试查询"),
            set_facets=lambda *a, **k: None,
            record_plan_coverage_meta=lambda *a, **k: None,
            record_sub_query=lambda *a, **k: None,
            derive_facet_evidence=lambda *a, **k: None,
        )
        self.mcp_ready = False

        class _MultiSource:
            async def ensure_cache(inner_self, query):
                started = time.monotonic()
                await asyncio.sleep(0.05)
                self.mcp_ready = True
                intervals["mcp"].append((started, time.monotonic()))

        self.multi_source = _MultiSource()


class _DummyRetriever:
    pass


intervals = {"mcp": [], "plan": []}


@pytest.mark.asyncio
async def test_mcp_warmup_overlaps_planning_and_is_ready_before_collect():
    intervals["mcp"].clear()
    intervals["plan"].clear()
    researcher = _Researcher()
    conductor = ResearchConductor(researcher)

    async def fake_plan(query, query_domains=None):
        started = time.monotonic()
        await asyncio.sleep(0.05)
        intervals["plan"].append((started, time.monotonic()))
        return ["子查询一"]

    collected = {}

    async def fake_collect(sub_queries, scraped_data, query_domains, ledger_enabled):
        collected["mcp_ready"] = researcher.mcp_ready
        collected["sub_queries"] = list(sub_queries)
        return ["上下文一"]

    conductor.plan_research = fake_plan
    conductor._collect_sub_query_contexts = fake_collect
    context = await conductor._get_context_by_web_search("测试查询")
    assert context == "上下文一"
    assert collected["mcp_ready"] is True
    assert collected["sub_queries"] == ["子查询一", "测试查询"]
    (m0, m1), (p0, p1) = intervals["mcp"][0], intervals["plan"][0]
    assert m0 < p1 and p0 < m1
