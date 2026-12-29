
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


class RoutingFakeGateCall:

    def __init__(self, judge_return: str, choices: list[str], single_return: str = '{"answerable": false}'):
        self.judge_return = judge_return
        self.choices = list(choices)
        self.single_return = single_return
        self.selector_calls = 0

    async def __call__(self, *, messages, model=None, llm_provider=None,
                       temperature=0.0, max_tokens=512, llm_kwargs=None,
                       cost_callback=None, **_extra):
        system = messages[0]["content"]
        user = messages[1]["content"] if len(messages) > 1 else ""
        if "记忆筛选器" in system:
            if '"answerable"' in user:
                return self.single_return
            return self.judge_return
        assert "记忆选择器" in system
        choice = self.choices[min(self.selector_calls, len(self.choices) - 1)]
        self.selector_calls += 1
        return json.dumps({"choice": choice, "confidence": "高", "reason": "测试"})


class BrokenGateCall:

    def __call__(self, **_kwargs):
        raise RuntimeError("down")


def make_manager(store, vector, *, rerank=None, gate_call=None,
                 selector_enabled=True, partial_fallback=False, judge_fail_closed=False):
    return EpisodicMemoryManager(
        store=store,
        embeddings=FakeEmbeddings(vector),
        scope="default",
        embedding_model="ollama:bge-m3",
        rerank=rerank or FakeRerank(),
        rerank_min_score=0.0,
        year_gate=False,
        llm_gate=True,
        llm_gate_call=gate_call,
        gate_cfg=CFG,
        freeze_usage=True,
        top_k=3,
        token_budget=2000,
        selector_enabled=selector_enabled,
        partial_fallback=partial_fallback,
        judge_fail_closed=judge_fail_closed,
        gate_mode="batch",
    )


@pytest.fixture()
def store() -> QdrantEpisodicStore:
    return QdrantEpisodicStore(
        collection_name="test_selector", vector_size=3, client=QdrantClient(":memory:")
    )


def _seed_five(store):
    for index in range(1, 6):
        vector = [round(1.0 - 0.1 * (index - 1), 2), 0.1 * index, 0.0]
        upsert_with_lexical(
            store, make_record(f"m{index}", embedding=vector, embedding_dim=3)
        )


@pytest.mark.asyncio
async def test_selector_majority_rescues_empty_judgement(store):
    _seed_five(store)
    gate = RoutingFakeGateCall(judge_return="[]", choices=["B", "B", "B", "A", "A"])
    rerank = FakeRerank(default_score=0.9)

    result = await make_manager(store, [1.0, 0.0, 0.0], rerank=rerank, gate_call=gate).recall("q")

    import hashlib

    labeled_order = sorted(
        [f"m{i}" for i in range(1, 6)],
        key=lambda m: hashlib.sha1(f"prod|q|{m}".encode("utf-8")).hexdigest(),
    )
    chosen = labeled_order[1]
    expected = [chosen] + [m for m in ["m1", "m2", "m3", "m4", "m5"] if m != chosen][:2]
    assert result.memory_ids == expected
    assert gate.selector_calls == 5


@pytest.mark.asyncio
async def test_selector_no_majority_falls_back_to_rerank_top3(store):
    _seed_five(store)
    gate = RoutingFakeGateCall(judge_return="[]", choices=["A", "B", "C", "D", "E"])
    rerank = FakeRerank(default_score=0.9)

    result = await make_manager(store, [1.0, 0.0, 0.0], rerank=rerank, gate_call=gate).recall("q")

    assert result.memory_ids == ["m1", "m2", "m3"]


@pytest.mark.asyncio
async def test_judge_approval_skips_selector(store):
    _seed_five(store)
    gate = RoutingFakeGateCall(judge_return="[0]", choices=[])
    rerank = FakeRerank(default_score=0.9)

    result = await make_manager(store, [1.0, 0.0, 0.0], rerank=rerank, gate_call=gate).recall("q")

    assert result.memory_ids == ["m1"]
    assert gate.selector_calls == 0


@pytest.mark.asyncio
async def test_selector_failure_falls_back_to_rerank_top3(store):
    _seed_five(store)
    gate = BrokenGateCall()
    rerank = FakeRerank(default_score=0.9)

    result = await make_manager(store, [1.0, 0.0, 0.0], rerank=rerank, gate_call=gate).recall("q")

    assert result.memory_ids == ["m1", "m2", "m3"]


@pytest.mark.asyncio
async def test_partial_fallback_single_delivers_one(store):
    _seed_five(store)
    query = "香港稳定币最低资本是多少，储备比例要求多少？"
    gate = RoutingFakeGateCall(
        judge_return="[]", choices=[], single_return='{"answerable": true}'
    )
    rerank = FakeRerank(default_score=5.0)

    result = await make_manager(
        store, [1.0, 0.0, 0.0], rerank=rerank, gate_call=gate,
        selector_enabled=False, partial_fallback=True,
    ).recall(query)

    assert len(result.memory_ids) == 1
    assert gate.selector_calls == 0


@pytest.mark.asyncio
async def test_partial_fallback_single_false_keeps_empty(store):
    _seed_five(store)
    query = "香港稳定币最低资本是多少，储备比例要求多少？"
    gate = RoutingFakeGateCall(
        judge_return="[]", choices=[], single_return='{"answerable": false}'
    )
    rerank = FakeRerank(default_score=5.0)

    result = await make_manager(
        store, [1.0, 0.0, 0.0], rerank=rerank, gate_call=gate,
        selector_enabled=False, partial_fallback=True,
    ).recall(query)

    assert result.memory_ids == []
    assert gate.selector_calls == 0


@pytest.mark.asyncio
async def test_partial_fallback_skips_non_partial_query(store):
    _seed_five(store)
    gate = RoutingFakeGateCall(judge_return="[]", choices=[])
    rerank = FakeRerank(default_score=0.9)

    result = await make_manager(
        store, [1.0, 0.0, 0.0], rerank=rerank, gate_call=gate,
        selector_enabled=False, partial_fallback=True,
    ).recall("储能")

    assert result.memory_ids == []
    assert gate.selector_calls == 0


@pytest.mark.asyncio
async def test_partial_fallback_skips_when_judge_approves(store):
    _seed_five(store)
    query = "香港稳定币最低资本是多少，储备比例要求多少？"
    gate = RoutingFakeGateCall(judge_return="[0]", choices=[])
    rerank = FakeRerank(default_score=0.9)

    result = await make_manager(
        store, [1.0, 0.0, 0.0], rerank=rerank, gate_call=gate,
        selector_enabled=False, partial_fallback=True,
    ).recall(query)

    assert result.memory_ids == ["m1"]
    assert gate.selector_calls == 0


@pytest.mark.asyncio
async def test_partial_fallback_does_not_rescue_judge_failure(store):
    _seed_five(store)
    query = "香港稳定币最低资本是多少，储备比例要求多少？"
    rerank = FakeRerank(default_score=0.9)

    result = await make_manager(
        store, [1.0, 0.0, 0.0], rerank=rerank, gate_call=BrokenGateCall(),
        selector_enabled=False, partial_fallback=True, judge_fail_closed=True,
    ).recall(query)

    assert result.memory_ids == []


@pytest.mark.asyncio
async def test_partial_fallback_skips_relationship_query(store):
    _seed_five(store)
    query = "数字欧元 2027 年试点是不是直接跑在 mBridge 上？参与的 36 家支付服务商要不要另外接 mBridge？"
    gate = RoutingFakeGateCall(judge_return="[]", choices=[])
    rerank = FakeRerank(default_score=0.9)

    result = await make_manager(
        store, [1.0, 0.0, 0.0], rerank=rerank, gate_call=gate,
        selector_enabled=False, partial_fallback=True,
    ).recall(query)

    assert result.memory_ids == []
    assert gate.selector_calls == 0


def test_looks_partial_cues():
    from gpt_researcher.memory.episodic_memory import _looks_partial

    assert _looks_partial("香港稳定币最低资本是多少，储备比例要求多少？")
    assert _looks_partial("公开资料能查到哪些？")
    assert not _looks_partial("储能")
