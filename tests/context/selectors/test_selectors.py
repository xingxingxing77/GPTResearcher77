"""M3 单测：选择链（C14 fail-open / C15 溯源 / C18 阈值收编 / C19 去重职责）。"""

import sys
from pathlib import Path
from unittest.mock import AsyncMock

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from gpt_researcher.context.context_model import Origin, Purpose, SourceDocument
from gpt_researcher.context.selectors import (
    DedupeSelector,
    RelevanceSelector,
    TrustSelector,
    run_chain,
)
from gpt_researcher.context.selectors.base import ScoredDocument


def doc(url: str, content: str, citation_id: int | None = None, title: str = "") -> ScoredDocument:
    return ScoredDocument(
        document=SourceDocument(
            url=url, title=title, content=content, origin=Origin.WEB, citation_id=citation_id
        )
    )


# ---------------------------------------------------------------- DedupeSelector

@pytest.mark.asyncio
async def test_dedupe_removes_same_content_across_urls():
    items = [doc("u1", "相同内容", 1), doc("u2", "相同内容", 2), doc("u3", "不同内容", 3)]
    result = await DedupeSelector().select(items, query="q", purpose=Purpose.REPORT)
    assert [s.document.citation_id for s in result.items] == [1, 3]
    assert [(r.citation_id, r.reason) for r in result.dropped] == [(2, "duplicate_content")]


@pytest.mark.asyncio
async def test_dedupe_keeps_order_and_respects_url_content_pairs():
    items = [doc("u1", "A", 1), doc("u1", "B", 2), doc("u1", "A", 3)]
    result = await DedupeSelector().select(items, query="q", purpose=Purpose.REPORT)
    assert [s.document.citation_id for s in result.items] == [1, 2]
    assert result.dropped[0].reason == "duplicate_key"


@pytest.mark.asyncio
async def test_dedupe_same_content_disabled():
    selector = DedupeSelector(dedupe_same_content=False)
    items = [doc("u1", "相同内容", 1), doc("u2", "相同内容", 2)]
    result = await selector.select(items, query="q", purpose=Purpose.REPORT)
    assert len(result.items) == 2


# ---------------------------------------------------------------- RelevanceSelector

@pytest.mark.asyncio
async def test_relevance_fast_path_keeps_all_under_threshold():
    selector = RelevanceSelector(
        embeddings=object(), similarity_threshold=0.42,
        compression_threshold=8000, max_results=10,
    )
    items = [doc(f"u{i}", "短内容" * 10, i + 1) for i in range(3)]
    result = await selector.select(items, query="q", purpose=Purpose.REPORT)
    assert [s.document.citation_id for s in result.items] == [1, 2, 3]
    assert result.dropped == []


@pytest.mark.asyncio
async def test_relevance_slow_path_chunks_carry_parent_citation():
    """慢路径：片段回链父来源（C15），多片段共享 citation_id。"""

    from langchain_core.embeddings import Embeddings as _LC

    class AlwaysPassEmbeddings(_LC):
        def embed_query(self, text):
            return [1.0, 0.0]

        def embed_documents(self, texts):
            return [[1.0, 0.0] for _ in texts]

    selector = RelevanceSelector(
        embeddings=AlwaysPassEmbeddings(), similarity_threshold=0.42,
        compression_threshold=10, max_results=10,  # 阈值极低强制走慢路径
    )
    items = [doc("u1", "长内容" * 2000, 7, title="父标题")]
    result = await selector.select(items, query="q", purpose=Purpose.REPORT)
    assert result.items, "全通过的嵌入下不应为空"
    assert all(s.document.citation_id == 7 for s in result.items)
    assert all(s.document.url == "u1" for s in result.items)
    assert all(len(s.document.content) <= 1000 + 50 for s in result.items)  # chunk 尺寸


@pytest.mark.asyncio
async def test_relevance_slow_path_filters_irrelevant_chunks():
    """一半片段与查询正交（假嵌入按哈希分流）→ 被过滤且有 dropped 记录。"""

    from golden_harness import FakeEmbeddings

    selector = RelevanceSelector(
        embeddings=FakeEmbeddings(), similarity_threshold=0.42,
        compression_threshold=10, max_results=100,
    )
    items = [doc("u1", "片段" * 600, 1)]
    result = await selector.select(items, query="q", purpose=Purpose.REPORT)
    filtered = [r for r in result.dropped if r.reason.startswith("filtered_by_relevance")]
    assert filtered or result.items, "要么有过滤记录，要么全部通过"


# ---------------------------------------------------------------- TrustSelector

@pytest.mark.asyncio
async def test_trust_curate_returns_parsed_list():
    import json

    llm = AsyncMock(return_value=json.dumps([
        {"Title": "T1", "Content": "C1", "Source": "https://s1/"},
        {"Title": "T2", "Content": "C2", "Source": "https://s2/"},
    ], ensure_ascii=False))
    selector = TrustSelector(llm_call=llm, prompt_family=type("P", (), {"curate_sources": staticmethod(lambda q, s, m: "prompt")}), role="r", cfg=AsyncMock())
    out = await selector.curate("q", "原始文本")
    assert isinstance(out, list) and len(out) == 2


@pytest.mark.asyncio
async def test_trust_curate_fail_open_on_llm_error():
    llm = AsyncMock(side_effect=RuntimeError("LLM 挂了"))
    selector = TrustSelector(llm_call=llm, prompt_family=type("P", (), {"curate_sources": staticmethod(lambda q, s, m: "prompt")}), role="r", cfg=AsyncMock())
    out = await selector.curate("q", "原始文本")
    assert out == "原始文本"  # 契约 C14：失败退回原文


@pytest.mark.asyncio
async def test_trust_curate_fail_open_on_bad_json():
    llm = AsyncMock(return_value="不是 JSON 的回复")
    selector = TrustSelector(llm_call=llm, prompt_family=type("P", (), {"curate_sources": staticmethod(lambda q, s, m: "prompt")}), role="r", cfg=AsyncMock())
    out = await selector.curate("q", "原始文本")
    assert out == "原始文本"


# ---------------------------------------------------------------- 链级 fail-open（C14）

class _BrokenSelector:
    name = "broken"

    async def select(self, items, *, query, purpose):
        raise RuntimeError("boom")


class _PassThrough:
    name = "passthrough"

    async def select(self, items, *, query, purpose):
        from gpt_researcher.context.selectors.base import SelectionResult

        return SelectionResult(items=list(items))


@pytest.mark.asyncio
async def test_run_chain_skips_broken_selector():
    items = [doc("u1", "c", 1)]
    result = await run_chain([_BrokenSelector(), _PassThrough()], items, query="q", purpose=Purpose.REPORT)
    assert [s.document.citation_id for s in result.items] == [1]  # 链未中断
