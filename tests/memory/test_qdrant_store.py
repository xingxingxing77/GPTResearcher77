"""D3：QdrantEpisodicStore 契约测试（in-memory 模式，不依赖容器）。"""

from __future__ import annotations

from datetime import datetime, timezone

import pytest
from qdrant_client import QdrantClient

from gpt_researcher.memory.episodic_memory import EpisodicMemoryRecord
from gpt_researcher.memory.lexical_profile import build_lexical_data
from gpt_researcher.memory.qdrant_store import (
    AmbiguousWriteError,
    QdrantEpisodicStore,
    deterministic_point_id,
)


CREATED_AT = datetime(2026, 11, 7, 8, 0, tzinfo=timezone.utc)


def make_record(**overrides) -> EpisodicMemoryRecord:
    values = {
        "id": "m1",
        "scope": "default",
        "query": "本地大模型如何做检索增强",
        "summary": "本次研究梳理了本地 RAG 的检索与压缩流程。",
        "source_urls": ["https://example.com/a"],
        "embedding": [1.0, 0.0, 0.0],
        "embedding_model": "ollama:bge-m3",
        "embedding_dim": 3,
        "run_id": "r1",
        "summary_hash": "h1",
        "created_at": CREATED_AT,
    }
    values.update(overrides)
    return EpisodicMemoryRecord(**values)


@pytest.fixture()
def store() -> QdrantEpisodicStore:
    client = QdrantClient(":memory:")
    return QdrantEpisodicStore(
        collection_name="test_episodic",
        vector_size=3,
        client=client,
    )


def search(store: QdrantEpisodicStore, scope="default", model="ollama:bge-m3"):
    return store.search_candidates(scope=scope, embedding_model=model)


def test_roundtrip_keeps_record_fields(store: QdrantEpisodicStore):
    lexical = build_lexical_data(make_record().query, make_record().summary)
    assert store.upsert(make_record(), lexical) == "written"

    hits = search(store)
    assert len(hits) == 1
    record, hit_lexical = hits[0].record, hits[0].lexical
    assert record.id == "m1"
    assert record.summary == "本次研究梳理了本地 RAG 的检索与压缩流程。"
    assert record.source_urls == ["https://example.com/a"]
    assert record.embedding == pytest.approx([1.0, 0.0, 0.0])
    assert record.created_at == CREATED_AT
    assert record.last_used_at is None
    assert record.use_count == 0
    assert record.status == "active"
    assert hit_lexical is not None
    assert hit_lexical.document_length > 0
    assert hit_lexical.profile_id == lexical.profile_id
    assert "rag" in hit_lexical.term_frequencies


def test_deterministic_point_id_same_run_is_update(store: QdrantEpisodicStore):
    assert store.upsert(make_record()) == "written"
    updated = make_record(
        id="m2",
        summary="更新后的摘要。",
        summary_hash="h2",
        source_urls=["https://example.com/b"],
        embedding=[0.0, 1.0, 0.0],
        created_at=datetime(2026, 11, 8, 8, 0, tzinfo=timezone.utc),
    )
    assert store.upsert(updated) == "written"
    assert store.count(scope="default") == 1

    record = search(store)[0].record
    # 同研究更新：保留旧逻辑编号、创建时间与使用计数
    assert record.id == "m1"
    assert record.summary == "更新后的摘要。"
    assert record.created_at == CREATED_AT


def test_duplicate_summary_hash_is_skipped(store: QdrantEpisodicStore):
    assert store.upsert(make_record()) == "written"
    duplicate = make_record(id="m2", run_id="r2", summary_hash="h1")
    assert store.upsert(duplicate) == "duplicate"
    assert store.count(scope="default") == 1


def test_scope_filters_candidates(store: QdrantEpisodicStore):
    store.upsert(make_record(id="m1", run_id="r1", summary_hash="h1"))
    store.upsert(
        make_record(id="m2", scope="other", run_id="r2", summary_hash="h2")
    )
    assert len(search(store)) == 1
    assert len(search(store, scope="other")) == 1
    assert store.count(scope="default") == 1
    assert store.count(scope="other") == 1


def test_embedding_model_filters_candidates(store: QdrantEpisodicStore):
    store.upsert(make_record(id="m1", run_id="r1", summary_hash="h1"))
    store.upsert(
        make_record(
            id="m2",
            run_id="r2",
            summary_hash="h2",
            embedding_model="openai:text-embedding-3-small",
        )
    )
    assert [hit.record.id for hit in search(store)] == ["m1"]


def test_status_filters_candidates(store: QdrantEpisodicStore):
    store.upsert(make_record(id="m1", run_id="r1", summary_hash="h1"))
    store.upsert(
        make_record(
            id="m2", run_id="r2", summary_hash="h2", status="archived"
        )
    )
    assert [hit.record.id for hit in search(store)] == ["m1"]


def test_mark_used_updates_time_and_count(store: QdrantEpisodicStore):
    store.upsert(make_record())
    store.mark_used(["m1"])
    record = search(store)[0].record
    assert record.use_count == 1
    assert record.last_used_at is not None
    store.mark_used(["m1"])
    record = search(store)[0].record
    assert record.use_count == 2


def test_mark_used_missing_id_is_noop(store: QdrantEpisodicStore):
    store.mark_used(["missing"])  # 不抛异常
    store.mark_used([])


def test_delete_scope_only_removes_target(store: QdrantEpisodicStore):
    store.upsert(make_record(id="m1", run_id="r1", summary_hash="h1"))
    store.upsert(
        make_record(id="m2", scope="other", run_id="r2", summary_hash="h2")
    )
    assert store.delete_scope("default") == 1
    assert store.count(scope="default") == 0
    assert store.count(scope="other") == 1


@pytest.mark.parametrize(
    "kwargs",
    [
        {"embedding": [], "embedding_dim": 0},
        {"embedding": [0.0, 0.0, 0.0]},
        {"embedding": [float("nan"), 0.0, 0.0]},
        {"embedding": [float("inf"), 0.0, 0.0]},
    ],
)
def test_invalid_vectors_are_rejected(store: QdrantEpisodicStore, kwargs):
    with pytest.raises(ValueError):
        store.upsert(make_record(**kwargs))


def test_embedding_dim_mismatch_is_rejected(store: QdrantEpisodicStore):
    with pytest.raises(ValueError):
        store.upsert(make_record(embedding_dim=4))


def test_missing_sources_are_rejected(store: QdrantEpisodicStore):
    with pytest.raises(ValueError):
        store.upsert(make_record(source_urls=[]))
    with pytest.raises(ValueError):
        store.upsert(make_record(source_urls=["", "   "]))


def test_source_urls_dedupe_and_cap_at_ten(store: QdrantEpisodicStore):
    urls = [f"https://example.com/{i}" for i in range(15)]
    store.upsert(make_record(source_urls=urls))
    hit = search(store)[0]
    assert len(hit.record.source_urls) == 10
    assert len(set(hit.record.source_urls)) == 10


def test_point_id_is_deterministic():
    first = deterministic_point_id("default", "run-1")
    second = deterministic_point_id("default", "run-1")
    other = deterministic_point_id("default", "run-2")
    assert first == second
    assert first != other


def test_upsert_failure_with_matching_point_verifies_written(
    store: QdrantEpisodicStore, monkeypatch
):
    record = make_record()
    assert store.upsert(record) == "written"

    def broken_upsert(*args, **kwargs):
        raise RuntimeError("network down")

    monkeypatch.setattr(store._client, "upsert", broken_upsert)
    # 同一点已存在且指纹一致：核对后返回 written，不抛异常
    assert store.upsert(make_record(summary_hash="h1")) == "written"

    # 新 run 且网络异常：无法核对 → AmbiguousWriteError
    with pytest.raises(AmbiguousWriteError):
        store.upsert(make_record(run_id="r-other", summary_hash="h-other"))


def test_get_by_memory_id(store: QdrantEpisodicStore):
    store.upsert(make_record())
    hit = store.get_by_memory_id("m1", scope="default")
    assert hit is not None and hit.record.id == "m1"
    assert store.get_by_memory_id("missing") is None


def test_search_orders_by_created_time(store: QdrantEpisodicStore):
    store.upsert(
        make_record(
            id="m-old",
            run_id="r-old",
            summary_hash="h-old",
            created_at=datetime(2026, 1, 1, tzinfo=timezone.utc),
        )
    )
    store.upsert(make_record(id="m-new", run_id="r-new", summary_hash="h-new"))
    assert [hit.record.id for hit in search(store)] == ["m-old", "m-new"]
