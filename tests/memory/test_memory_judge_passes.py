"""plan/23：判定 N 遍并发多数票测试（judge_passes>1）。"""

from __future__ import annotations

import json

import pytest
from qdrant_client import QdrantClient

from gpt_researcher.memory.episodic_memory import EpisodicMemoryManager
from gpt_researcher.memory.qdrant_store import QdrantEpisodicStore

from test_episodic_manager import FakeEmbeddings, FakeRerank, make_record, upsert_with_lexical

CFG = __import__("types").SimpleNamespace(
    fast_llm_model="fake-gate-model",
    fast_llm_provider="fake-provider",
    llm_kwargs=None,
)


class SeqFakeGateCall:
    """判定调用按序消费预置响应；None 表示抛异常（模拟接口失败）。"""

    def __init__(self, judge_returns: list):
        self.judge_returns = list(judge_returns)
        self.judge_calls = 0

    async def __call__(self, *, messages, **_kwargs):
        system = messages[0]["content"]
        assert "记忆筛选器" in system
        ret = self.judge_returns[min(self.judge_calls, len(self.judge_returns) - 1)]
        self.judge_calls += 1
        if ret is None:
            raise RuntimeError("judge down")
        return ret


@pytest.fixture()
def store() -> QdrantEpisodicStore:
    return QdrantEpisodicStore(
        collection_name="test_judge_passes", vector_size=3, client=QdrantClient(":memory:")
    )


def make_manager(store, vector, *, gate_call, judge_passes):
    # 产品默认交付形态（多记忆返回开：top_k=3 / 2000 词元）
    return EpisodicMemoryManager(
        store=store,
        embeddings=FakeEmbeddings(vector),
        scope="default",
        embedding_model="ollama:bge-m3",
        rerank=FakeRerank(default_score=0.9),
        rerank_min_score=0.0,
        year_gate=False,
        llm_gate=True,
        llm_gate_call=gate_call,
        gate_cfg=CFG,
        freeze_usage=True,
        top_k=3,
        token_budget=2000,
        judge_passes=judge_passes,
        gate_mode="batch",
    )


def _seed_three(store):
    for index in range(1, 4):
        vector = [round(1.0 - 0.1 * (index - 1), 2), 0.1 * index, 0.0]
        upsert_with_lexical(
            store, make_record(f"m{index}", embedding=vector, embedding_dim=3)
        )


@pytest.mark.asyncio
async def test_judge_majority_of_three_approves_only_consensus(store):
    """三遍判定 [0]/[0]/[] → 多数票只放行 m1，交付 1 条。"""
    _seed_three(store)
    gate = SeqFakeGateCall(["[0]", "[0]", "[]"])

    result = await make_manager(store, [1.0, 0.0, 0.0], gate_call=gate, judge_passes=3).recall("q")

    assert result.memory_ids == ["m1"]
    assert gate.judge_calls == 3


@pytest.mark.asyncio
async def test_judge_majority_failopen_when_half_passes_fail(store):
    """三遍中两遍接口失败 → 过半失败 → fail-open 整池放行（交付 top_k=3）。"""
    _seed_three(store)
    gate = SeqFakeGateCall([None, None, "[0]"])

    result = await make_manager(store, [1.0, 0.0, 0.0], gate_call=gate, judge_passes=3).recall("q")

    assert result.memory_ids == ["m1", "m2", "m3"]


@pytest.mark.asyncio
async def test_judge_single_pass_unchanged(store):
    """judge_passes=1（默认）：单次判定行为不变，只调用一次。"""
    _seed_three(store)
    gate = SeqFakeGateCall(["[0]"])

    result = await make_manager(store, [1.0, 0.0, 0.0], gate_call=gate, judge_passes=1).recall("q")

    assert result.memory_ids == ["m1"]
    assert gate.judge_calls == 1
