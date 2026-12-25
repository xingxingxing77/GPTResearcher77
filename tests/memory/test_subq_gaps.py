"""plan/47：复合题分解与缺口表达单测。"""

from __future__ import annotations

from datetime import datetime, timezone
from types import SimpleNamespace

import pytest
from qdrant_client import QdrantClient

from gpt_researcher.memory.episodic_memory import (
    EpisodicMemoryManager,
    _decompose_query,
    _llm_subquestion_coverage,
)
from gpt_researcher.memory.lexical_profile import build_lexical_data
from gpt_researcher.memory.memory_models import EpisodicMemoryRecord
from gpt_researcher.memory.qdrant_store import QdrantEpisodicStore

NOW = datetime.now(timezone.utc)
GATE_CFG = SimpleNamespace(
    fast_llm_model="fake-model", fast_llm_provider="fake-provider", llm_kwargs={}
)
QUERY = "日本 2040 年核电占比多少？中国 2025 年风光合计并网多少、占比多少？"


class FakeRerank:
    async def rerank(self, query, candidates):
        from types import SimpleNamespace as NS

        return NS(scores={mid: 1.0 for mid, _ in candidates}, model_revision="fake@test")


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
        collection_name="test_subq_gaps", vector_size=3, client=QdrantClient(":memory:")
    )
    s.upsert(
        make_record("m1", "日本核电占比", "2040 年核电占比约两成"),
        build_lexical_data("日本核电占比", "2040 年核电占比约两成"),
    )
    s.upsert(
        make_record("m2", "中国风光装机", "2025 年风光合计并网 18.4 亿千瓦"),
        build_lexical_data("中国风光装机", "2025 年风光合计并网 18.4 亿千瓦"),
    )
    return s


class Routing:
    def __init__(self, decompose='["日本 2040 年核电占比多少？", "中国 2025 年风光占比多少？"]',
                 coverage="[0]"):
        self.decompose = decompose
        self.coverage = coverage
        self.decompose_calls = 0
        self.coverage_calls = 0

    async def __call__(self, *, messages, **kwargs):
        system = messages[0]["content"]
        if "查询分解器" in system:
            self.decompose_calls += 1
            return self.decompose
        if "覆盖核对员" in system:
            self.coverage_calls += 1
            return self.coverage
        return "[0, 1]"  # 判定：全放行


def make_manager(store, gate, subq_gaps=True, gate_complement_mode="current"):
    return EpisodicMemoryManager(
        store=store, embeddings=FakeEmbeddings(), scope="default",
        embedding_model="ollama:bge-m3", rerank=FakeRerank(), rerank_min_score=0.0,
        year_gate=False, llm_gate=True, llm_gate_call=gate, gate_cfg=GATE_CFG,
        multifact_coverage=False, combination_check=False,
        judge_fail_closed=True, gate_mode="batch", subq_gaps=subq_gaps,
        gate_complement_mode=gate_complement_mode,
    )


@pytest.mark.asyncio
async def test_decompose_parses_and_validates():
    async def ok(**kwargs):
        return '["A 是多少", "B 是多少"]'

    assert await _decompose_query("q", cfg=GATE_CFG, llm_call=ok) == ["A 是多少", "B 是多少"]

    async def single(**kwargs):
        return '["只有一个"]'

    assert await _decompose_query("q", cfg=GATE_CFG, llm_call=single) == ["只有一个"]

    async def empty(**kwargs):
        return "[]"

    assert await _decompose_query("q", cfg=GATE_CFG, llm_call=empty) is None

    async def bad(**kwargs):
        return "不是 JSON"

    assert await _decompose_query("q", cfg=GATE_CFG, llm_call=bad) is None


@pytest.mark.asyncio
async def test_subquestion_coverage_filters_out_of_range():
    async def ok(**kwargs):
        return "[0, 5]"

    covered = await _llm_subquestion_coverage(
        ["a", "b"], [("m1", "text")], cfg=GATE_CFG, llm_call=ok
    )
    assert covered == [0]


@pytest.mark.asyncio
async def test_recall_reports_gaps_for_uncovered_subquestion(store):
    gate = Routing(coverage="[0]")
    result = await make_manager(store, gate).recall(QUERY)
    assert len(result.memory_ids) >= 1
    assert result.gaps == ["中国 2025 年风光占比多少？"]
    assert gate.decompose_calls == 1
    assert gate.coverage_calls == 1


@pytest.mark.asyncio
async def test_recall_no_gaps_when_switch_off(store):
    """缺口开关关闭且复查为旧行为时，不做任何拆分。"""
    gate = Routing()
    result = await make_manager(store, gate, subq_gaps=False).recall(QUERY)
    assert result.gaps == []
    assert gate.decompose_calls == 0


@pytest.mark.asyncio
async def test_cplus_mode_decomposes_for_gate(store):
    """plan/52：c_plus 模式在判定期拆分一次（缺口开关关闭也拆分，供复查用）。"""
    gate = Routing()
    result = await make_manager(
        store, gate, subq_gaps=False, gate_complement_mode="c_plus"
    ).recall(QUERY)
    assert gate.decompose_calls == 1
    assert result.gaps == []
