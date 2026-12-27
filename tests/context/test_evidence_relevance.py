"""证据相关度排行与最低纳入标准（2026-12-27）单测。"""

from __future__ import annotations

import asyncio
from types import SimpleNamespace

import pytest

from gpt_researcher.context.evidence_relevance import (
    EVIDENCE_RELEVANCE_MIN_SCORE,
    EvidenceRelevanceOutcome,
    evidence_relevance_enabled,
    rank_context_text,
    rank_evidence_entries,
)

CTX = (
    "来源：https://a.example/1\n标题：文档A\n内容：内容A\n"
    "\n"
    "来源：https://b.example/2\n标题：文档B\n内容：内容B\n"
    "\n"
    "来源：https://c.example/3\n标题：文档C\n内容：内容C\n"
)

ENTRIES = [
    ("https://a.example/1", "文档A", "内容A"),
    ("https://b.example/2", "文档B", "内容B"),
    ("https://c.example/3", "文档C", "内容C"),
]


class FakeRerank:
    """按 id → 分数返回；可注入异常或延迟。"""

    def __init__(self, scores: dict[str, float], *, error: Exception | None = None, delay: float = 0.0):
        self.scores = scores
        self.error = error
        self.delay = delay

    async def rerank(self, query, candidates):
        if self.delay:
            await asyncio.sleep(self.delay)
        if self.error is not None:
            raise self.error
        return SimpleNamespace(
            scores={cid: self.scores.get(cid, 0.0) for cid, _ in candidates},
            model_revision="fake@1",
        )


# ------------------------------------------------------------------ 排行与剔除


@pytest.mark.asyncio
async def test_rank_orders_by_score_desc_and_drops_below_min_score():
    rerank = FakeRerank({"0": 1.0, "1": -2.0, "2": 5.0})
    outcome = await rank_evidence_entries(ENTRIES, "查询", rerank)

    assert outcome.source == "rerank"
    assert [src for src, _, _ in outcome.kept] == [
        "https://c.example/3",
        "https://a.example/1",
    ]
    assert len(outcome.dropped) == 1
    assert outcome.dropped[0]["source"] == "https://b.example/2"
    assert outcome.dropped[0]["score"] == -2.0
    assert outcome.dropped[0]["reason"] == "below_min_score"


@pytest.mark.asyncio
async def test_rank_keeps_top_entry_even_when_all_below_min_score():
    rerank = FakeRerank({"0": -3.0, "1": -4.0, "2": -5.0})
    outcome = await rank_evidence_entries(ENTRIES, "查询", rerank)

    assert [src for src, _, _ in outcome.kept] == ["https://a.example/1"]
    assert len(outcome.dropped) == 2


@pytest.mark.asyncio
async def test_rank_ties_keep_original_order():
    rerank = FakeRerank({"0": 1.0, "1": 1.0, "2": 1.0})
    outcome = await rank_evidence_entries(ENTRIES, "查询", rerank)

    assert [src for src, _, _ in outcome.kept] == [
        "https://a.example/1",
        "https://b.example/2",
        "https://c.example/3",
    ]


@pytest.mark.asyncio
async def test_rank_fallback_on_rerank_error_keeps_order_and_all_entries():
    rerank = FakeRerank({}, error=RuntimeError("rerank down"))
    outcome = await rank_evidence_entries(ENTRIES, "查询", rerank)

    assert outcome.source == "fallback"
    assert outcome.kept == ENTRIES
    assert outcome.dropped == []
    assert "RuntimeError" in outcome.error


@pytest.mark.asyncio
async def test_rank_fallback_on_timeout_keeps_order_and_all_entries():
    rerank = FakeRerank({"0": 1.0}, delay=0.2)
    outcome = await rank_evidence_entries(
        ENTRIES, "查询", rerank, timeout_seconds=0.01
    )

    assert outcome.source == "fallback"
    assert outcome.kept == ENTRIES


@pytest.mark.asyncio
async def test_rank_fallback_without_rerank_client():
    outcome = await rank_evidence_entries(ENTRIES, "查询", None)
    assert outcome.source == "fallback"
    assert outcome.kept == ENTRIES


@pytest.mark.asyncio
async def test_rank_scores_missing_ids_falls_back():
    class BadRerank:
        async def rerank(self, query, candidates):
            return SimpleNamespace(scores={"0": 1.0}, model_revision="fake@1")

    outcome = await rank_evidence_entries(ENTRIES, "查询", BadRerank())
    assert outcome.source == "fallback"
    assert outcome.kept == ENTRIES


@pytest.mark.asyncio
async def test_rank_candidates_capped_and_rest_appended():
    entries = [(f"https://x.example/{i}", f"T{i}", f"c{i}") for i in range(12)]
    seen = {}

    class CountingRerank:
        async def rerank(self, query, candidates):
            seen["count"] = len(candidates)
            return SimpleNamespace(
                scores={cid: -10.0 for cid, _ in candidates}, model_revision="fake@1"
            )

    outcome = await rank_evidence_entries(entries, "查询", CountingRerank())
    # 只排前 10 条；低于门槛的 9 条剔除，最高分 1 条保留，后 2 条原样接在后面
    assert seen["count"] == 10
    assert len(outcome.kept) == 3
    assert [src for src, _, _ in outcome.kept[1:]] == [
        "https://x.example/10",
        "https://x.example/11",
    ]


# ------------------------------------------------------------------ 文本层排行


@pytest.mark.asyncio
async def test_rank_context_text_reorders_and_drops_in_text():
    rerank = FakeRerank({"0": -2.0, "1": 4.0, "2": 1.0})
    new_text, outcome = await rank_context_text(CTX, "查询", rerank)

    assert outcome.source == "rerank"
    assert new_text.index("https://b.example/2") < new_text.index("https://c.example/3")
    # 低于最低纳入标准的条目从证据文本里剔除
    assert "https://a.example/1" not in new_text
    assert "https://b.example/2" in new_text
    assert "https://c.example/3" in new_text


@pytest.mark.asyncio
async def test_rank_context_text_keeps_background_block_first():
    text = (
        "<background_context>\n来源：https://old.example/\n标题：[记忆] 旧摘要\n"
        "内容：旧内容\n</background_context>\n\n" + CTX
    )
    rerank = FakeRerank({"0": 4.0, "1": 3.0, "2": 2.0})
    new_text, outcome = await rank_context_text(text, "查询", rerank)

    assert outcome.source == "rerank"
    assert new_text.startswith("<background_context>")
    assert "旧摘要" in new_text
    # 背景区不在证据排行里
    assert "https://old.example/" not in new_text.split("</background_context>")[1]


@pytest.mark.asyncio
async def test_rank_context_text_unparseable_returns_original():
    """只有一段无块格式的文本：没有可排行条目，原样返回不剔除。"""
    text = "任意外部文本，不是来源块格式"
    rerank = FakeRerank({"0": -5.0})
    new_text, outcome = await rank_context_text(text, "查询", rerank)

    assert outcome.source == "fallback"
    assert new_text == text


@pytest.mark.asyncio
async def test_rank_context_text_handles_space_joined_blocks():
    """研究主流程把子查询上下文用空格拼成一行时也要能排行。"""
    text = CTX.replace("\n\n", " ")
    rerank = FakeRerank({"0": 3.0, "1": 2.0, "2": 1.0})
    new_text, outcome = await rank_context_text(text, "查询", rerank)

    assert outcome.source == "rerank"
    assert len(outcome.kept) == 3
    assert new_text.startswith("来源：https://a.example/1")


# ------------------------------------------------------------------ 开关


def test_evidence_relevance_enabled_defaults_on_and_env_off(monkeypatch):
    monkeypatch.delenv("EVIDENCE_RELEVANCE", raising=False)
    assert evidence_relevance_enabled(None) is True
    assert evidence_relevance_enabled(SimpleNamespace(evidence_relevance="off")) is False
    monkeypatch.setenv("EVIDENCE_RELEVANCE", "off")
    assert evidence_relevance_enabled(None) is False


def test_min_score_constant_is_locked():
    """最低纳入标准依据固定资料袋校准（evidence -0.28 最低、distractor -0.83 最低）。"""
    assert EVIDENCE_RELEVANCE_MIN_SCORE == -0.5
