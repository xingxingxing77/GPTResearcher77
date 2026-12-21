"""计划 114 任务 3：长期记忆召回与检索同时进行。"""

from __future__ import annotations

import asyncio
import sys
import time
from pathlib import Path
from types import SimpleNamespace

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "context"))

from golden_harness import build_web_researcher  # noqa: E402


def _make_researcher(monkeypatch):
    monkeypatch.setenv("MEMORY_ENABLED", "false")
    monkeypatch.setenv("TAVILY_API_KEY", "")
    return build_web_researcher(monkeypatch)


@pytest.mark.asyncio
async def test_memory_recall_overlaps_first_retrieval(monkeypatch):
    intervals = {"recall": [], "search": []}

    class SlowMemory:
        async def recall(self, query):
            started = time.monotonic()
            await asyncio.sleep(0.05)
            intervals["recall"].append((started, time.monotonic()))
            return SimpleNamespace(documents=[], gaps=[])

        async def write_run(self, snapshot):
            return None

    researcher = _make_researcher(monkeypatch)
    researcher.episodic_memory = SlowMemory()

    async def fake_search(query, scraped_data=None, query_domains=None):
        started = time.monotonic()
        await asyncio.sleep(0.05)
        intervals["search"].append((started, time.monotonic()))
        return "检索上下文"

    researcher.research_conductor._get_context_by_web_search = fake_search
    context = await researcher.conduct_research()
    assert context == "检索上下文"
    (r0, r1), (s0, s1) = intervals["recall"][0], intervals["search"][0]
    assert r0 < s1 and s0 < r1


@pytest.mark.asyncio
async def test_memory_recall_exception_does_not_break_research(monkeypatch):
    class BrokenMemory:
        async def recall(self, query):
            raise RuntimeError("召回失败")

        async def write_run(self, snapshot):
            return None

    researcher = _make_researcher(monkeypatch)
    researcher.episodic_memory = BrokenMemory()

    async def fake_search(query, scraped_data=None, query_domains=None):
        return "仍能完成研究"

    researcher.research_conductor._get_context_by_web_search = fake_search
    assert await researcher.conduct_research() == "仍能完成研究"
