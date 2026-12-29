
from __future__ import annotations

import asyncio
from types import SimpleNamespace

import pytest

from gpt_researcher.context.evidence_relevance import (
    EVIDENCE_RELEVANCE_MIN_SCORE,
    EvidenceRelevanceOutcome,
    evidence_relevance_drop_enabled,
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




@pytest.mark.asyncio
async def test_rank_orders_by_score_desc_and_keeps_all_by_default():
    rerank = FakeRerank({"0": 1.0, "1": -2.0, "2": 5.0})
    outcome = await rank_evidence_entries(ENTRIES, "查询", rerank)

    assert outcome.source == "rerank"
    assert [src for src, _, _ in outcome.kept] == [
        "https://c.example/3",
        "https://a.example/1",
        "https://b.example/2",
    ]
    assert outcome.dropped == []


@pytest.mark.asyncio
async def test_rank_drops_below_min_score_only_when_explicitly_enabled():
    rerank = FakeRerank({"0": 1.0, "1": -2.0, "2": 5.0})
    outcome = await rank_evidence_entries(
        ENTRIES, "查询", rerank, drop_below_min_score=True
    )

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
async def test_rank_keeps_top_entry_even_when_all_below_min_score_and_drop_enabled():
    rerank = FakeRerank({"0": -3.0, "1": -4.0, "2": -5.0})
    outcome = await rank_evidence_entries(
        ENTRIES, "查询", rerank, drop_below_min_score=True
    )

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
async def test_rank_sends_at_most_20_candidates_and_caps_adopted_to_10():
    entries = [(f"https://x.example/{i}", f"T{i}", f"c{i}") for i in range(30)]
    seen = {}

    class CountingRerank:
        async def rerank(self, query, candidates):
            seen["count"] = len(candidates)
            return SimpleNamespace(
                scores={cid: float(100 - int(cid)) for cid, _ in candidates},
                model_revision="fake@1",
            )

    outcome = await rank_evidence_entries(entries, "查询", CountingRerank())
    assert seen["count"] == 20
    assert [src for src, _, _ in outcome.kept] == [
        f"https://x.example/{i}" for i in range(10)
    ]
    assert len(outcome.dropped) == 20
    assert {d["reason"] for d in outcome.dropped} == {"below_top_n"}
    assert outcome.top_n == 10




@pytest.mark.asyncio
async def test_rank_context_text_reorders_and_keeps_all_by_default():
    rerank = FakeRerank({"0": -2.0, "1": 4.0, "2": 1.0})
    new_text, outcome = await rank_context_text(CTX, "查询", rerank)

    assert outcome.source == "rerank"
    assert new_text.index("https://b.example/2") < new_text.index("https://c.example/3")
    assert new_text.index("https://c.example/3") < new_text.index("https://a.example/1")
    assert outcome.dropped == []


@pytest.mark.asyncio
async def test_rank_context_text_drops_only_when_explicitly_enabled():
    rerank = FakeRerank({"0": -2.0, "1": 4.0, "2": 1.0})
    new_text, outcome = await rank_context_text(
        CTX, "查询", rerank, drop_below_min_score=True
    )

    assert outcome.source == "rerank"
    assert "https://a.example/1" not in new_text
    assert len(outcome.dropped) == 1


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
    assert "https://old.example/" not in new_text.split("</background_context>")[1]


@pytest.mark.asyncio
async def test_rank_context_text_unparseable_returns_original():
    text = "任意外部文本，不是来源块格式"
    rerank = FakeRerank({"0": -5.0})
    new_text, outcome = await rank_context_text(text, "查询", rerank)

    assert outcome.source == "fallback"
    assert new_text == text


@pytest.mark.asyncio
async def test_rank_context_text_handles_space_joined_blocks():
    text = CTX.replace("\n\n", " ")
    rerank = FakeRerank({"0": 3.0, "1": 2.0, "2": 1.0})
    new_text, outcome = await rank_context_text(text, "查询", rerank)

    assert outcome.source == "rerank"
    assert len(outcome.kept) == 3
    assert new_text.startswith("来源：https://a.example/1")




def test_evidence_relevance_enabled_defaults_on_and_env_off(monkeypatch):
    monkeypatch.delenv("EVIDENCE_RELEVANCE", raising=False)
    assert evidence_relevance_enabled(None) is True
    assert evidence_relevance_enabled(SimpleNamespace(evidence_relevance="off")) is False
    monkeypatch.setenv("EVIDENCE_RELEVANCE", "off")
    assert evidence_relevance_enabled(None) is False


def test_evidence_relevance_drop_defaults_off_and_env_on(monkeypatch):
    monkeypatch.delenv("EVIDENCE_RELEVANCE_DROP", raising=False)
    assert evidence_relevance_drop_enabled(None) is False
    assert evidence_relevance_drop_enabled(SimpleNamespace(evidence_relevance_drop=True)) is True
    monkeypatch.setenv("EVIDENCE_RELEVANCE_DROP", "on")
    assert evidence_relevance_drop_enabled(None) is True
    assert evidence_relevance_drop_enabled(SimpleNamespace(evidence_relevance_drop=False)) is True
    monkeypatch.setenv("EVIDENCE_RELEVANCE_DROP", "off")
    assert evidence_relevance_drop_enabled(None) is False


def test_min_score_constant_is_locked():
    assert EVIDENCE_RELEVANCE_MIN_SCORE == -0.5

@pytest.mark.asyncio
async def test_rank_top_n_zero_restores_sort_only_behavior():
    entries = [(f"https://x.example/{i}", f"T{i}", f"c{i}") for i in range(12)]
    outcome = await rank_evidence_entries(
        entries, "查询", FakeRerank({"0": 1.0, "1": 2.0, "2": 3.0}), top_n=0, rank_limit=20
    )
    assert len(outcome.kept) == 12
    assert outcome.dropped == []
    assert outcome.top_n == 0


@pytest.mark.asyncio
async def test_rank_keeps_at_most_10_chosen_when_five_entries():
    outcome = await rank_evidence_entries(ENTRIES, "查询", FakeRerank({"0": 1.0, "1": 5.0, "2": 3.0}))
    assert [src for src, _, _ in outcome.kept] == [
        "https://b.example/2",
        "https://c.example/3",
        "https://a.example/1",
    ]


@pytest.mark.asyncio
async def test_rank_facet_coverage_guarantees_low_scoring_facet_source():
    entries = [
        ("https://high.example/1", "高", "内容高"),
        ("https://low.example/1", "低", "内容低"),
        ("https://mid.example/1", "中", "内容中"),
    ]
    scores = {"0": 9.0, "1": -5.0, "2": 1.0}
    outcome = await rank_evidence_entries(
        entries, "查询", FakeRerank(scores), top_n=2, facet_sources=[{"https://low.example/1"}]
    )
    kept_srcs = [src for src, _, _ in outcome.kept]
    assert "https://low.example/1" in kept_srcs
    assert kept_srcs[0] == "https://high.example/1"
    assert len(outcome.kept) == 2
    assert outcome.dropped and outcome.dropped[0]["reason"] == "below_top_n"


@pytest.mark.asyncio
async def test_rank_facet_coverage_does_not_evict_sole_source_of_other_facet():
    entries = [
        ("https://high1.example/1", "高1", "内容"),
        ("https://high2.example/1", "高2", "内容"),
        ("https://low.example/1", "低", "内容"),
    ]
    scores = {"0": 9.0, "1": 8.0, "2": -1.0}
    outcome = await rank_evidence_entries(
        entries, "查询", FakeRerank(scores), top_n=2,
        facet_sources=[{"https://high1.example/1"}, {"https://high2.example/1"}, {"https://low.example/1"}],
    )
    kept_srcs = [src for src, _, _ in outcome.kept]
    assert len(outcome.kept) == 3
    assert set(kept_srcs) == {
        "https://high1.example/1", "https://high2.example/1", "https://low.example/1",
    }


@pytest.mark.asyncio
async def test_rank_context_text_applies_top_n_and_facet_coverage():
    text = CTX
    new_text, outcome = await rank_context_text(
        text, "查询", FakeRerank({"0": 9.0, "1": -3.0, "2": 5.0}), top_n=2,
        facet_sources=[{"https://b.example/2"}],
    )
    assert outcome.top_n == 2
    assert "https://a.example/1" in new_text
    assert "https://b.example/2" in new_text
    assert "https://c.example/3" not in new_text
    assert len(outcome.kept) == 2


def test_rank_limit_and_top_n_defaults_and_env(monkeypatch):
    from gpt_researcher.context.evidence_relevance import (
        EVIDENCE_RELEVANCE_RANK_LIMIT,
        EVIDENCE_RELEVANCE_TOP_N,
        evidence_relevance_rank_limit,
        evidence_relevance_top_n,
    )
    monkeypatch.delenv("EVIDENCE_RELEVANCE_RANK_LIMIT", raising=False)
    monkeypatch.delenv("EVIDENCE_RELEVANCE_TOP_N", raising=False)
    assert EVIDENCE_RELEVANCE_RANK_LIMIT == 20
    assert EVIDENCE_RELEVANCE_TOP_N == 10
    assert evidence_relevance_rank_limit(None) == 20
    assert evidence_relevance_top_n(None) == 10
    monkeypatch.setenv("EVIDENCE_RELEVANCE_RANK_LIMIT", "12")
    monkeypatch.setenv("EVIDENCE_RELEVANCE_TOP_N", "4")
    assert evidence_relevance_rank_limit(None) == 12
    assert evidence_relevance_top_n(None) == 4
    assert evidence_relevance_top_n(SimpleNamespace(evidence_relevance_top_n=7)) == 4
    monkeypatch.delenv("EVIDENCE_RELEVANCE_TOP_N")
    assert evidence_relevance_top_n(SimpleNamespace(evidence_relevance_top_n=7)) == 7

