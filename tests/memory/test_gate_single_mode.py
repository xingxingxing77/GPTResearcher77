"""plan/45：逐卡判定（gate_mode=single）单测。"""

from __future__ import annotations

from types import SimpleNamespace

import pytest
from qdrant_client import QdrantClient

from gpt_researcher.memory.episodic_memory import (
    EpisodicMemoryManager,
    _llm_answerability_judge_single,
)
from gpt_researcher.memory.lexical_profile import build_lexical_data
from gpt_researcher.memory.memory_models import EpisodicMemoryRecord
from gpt_researcher.memory.qdrant_store import QdrantEpisodicStore

from datetime import datetime, timezone

NOW = datetime.now(timezone.utc)
GATE_CFG = SimpleNamespace(
    fast_llm_model="fake-model", fast_llm_provider="fake-provider", llm_kwargs={}
)


class FakeRerank:
    async def rerank(self, query, candidates):
        return SimpleNamespace(
            scores={mid: 1.0 for mid, _ in candidates}, model_revision="fake@test"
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
        collection_name="test_single_gate", vector_size=3, client=QdrantClient(":memory:")
    )
    for r in (
        make_record("m1", "日本核电占比", "2040 年核电占比约两成"),
        make_record("m2", "中国风光装机", "2025 年风光合计并网 18.4 亿千瓦、占比 47.3%"),
    ):
        s.upsert(r, build_lexical_data(r.query, r.summary))
    return s


def make_manager(store, judge, gate_mode="single", judge_fail_closed=False):
    return EpisodicMemoryManager(
        store=store, embeddings=FakeEmbeddings(), scope="default",
        embedding_model="ollama:bge-m3", rerank=FakeRerank(), rerank_min_score=0.0,
        year_gate=False, llm_gate=True, llm_gate_call=judge, gate_cfg=GATE_CFG,
        multifact_coverage=False, combination_check=False,
        judge_fail_closed=judge_fail_closed, gate_mode=gate_mode,
    )


@pytest.mark.asyncio
async def test_single_judge_parses_true_false_and_garbage():
    async def call(**kwargs):
        return '{"answerable": true}'

    assert await _llm_answerability_judge_single(
        "q", "text", cfg=GATE_CFG, llm_call=call
    ) is True

    async def call_false(**kwargs):
        return '{"answerable": false}'

    assert await _llm_answerability_judge_single(
        "q", "text", cfg=GATE_CFG, llm_call=call_false
    ) is False

    async def call_bad(**kwargs):
        return "不知道"

    assert await _llm_answerability_judge_single(
        "q", "text", cfg=GATE_CFG, llm_call=call_bad
    ) is None


@pytest.mark.asyncio
async def test_single_mode_recheck_rescues_rejected_high_cards(store):
    """逐卡全拒，但小批量补判放行一张 → 该卡被救回交付。"""

    async def gate(**kwargs):
        text = kwargs["messages"][1]["content"]
        if '"answerable"' in text:
            return '{"answerable": false}'
        if "只输出 JSON 数组" in text:  # 高分被拒卡补判
            return "[0]"
        return "[]"

    result = await make_manager(store, gate).recall(
        "日本 2040 年核电占比多少？中国 2025 年风光合计并网多少、占比多少？"
    )
    assert len(result.memory_ids) == 1


@pytest.mark.asyncio
async def test_single_mode_all_verdicts_fail_is_judge_failure(store):
    async def gate(**kwargs):
        raise RuntimeError("判定端点不可用")

    result = await make_manager(store, gate, judge_fail_closed=True).recall(
        "日本 2040 年核电占比多少？"
    )
    assert result.memory_ids == []


@pytest.mark.asyncio
async def test_single_judge_multi_fact_rule_injected():
    """plan/56：双事实题的单卡判定 prompt 必须包含"覆盖任意一个即可"的例外规则。"""
    captured = {}

    async def call(**kwargs):
        captured["user"] = kwargs["messages"][1]["content"]
        return '{"answerable": true}'

    from gpt_researcher.memory.episodic_memory import _llm_answerability_judge_single

    await _llm_answerability_judge_single(
        "问题 A？问题 B？", "card text", cfg=GATE_CFG, multi_fact=True, llm_call=call,
    )
    assert "任意一个" in captured["user"]

    await _llm_answerability_judge_single(
        "单一问题", "card text", cfg=GATE_CFG, multi_fact=False, llm_call=call,
    )
    assert "任意一个" not in captured["user"]
