"""plan/56：双记忆配对判定单测。"""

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
CFG = SimpleNamespace(fast_llm_model="fake", fast_llm_provider="fake", llm_kwargs={})
QUERY = "日本 2040 年核电占比多少？中国 2025 年风光合计并网多少、占比多少？"


class FakeRerank:
    async def rerank(self, query, candidates):
        return SimpleNamespace(scores={mid: 5.0 for mid, _ in candidates}, model_revision="fake")


class FakeEmbeddings:
    def embed_query(self, text):
        return [1.0, 0.0, 0.0]


def rec(mid, q, s):
    return EpisodicMemoryRecord(
        id=mid, scope="default", query=q, summary=s,
        source_urls=[f"https://e/{mid}"], embedding=[1.0, 0.0, 0.0],
        embedding_model="ollama:bge-m3", embedding_dim=3, run_id=f"r-{mid}",
        summary_hash=f"h-{mid}", created_at=NOW,
    )


@pytest.fixture()
def store():
    s = QdrantEpisodicStore(collection_name="test_pair_judge", vector_size=3,
                            client=QdrantClient(":memory:"))
    for r in (rec("m1", "日本核电", "2040 年核电占比约两成"),
              rec("m2", "中国风光", "2025 年风光合计并网 18.4 亿千瓦")):
        s.upsert(r, build_lexical_data(r.query, r.summary))
    return s


def make(store, gate):
    return EpisodicMemoryManager(
        store=store, embeddings=FakeEmbeddings(), scope="default",
        embedding_model="ollama:bge-m3", rerank=FakeRerank(), rerank_min_score=0.0,
        year_gate=False, llm_gate=True, llm_gate_call=gate, gate_cfg=CFG,
        multifact_coverage=False, combination_check=False,
        judge_fail_closed=True, gate_mode="single", gate_complement_mode="c_plus",
        pair_judge=True, subq_gaps=False,
    )


def routing_gate(pair_value, judge_rule=None):
    def card_of(user):
        return str(user).split("候选记忆：")[-1]

    async def gate(*, messages, **kwargs):
        system = str(messages[0].get("content", ""))
        user = str(messages[1].get("content", "")) if len(messages) > 1 else ""
        if "候选记忆 A" in user:
            return '{"pair": %s}' % ("true" if pair_value else "false")
        if "查询分解器" in system:
            return '["日本占比多少", "中国风光多少"]'
        if "本次只判断其中一个子问题" in user:
            return '{"answerable": false}'
        if "覆盖核对员" in system:
            return "[]"
        # 单卡判定：按内容路由
        if judge_rule:
            return judge_rule(card_of(user))
        return '{"answerable": false}'
    return gate


@pytest.mark.asyncio
async def test_pair_pass_adds_second_card(store):
    # m1 单卡放行、m2 单卡拒绝；配对判定通过 → 两张都交付
    gate = routing_gate(True, judge_rule=lambda u: '{"answerable": true}' if "核电" in u else '{"answerable": false}')
    result = await make(store, gate).recall(QUERY)
    assert set(result.memory_ids) == {"m1", "m2"}


@pytest.mark.asyncio
async def test_pair_reject_keeps_single(store):
    gate = routing_gate(False, judge_rule=lambda u: '{"answerable": true}' if "核电" in u else '{"answerable": false}')
    result = await make(store, gate).recall(QUERY)
    assert result.memory_ids == ["m1"]
