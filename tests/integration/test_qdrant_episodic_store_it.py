"""主链路集成测试：真实 Qdrant 容器上的情景记忆存储与混合召回。

用 Testcontainers 临时拉起 qdrant/qdrant:v1.19.0（与 docker-compose 固定版本一致），
验证：建集合与载荷索引（含 memory_id）、写入/去重/检索/按编号取回/使用计数/作用域删除，
以及 EpisodicMemoryManager 在真实 Qdrant 上完成混合召回并交付记忆。
"""

from __future__ import annotations

from datetime import datetime, timezone
from types import SimpleNamespace

import pytest
from qdrant_client import QdrantClient

from gpt_researcher.memory.episodic_memory import EpisodicMemoryManager
from gpt_researcher.memory.lexical_profile import build_lexical_data
from gpt_researcher.memory.memory_models import EpisodicMemoryRecord
from gpt_researcher.memory.qdrant_store import QdrantEpisodicStore

pytestmark = [pytest.mark.integration]

NOW = datetime.now(timezone.utc)
VECTOR_SIZE = 8
EMBEDDING_MODEL = "test:bge-m3"


def _record(memory_id: str, *, scope: str = "it-scope", vector=None, **overrides):
    values = {
        "id": memory_id,
        "scope": scope,
        "query": f"查询-{memory_id}",
        "summary": f"摘要-{memory_id}：关于电动车续航与充电速度的结论。",
        "source_urls": [f"https://example.test/{memory_id}"],
        "embedding": list(vector or [1.0] + [0.0] * (VECTOR_SIZE - 1)),
        "embedding_model": EMBEDDING_MODEL,
        "embedding_dim": VECTOR_SIZE,
        "run_id": f"run-{memory_id}",
        "summary_hash": f"hash-{memory_id}",
        "created_at": NOW,
    }
    values.update(overrides)
    return EpisodicMemoryRecord(**values)


@pytest.fixture(scope="module")
def qdrant_container():
    """启动一次性 Qdrant 容器；中件层不可用时直接显式失败（不静默跳过）。"""
    from testcontainers.core.container import DockerContainer
    from testcontainers.core.wait_strategies import LogMessageWaitStrategy

    container = DockerContainer("qdrant/qdrant:v1.19.0").with_exposed_ports(6333, 6334)
    # 必须先设等待策略再 start()：容器启动后端口映射才可查（CI 与环境一致用日志就绪）
    container.waiting_for(
        LogMessageWaitStrategy(
            ".*Actix runtime found; starting in Actix runtime.*"
        ).with_startup_timeout(180)
    )
    container.start()
    try:
        yield container
    finally:
        container.stop()


@pytest.fixture()
def store(qdrant_container) -> QdrantEpisodicStore:
    host = qdrant_container.get_container_host_ip()
    port = qdrant_container.get_exposed_port(6333)
    client = QdrantClient(host=host, port=port)
    collection = "it_episodic"
    if client.collection_exists(collection):
        client.delete_collection(collection)
    return QdrantEpisodicStore(
        collection_name=collection,
        vector_size=VECTOR_SIZE,
        client=client,
    )


def test_store_creates_payload_indexes_including_memory_id(store):
    store.upsert(_record("m1"), build_lexical_data("查询-m1", "摘要-m1"))
    info = store._client.get_collection(store._collection)
    assert "memory_id" in info.payload_schema
    assert "scope" in info.payload_schema


def test_upsert_search_get_mark_used_and_delete_scope(store):
    assert store.upsert(_record("m1"), build_lexical_data("查询-m1", "摘要-m1")) == "written"
    assert store.upsert(_record("m2"), build_lexical_data("查询-m2", "摘要-m2")) == "written"
    # 同摘要哈希的另一次研究应被判重跳过
    assert (
        store.upsert(
            _record("m3", run_id="run-other", summary_hash="hash-m1"),
            build_lexical_data("查询-m3", "摘要-m3"),
        )
        == "duplicate"
    )
    assert store.count(scope="it-scope") == 2

    hits = store.search_candidates(scope="it-scope", embedding_model=EMBEDDING_MODEL)
    assert [hit.record.id for hit in hits] == ["m1", "m2"]

    found = store.get_by_memory_id("m1", scope="it-scope")
    assert found is not None and found.record.summary.startswith("摘要-m1")

    store.mark_used(["m1"])
    after = store.get_by_memory_id("m1", scope="it-scope")
    assert after is not None and after.record.use_count == 1 and after.record.last_used_at is not None

    assert store.delete_scope("it-scope") == 2
    assert store.count(scope="it-scope") == 0


class _FakeEmbeddings:
    def embed_query(self, text):
        return [1.0] + [0.0] * (VECTOR_SIZE - 1)


class _FakeRerank:
    async def rerank(self, query, candidates):
        return SimpleNamespace(
            scores={memory_id: 0.9 for memory_id, _text in candidates},
            model_revision="fake-reranker@it",
        )


@pytest.mark.asyncio
async def test_manager_recall_against_real_qdrant(store):
    store.upsert(
        _record("m1", query="电动车续航测试", summary="电动车续航里程与充电速度"),
        build_lexical_data("电动车续航测试", "电动车续航里程与充电速度"),
    )
    upserted = _record(
        "m2",
        query="面包烘焙教程",
        summary="面包发酵与烘焙温度",
        embedding=[0.0, 1.0] + [0.0] * (VECTOR_SIZE - 2),
        summary_hash="hash-m2",
        run_id="run-m2",
    )
    store.upsert(upserted, build_lexical_data("面包烘焙教程", "面包发酵与烘焙温度"))

    manager = EpisodicMemoryManager(
        store=store,
        embeddings=_FakeEmbeddings(),
        scope="it-scope",
        embedding_model=EMBEDDING_MODEL,
        rerank=_FakeRerank(),
        rerank_min_score=0.0,
        freeze_usage=False,
    )
    result = await manager.recall("电动车续航")

    assert result.memory_ids == ["m1"]
    assert result.documents and result.documents[0].content
    hit = store.get_by_memory_id("m1", scope="it-scope")
    assert hit is not None and hit.record.use_count == 1
