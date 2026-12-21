"""计划 111 任务 2：抓取协调器单飞与缓存测试。"""

from __future__ import annotations

import asyncio

import pytest

from gpt_researcher.events import EventBus
from gpt_researcher.stages.fetch_coordinator import FetchCoordinator


@pytest.mark.asyncio
async def test_same_url_fetched_once_and_shared():
    calls = []

    async def browse(urls):
        calls.append(list(urls))
        return [{"url": u, "raw_content": "c" * 200} for u in urls]

    fc = FetchCoordinator(browse, events=EventBus())
    a, b = await asyncio.gather(fc.fetch("https://x/1"), fc.fetch("https://x/1"))
    assert calls == [["https://x/1"]]
    assert a == b and a["url"] == "https://x/1"
    assert fc.stats() == {"fetched": 1, "shared": 1, "failed": 0}


@pytest.mark.asyncio
async def test_failed_fetch_is_remembered_and_not_retried():
    calls = []

    async def browse(urls):
        calls.append(list(urls))
        return []

    fc = FetchCoordinator(browse, events=EventBus())
    assert await fc.fetch("https://x/1") is None
    assert await fc.fetch("https://x/1") is None
    assert len(calls) == 1 and fc.stats()["failed"] == 1


@pytest.mark.asyncio
async def test_browse_exception_becomes_none_not_raise():
    async def boom(urls):
        raise RuntimeError("网络断了")

    assert await FetchCoordinator(boom, events=EventBus()).fetch("https://x/1") is None


@pytest.mark.asyncio
async def test_disabled_coordinator_bypasses_cache():
    calls = []

    async def browse(urls):
        calls.append(list(urls))
        return [{"url": u, "raw_content": "c"} for u in urls]

    fc = FetchCoordinator(browse, events=EventBus(), enabled=False)
    first = await fc.fetch("https://x/1")
    second = await fc.fetch("https://x/1")
    assert len(calls) == 2
    assert first == second
    assert fc.stats()["shared"] == 0
