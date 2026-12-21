"""计划 111 任务 3：抓取结果给所有搜到它的子查询共用（主流程）。"""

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
    SHARED_URL,
    SUB_QUERIES,
    build_web_researcher,
    install_fake_llm,
    reset_loop_fakes,
)


async def _run_flow(monkeypatch, *, shared: bool, fetch_sharing: str | None = "on"):
    monkeypatch.setenv("MEMORY_ENABLED", "false")
    monkeypatch.setenv("TAVILY_API_KEY", "")
    if fetch_sharing is None:
        monkeypatch.delenv("FETCH_SHARING", raising=False)
    else:
        monkeypatch.setenv("FETCH_SHARING", fetch_sharing)
    random.seed(RANDOM_SEED)
    reset_loop_fakes()
    install_fake_llm(monkeypatch)
    if shared:
        FakeRetriever.results_per_query[SUB_QUERIES[0]] = [
            {"href": SHARED_URL, "title": "共用资料：对拍夹具与契约测试"},
            {"href": "https://docs.example.com/golden-2", "title": "确定性测试要点"},
        ]
        FakeRetriever.results_per_query[SUB_QUERIES[1]] = [
            {"href": SHARED_URL, "title": "共用资料：对拍夹具与契约测试"},
            {"href": "https://docs.example.com/golden-3", "title": "契约测试实践"},
        ]
    researcher = build_web_researcher(monkeypatch, short_content=False)
    calls: list[list[str]] = []
    patched_browse = researcher.scraper_manager.browse_urls

    async def recording_browse(urls):
        calls.append(list(urls))
        return await patched_browse(urls)

    monkeypatch.setattr(researcher.scraper_manager, "browse_urls", recording_browse)
    await researcher.conduct_research()
    return researcher, calls


def _snapshot(researcher):
    rc = researcher.research_context
    return {
        "context": researcher.context,
        "sub_queries": [(q.text, list(q.evidence_refs)) for q in rc.state.sub_queries],
        "sources": [
            (s.citation_id, s.url, s.title, s.content) for s in rc.sources
        ],
        "visited_urls": sorted(researcher.visited_urls),
    }


@pytest.mark.asyncio
async def test_common_link_fetched_once_and_linked_to_both_sub_queries(monkeypatch):
    researcher, calls = await _run_flow(monkeypatch, shared=True)
    flat = [url for batch in calls for url in batch]
    assert len(calls) == len(set(flat)) == 4
    assert all(len(batch) == 1 for batch in calls)
    assert flat.count(SHARED_URL) == 1

    rc = researcher.research_context
    entries = {q.text: q for q in rc.state.sub_queries}
    shared_id = next(d.citation_id for d in rc.sources if d.url == SHARED_URL)
    assert shared_id in entries[SUB_QUERIES[0]].evidence_refs
    assert shared_id in entries[SUB_QUERIES[1]].evidence_refs
    assert set(researcher.visited_urls) == {
        SHARED_URL,
        "https://docs.example.com/golden-2",
        "https://docs.example.com/golden-3",
        "https://docs.example.com/golden-4",
    }


@pytest.mark.asyncio
async def test_disjoint_links_match_legacy_behavior(monkeypatch):
    on_researcher, _ = await _run_flow(monkeypatch, shared=False, fetch_sharing="on")
    on_snap = _snapshot(on_researcher)
    off_researcher, off_calls = await _run_flow(
        monkeypatch, shared=False, fetch_sharing="off"
    )
    off_snap = _snapshot(off_researcher)
    assert on_snap == off_snap
    # FETCH_SHARING=off 仍走原来的一次批量 browse_urls
    assert any(len(batch) > 1 for batch in off_calls)
    assert set(on_researcher.visited_urls) == {
        "https://docs.example.com/golden-1",
        "https://docs.example.com/golden-2",
        "https://docs.example.com/golden-3",
        "https://docs.example.com/golden-4",
    }
    assert ORIGINAL_QUERY in [q.text for q in on_researcher.research_context.state.sub_queries]
