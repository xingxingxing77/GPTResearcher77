"""plan/57：年门对复合题放宽——多事实查询不再用整查询年份集合丢卡，交给判定层。"""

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
    fast_llm_model="fake-model",
    fast_llm_provider="fake-provider",
    llm_kwargs={},
)


class FakeRerank:
    async def rerank(self, query, candidates):
        return SimpleNamespace(
            scores={mid: 9.0 for mid, _ in candidates},
            model_revision="fake@test",
        )


class FakeEmbeddings:
    def embed_query(self, text):
        return [1.0, 0.0, 0.0]


@pytest.fixture()
def store() -> QdrantEpisodicStore:
    return QdrantEpisodicStore(
        collection_name="test_year_release", vector_size=3, client=QdrantClient(":memory:")
    )


def make_record(memory_id: str, query: str, summary: str) -> EpisodicMemoryRecord:
    return EpisodicMemoryRecord(
        id=memory_id, scope="default", query=query, summary=summary,
        source_urls=[f"https://example.com/{memory_id}"], embedding=[1.0, 0.0, 0.0],
        embedding_model="ollama:bge-m3", embedding_dim=3, run_id=f"r-{memory_id}",
        summary_hash=f"h-{memory_id}", created_at=NOW,
    )


def make_manager(store, release: bool) -> EpisodicMemoryManager:
    return EpisodicMemoryManager(
        store=store,
        embeddings=FakeEmbeddings(),
        scope="default",
        embedding_model="ollama:bge-m3",
        rerank=FakeRerank(),
        rerank_min_score=0.0,
        year_gate=True,
        llm_gate=False,
        gate_cfg=GATE_CFG,
        year_gate_multi_fact_release=release,
        gate_mode="batch",
    )


# 双事实查询：两个子问题各带不同年份（2026 属子问题一、2005 属子问题二）
MULTI_FACT_QUERY = "2026年FDA批准的首个Menkes病治疗药物是什么？2005年诺贝尔物理学奖得主是谁？"
SINGLE_FACT_QUERY = "2026年FDA批准的首个Menkes病治疗药物是什么？"


def seed_two_cards(store) -> None:
    store.upsert(
        make_record("m1", "Menkes病药物", "2025年底报道：FDA批准首个Menkes病治疗药物组氨酸铜"),
        build_lexical_data("Menkes病药物", "2025年底报道：FDA批准首个Menkes病治疗药物组氨酸铜"),
    )
    store.upsert(
        make_record("m2", "2005年诺贝尔物理学奖", "2005年诺奖表彰光学频率梳技术"),
        build_lexical_data("2005年诺贝尔物理学奖", "2005年诺奖表彰光学频率梳技术"),
    )


@pytest.mark.asyncio
async def test_release_multi_fact_keeps_both_cards(store):
    """放宽开启：双事实题两个年份互不相交的子问题卡都保留（年份交给判定层）。"""
    seed_two_cards(store)
    result = await make_manager(store, release=True).recall(MULTI_FACT_QUERY)
    assert set(result.memory_ids) == {"m1", "m2"}
    assert not [r for r, _m in result.dropped if r == "year_gate"]


@pytest.mark.asyncio
async def test_release_off_keeps_old_drop(store):
    """放宽关闭（旧行为）：m1 被子问题二的 2005 年份误杀。"""
    seed_two_cards(store)
    result = await make_manager(store, release=False).recall(MULTI_FACT_QUERY)
    assert result.memory_ids == ["m2"]
    assert ("year_gate", "m1") in result.dropped


@pytest.mark.asyncio
async def test_single_fact_still_dropped_with_release_on(store):
    """单事实查询不受放宽影响：年门照常拦截年份不交集的卡。"""
    store.upsert(
        make_record("m1", "Menkes病药物", "2025年底报道：FDA批准首个Menkes病治疗药物组氨酸铜"),
        build_lexical_data("Menkes病药物", "2025年底报道：FDA批准首个Menkes病治疗药物组氨酸铜"),
    )
    result = await make_manager(store, release=True).recall(SINGLE_FACT_QUERY)
    assert result.memory_ids == []
    assert ("year_gate", "m1") in result.dropped


@pytest.mark.asyncio
async def test_release_on_matching_year_still_delivered(store):
    """放宽开启不改变年份匹配卡的交付。"""
    store.upsert(
        make_record("m1", "2025年诺奖", "2025年诺奖授予宏观量子隧穿研究"),
        build_lexical_data("2025年诺奖", "2025年诺奖授予宏观量子隧穿研究"),
    )
    result = await make_manager(store, release=True).recall("2025年诺奖成果是什么？还有谁获奖了？")
    assert result.memory_ids == ["m1"]


def test_default_follows_module_constant(monkeypatch):
    """默认开关取模块常量（验收期关，判据全过后落默认开）；env 显式值优先。"""
    from gpt_researcher.memory.episodic_memory import YEAR_GATE_MULTI_FACT_RELEASE

    monkeypatch.delenv("MEMORY_YEAR_GATE_RELEASE", raising=False)
    store = QdrantEpisodicStore(
        collection_name="test_year_release_default", vector_size=3, client=QdrantClient(":memory:")
    )
    manager = EpisodicMemoryManager(
        store=store, embeddings=FakeEmbeddings(), scope="default",
        embedding_model="ollama:bge-m3", rerank=FakeRerank(), rerank_min_score=0.0,
        gate_cfg=GATE_CFG, gate_mode="batch",
    )
    assert manager.year_gate_multi_fact_release is YEAR_GATE_MULTI_FACT_RELEASE

    monkeypatch.setenv("MEMORY_YEAR_GATE_RELEASE", "1")
    manager = EpisodicMemoryManager(
        store=store, embeddings=FakeEmbeddings(), scope="default",
        embedding_model="ollama:bge-m3", rerank=FakeRerank(), rerank_min_score=0.0,
        gate_cfg=GATE_CFG, gate_mode="batch",
    )
    assert manager.year_gate_multi_fact_release is True
