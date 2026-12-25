"""计划 111 任务 4：拼接上下文时同一来源的同一片段只出现一次。"""

from __future__ import annotations

import logging
import random
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "context"))

from golden_harness import (  # noqa: E402
    FakeEmbeddings,
    FakeRetriever,
    RANDOM_SEED,
    SHARED_URL,
    SUB_QUERIES,
    build_web_researcher,
    install_fake_llm,
    reset_loop_fakes,
)

from gpt_researcher.context.context_model import Origin, SourceDocument  # noqa: E402
from gpt_researcher.stages.research_conductor import _chunk_key  # noqa: E402


def test_chunk_key_ignores_irrelevant_fields():
    a = SourceDocument(
        url="u", title="t", content="正文", origin=Origin.WEB, citation_id=3
    )
    b = SourceDocument(
        url="u", title="另一标题", content="正文", origin=Origin.WEB, citation_id=3
    )
    assert _chunk_key(a) == _chunk_key(b)


@pytest.mark.asyncio
async def test_second_sub_query_links_evidence_but_skips_rendered_chunk(
    monkeypatch, caplog
):
    monkeypatch.setenv("MEMORY_ENABLED", "false")
    monkeypatch.setenv("TAVILY_API_KEY", "")
    random.seed(RANDOM_SEED)
    reset_loop_fakes()
    install_fake_llm(monkeypatch)
    FakeRetriever.results_per_query[SUB_QUERIES[0]] = [
        {"href": SHARED_URL, "title": "共用资料：对拍夹具与契约测试"}
    ]
    FakeRetriever.results_per_query[SUB_QUERIES[1]] = [
        {"href": SHARED_URL, "title": "共用资料：对拍夹具与契约测试"}
    ]
    FakeEmbeddings.overrides = {
        "query-anchor": [1.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0],
        SHARED_URL: [1.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0],
    }
    researcher = build_web_researcher(monkeypatch, short_content=False)
    conductor = researcher.research_conductor

    first_text = await conductor._process_sub_query(SUB_QUERIES[0])
    assert SHARED_URL in first_text

    caplog.set_level(logging.INFO)
    caplog.clear()
    second_text = await conductor._process_sub_query(SUB_QUERIES[1])

    assert SHARED_URL not in second_text
    rc = researcher.research_context
    entries = {q.text: q for q in rc.state.sub_queries}
    shared_id = next(d.citation_id for d in rc.sources if d.url == SHARED_URL)
    assert shared_id in entries[SUB_QUERIES[0]].evidence_refs
    assert shared_id in entries[SUB_QUERIES[1]].evidence_refs
    assert "片段已在前面拼入" in caplog.text
    assert "子查询未找到合并上下文" not in caplog.text
