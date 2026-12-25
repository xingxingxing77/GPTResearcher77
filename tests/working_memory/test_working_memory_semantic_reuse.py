"""plan/95：缺口语义复用单测。"""

from __future__ import annotations

import asyncio
from types import SimpleNamespace

from gpt_researcher.config.variables.default import DEFAULT_CONFIG
from gpt_researcher.context.context_model import Origin, SourceDocument
from gpt_researcher.context.research_context import ResearchContext
from gpt_researcher.context.semantic_reuse import (
    SEMANTIC_REUSE_CHUNK_CHARS,
    SEMANTIC_REUSE_MAX_CHUNKS,
    SEMANTIC_REUSE_MAX_EVIDENCE,
    SEMANTIC_REUSE_MAX_GAPS,
    SEMANTIC_REUSE_MIN_SIMILARITY,
    chunk_evidence_text,
    chunk_is_negative,
    cosine_similarity,
    entity_overlap,
    pick_best_semantic_match,
)
from gpt_researcher.stages.research_conductor import ResearchConductor


def _doc(url: str, title: str, content: str) -> SourceDocument:
    return SourceDocument(url=url, title=title, content=content, origin=Origin.WEB)


# ------------------------------------------------------------------ 纯函数


def test_chunk_evidence_text_limits() -> None:
    text = "；".join(["句子" * 80 for _ in range(5)])
    chunks = chunk_evidence_text(text)
    assert chunks
    assert len(chunks) <= SEMANTIC_REUSE_MAX_CHUNKS
    assert all(len(chunk) <= SEMANTIC_REUSE_CHUNK_CHARS for chunk in chunks)
    assert chunk_evidence_text("") == []


def test_entity_overlap_and_question_words() -> None:
    assert entity_overlap("alpha question", "Alpha document body")
    assert entity_overlap("珉岫菌草培育社是什么情况", "珉岫菌草培育社的台账记录")
    assert not entity_overlap("什么 多少 怎么", "什么 多少 怎么")
    assert not entity_overlap("unrelated topic", "alpha document")


def test_chunk_is_negative() -> None:
    assert chunk_is_negative("记录明确不讨论电费计费方式", "每月电费标准")
    assert not chunk_is_negative("电费按每度计费标准执行", "每月电费标准")
    assert not chunk_is_negative("没有其他内容", "每月电费标准")


def test_cosine_similarity_bounds() -> None:
    assert cosine_similarity([1, 0], [1, 0]) == 1.0
    assert cosine_similarity([1, 0], [0, 1]) == 0.0
    assert cosine_similarity([], [1]) == 0.0


def test_pick_best_semantic_match_threshold_entity_negative() -> None:
    candidates = [
        {
            "citation_id": 1,
            "url": "u1",
            "title": "alpha target",
            "text": "alpha target answer",
            "entity_text": "alpha target alpha target answer",
            "chunks": ["alpha target answer"],
            "vectors": [[1.0, 0.0]],
        },
        {
            "citation_id": 2,
            "url": "u2",
            "title": "alpha negative",
            "text": "alpha 不讨论电费",
            "entity_text": "alpha negative alpha 不讨论电费",
            "chunks": ["alpha 不讨论电费"],
            "vectors": [[1.0, 0.0]],
        },
    ]
    match = pick_best_semantic_match("alpha question", [1.0, 0.0], candidates, threshold=0.62)
    assert match is not None and match["citation_id"] == 1
    assert pick_best_semantic_match("alpha 电费", [1.0, 0.0], candidates, threshold=0.62)["citation_id"] == 1
    assert pick_best_semantic_match("unrelated", [1.0, 0.0], candidates, threshold=0.62) is None
    assert pick_best_semantic_match("alpha", [0.1, 0.5], candidates, threshold=0.62) is None


def test_semantic_switch_default_on() -> None:
    assert DEFAULT_CONFIG["WORKING_MEMORY_LEDGER_SEMANTIC"] is True
    assert SEMANTIC_REUSE_MAX_GAPS == 5
    assert SEMANTIC_REUSE_MAX_EVIDENCE == 20


# ------------------------------------------------------------------ 研究流程语义复用


class _FakeEmbeddings:
    def __init__(self, mode: str = "match") -> None:
        self.mode = mode
        self.calls = 0
        self.texts: list[str] = []

    def embed_documents(self, texts):
        self.calls += 1
        self.texts.extend(list(texts))
        if self.mode == "fail":
            raise RuntimeError("embedding down")
        if self.mode == "timeout":
            import time

            time.sleep(0.2)
        if self.mode == "wrong_size":
            return [[1.0, 0.0] for _ in texts[:-1]]
        vectors = []
        for text in texts:
            lowered = str(text).lower()
            if "alias" in lowered:
                vectors.append([1.0, 0.0, 0.0])
            else:
                vectors.append([0.0, 1.0, 0.0])
        return vectors


class _FakeMemory:
    def __init__(self, embeddings: _FakeEmbeddings) -> None:
        self._embeddings = embeddings

    def get_embeddings(self):
        return self._embeddings


def _make_conductor(
    embeddings: _FakeEmbeddings | None = None,
    enabled: bool = True,
):
    rc = ResearchContext(core_query="query")
    fake_embeddings = embeddings or _FakeEmbeddings()
    rc._deps = SimpleNamespace(
        memory=_FakeMemory(fake_embeddings),
        trace_sink=None,
        cfg=None,
        verbose=False,
        role=None,
        websocket=None,
        cost_callback=None,
        kwargs={},
        prompt_family=None,
    )
    researcher = SimpleNamespace(
        research_context=rc,
        cfg=SimpleNamespace(working_memory_ledger_semantic=enabled),
    )
    conductor = ResearchConductor(researcher)
    return conductor, rc, fake_embeddings


def _seed_evidence(rc: ResearchContext) -> tuple[SourceDocument, int]:
    doc = _doc("https://example.test/target", "alias doc", "alias target answer content")
    added = rc.observe([doc])
    source = added[0]
    entry = rc.begin_sub_query("first query")
    rc.link_evidence(entry.query_id, [source])
    rc.finish_sub_query("first query", "done")
    return source, source.citation_id


def _seed_gap(rc: ResearchContext, query: str = "alias question"):
    entry = rc.begin_sub_query(query)
    rc.finish_sub_query(query, "done", retriever_error_signal=True)
    assert entry.zero_reason == "no_evidence"
    return entry


def test_conductor_semantic_reuse_rescues_gap() -> None:
    conductor, rc, fake_embeddings = _make_conductor()
    source, citation_id = _seed_evidence(rc)
    entry = _seed_gap(rc)

    results = asyncio.run(
        conductor._apply_semantic_gap_reuse(
            ["first query", "alias question"], ["first context", ""]
        )
    )
    assert "alias target answer content" in results[1]
    assert entry.recovered_by == "ledger_semantic"
    assert entry.zero_reason == ""
    assert citation_id in entry.evidence_refs
    assert fake_embeddings.calls == 1
    meta = rc.semantic_reuse_meta
    assert meta["enabled"] is True
    assert meta["gaps"] == 1
    assert len(meta["recovered"]) == 1
    assert meta["recovered"][0]["citation_id"] == citation_id
    snapshot = rc.export_task_memory(research_id="r1")
    assert snapshot["semantic_reuse"]["gaps"] == 1
    assert snapshot["sub_queries"][-1]["recovered_by"] == "ledger_semantic"


def test_conductor_semantic_reuse_keeps_gap_when_no_match() -> None:
    conductor, rc, _ = _make_conductor()
    _seed_evidence(rc)
    entry = _seed_gap(rc, "missing question")

    results = asyncio.run(
        conductor._apply_semantic_gap_reuse(
            ["first query", "missing question"], ["first context", ""]
        )
    )
    assert results[1] == ""
    assert entry.zero_reason == "no_evidence"
    assert entry.recovered_by == ""
    meta = rc.semantic_reuse_meta
    assert meta["recovered"] == []


def test_conductor_semantic_reuse_normal_path_no_embedding() -> None:
    conductor, rc, fake_embeddings = _make_conductor()
    _seed_evidence(rc)

    async def run() -> None:
        results = await conductor._apply_semantic_gap_reuse(["first query"], ["first context"])
        assert results == ["first context"]

    asyncio.run(run())
    assert fake_embeddings.calls == 0
    meta = rc.semantic_reuse_meta
    assert meta["gaps"] == 0
    assert meta["embedded_texts"] == 0
    assert meta["recovered"] == []


def test_conductor_semantic_reuse_disabled_switch() -> None:
    conductor, rc, fake_embeddings = _make_conductor(enabled=False)
    _seed_evidence(rc)
    entry = _seed_gap(rc)

    results = asyncio.run(
        conductor._apply_semantic_gap_reuse(
            ["first query", "alias question"], ["first context", ""]
        )
    )
    assert results == ["first context", ""]
    assert entry.zero_reason == "no_evidence"
    assert entry.recovered_by == ""
    assert fake_embeddings.calls == 0
    meta = rc.semantic_reuse_meta
    assert meta["enabled"] is False
    assert meta["failed_reason"] == "disabled"


def test_conductor_semantic_reuse_embedding_failure_and_timeout_fail_open() -> None:
    for mode, expected_reason in (("fail", "RuntimeError"), ("timeout", "embedding_timeout"), ("wrong_size", "RuntimeError")):
        conductor, rc, _ = _make_conductor(embeddings=_FakeEmbeddings(mode=mode))
        _seed_evidence(rc)
        entry = _seed_gap(rc)
        if mode == "timeout":
            import gpt_researcher.stages.research_conductor as researcher_module

            original = researcher_module.SEMANTIC_REUSE_TIMEOUT_S
            researcher_module.SEMANTIC_REUSE_TIMEOUT_S = 0.01
            try:
                results = asyncio.run(
                    conductor._apply_semantic_gap_reuse(
                        ["first query", "alias question"], ["first context", ""]
                    )
                )
            finally:
                researcher_module.SEMANTIC_REUSE_TIMEOUT_S = original
        else:
            results = asyncio.run(
                conductor._apply_semantic_gap_reuse(
                    ["first query", "alias question"], ["first context", ""]
                )
            )
        assert results == ["first context", ""]
        assert entry.zero_reason == "no_evidence"
        assert entry.recovered_by == ""
        meta = rc.semantic_reuse_meta
        assert meta["failed_reason"] == expected_reason
        assert meta["recovered"] == []


def test_conductor_semantic_reuse_gap_cap() -> None:
    conductor, rc, _ = _make_conductor()
    _seed_evidence(rc)
    queries = [f"alias question {i}" for i in range(SEMANTIC_REUSE_MAX_GAPS + 1)]
    entries = []
    for query in queries:
        entry = rc.begin_sub_query(query)
        rc.finish_sub_query(query, "done", retriever_error_signal=True)
        entries.append(entry)
    results = asyncio.run(
        conductor._apply_semantic_gap_reuse(
            ["first query", *queries], ["first context", *[""] * len(queries)]
        )
    )
    meta = rc.semantic_reuse_meta
    assert meta["gaps"] == SEMANTIC_REUSE_MAX_GAPS
    assert len(meta["recovered"]) == SEMANTIC_REUSE_MAX_GAPS
    assert entries[-1].zero_reason == "no_evidence"
    assert results[-1] == ""


def test_chunk_evidence_text_keeps_single_line_markdown_heading_body() -> None:
    """同开检查回归：单行 "# 标题 正文" 不能整行被删，否则正文全丢、被误判弱证据。"""
    text = "（复用自上一轮研究 r1，抓取日期 2026-12-25）\n# 某记录 正文事实：不采用化学漂白。"
    chunks = chunk_evidence_text(text)
    assert any("正文事实：不采用化学漂白" in c for c in chunks)
