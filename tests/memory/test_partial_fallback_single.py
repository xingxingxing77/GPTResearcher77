"""plan/46：受控兜底单卡捷径单测。"""

from __future__ import annotations

from datetime import datetime, timezone
from types import SimpleNamespace

import pytest
from qdrant_client import QdrantClient

from gpt_researcher.memory.episodic_memory import EpisodicMemoryManager
from gpt_researcher.memory.lexical_profile import build_lexical_data
from gpt_researcher.memory.memory_models import EpisodicMemoryRecord
from gpt_researcher.memory.qdrant_store import QdrantEpisodicStore

NOW = datetime.now(timezone.utc)
GATE_CFG = SimpleNamespace(
    fast_llm_model="fake-model", fast_llm_provider="fake-provider", llm_kwargs={}
)

PARTIAL_QUERY = "这类项目的环评公示能查到吗？官方口径的名单具体怎么算？"


class FakeRerank:
    def __init__(self, score=5.0):
        self.score = score

    async def rerank(self, query, candidates):
        return SimpleNamespace(
            scores={mid: self.score for mid, _ in candidates}, model_revision="fake@test"
        )


class FakeEmbeddings:
    def embed_query(self, text):
        return [1.0, 0.0, 0.0]


def make_record(memory_id: str, query: str, summary: str) -> EpisodicMemoryRecord:
    return EpisodicMemoryRecord(
        id=memory_id, scope="default", query=query, summary=summary,
        source_urls=[f"https://example.com/{memory_id}"], embedding=[1.0, 0.0, 0.0],
        embedding_model="ollama:bge-m3", embedding_dim=3, run_id=f"r-{memory_id}",
        summary_hash=f"h-{memory_id}", created_at=NOW,
    )


@pytest.fixture()
def store() -> QdrantEpisodicStore:
    s = QdrantEpisodicStore(
        collection_name="test_partial_fallback", vector_size=3, client=QdrantClient(":memory:")
    )
    s.upsert(
        make_record("m1", "环评公示", "环评公示名单按季度在官网发布"),
        build_lexical_data("环评公示", "环评公示名单按季度在官网发布"),
    )
    return s


def make_manager(store, judge, score=5.0, partial_fallback=True):
    return EpisodicMemoryManager(
        store=store, embeddings=FakeEmbeddings(), scope="default",
        embedding_model="ollama:bge-m3", rerank=FakeRerank(score), rerank_min_score=0.0,
        year_gate=False, llm_gate=True, llm_gate_call=judge, gate_cfg=GATE_CFG,
        multifact_coverage=False, combination_check=False,
        judge_fail_closed=True, partial_fallback=partial_fallback, gate_mode="batch",
    )


@pytest.mark.asyncio
async def test_partial_fallback_delivers_single_card(store):
    async def gate(**kwargs):
        text = kwargs["messages"][1]["content"]
        if '"answerable"' in text:  # 单卡捷径判定
            return '{"answerable": true}'
        return "[]"  # 批量判定全拒

    result = await make_manager(store, gate).recall(PARTIAL_QUERY)
    assert result.memory_ids == ["m1"]


@pytest.mark.asyncio
async def test_partial_fallback_rejects_when_single_verdict_false(store):
    async def gate(**kwargs):
        text = kwargs["messages"][1]["content"]
        if '"answerable"' in text:
            return '{"answerable": false}'
        return "[]"

    result = await make_manager(store, gate).recall(PARTIAL_QUERY)
    assert result.memory_ids == []


@pytest.mark.asyncio
async def test_partial_fallback_skips_low_score(store):
    calls = {"answerable": 0}

    async def gate(**kwargs):
        text = kwargs["messages"][1]["content"]
        if '"answerable"' in text:
            calls["answerable"] += 1
            return '{"answerable": true}'
        return "[]"

    result = await make_manager(store, gate, score=3.0).recall(PARTIAL_QUERY)
    assert result.memory_ids == []
    assert calls["answerable"] == 0  # 低分不触发单卡判定


@pytest.mark.asyncio
async def test_partial_fallback_disabled_by_default(store):
    async def gate(**kwargs):
        text = kwargs["messages"][1]["content"]
        if '"answerable"' in text:
            return '{"answerable": true}'
        return "[]"

    result = await make_manager(store, gate, partial_fallback=False).recall(PARTIAL_QUERY)
    assert result.memory_ids == []
