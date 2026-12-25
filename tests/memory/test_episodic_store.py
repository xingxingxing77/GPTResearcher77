"""E1：EpisodicMemoryStore 的 SQLite 行为测试。"""

from __future__ import annotations

from datetime import datetime, timezone

import pytest

from gpt_researcher.memory.episodic_memory import EpisodicMemoryRecord, EpisodicMemoryStore


CREATED_AT = datetime(2026, 11, 4, 8, 0, tzinfo=timezone.utc)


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
def store(tmp_path) -> EpisodicMemoryStore:
    return EpisodicMemoryStore(str(tmp_path / "memory.sqlite3"))


def test_schema_init_is_idempotent(tmp_path):
    path = str(tmp_path / "memory.sqlite3")
    EpisodicMemoryStore(path)
    reopened = EpisodicMemoryStore(path)
    assert reopened.count(scope="default") == 0


def test_roundtrip_keeps_record_fields(store):
    assert store.upsert(make_record()) == "written"

    records = store.search_candidates(
        scope="default", embedding_model="ollama:bge-m3"
    )
    assert len(records) == 1
    record = records[0]
    assert record.id == "m1"
    assert record.summary == "本次研究梳理了本地 RAG 的检索与压缩流程。"
    assert record.source_urls == ["https://example.com/a"]
    assert record.embedding == pytest.approx([1.0, 0.0, 0.0])
    assert record.created_at == CREATED_AT
    assert record.last_used_at is None
    assert record.use_count == 0
    assert record.status == "active"


def test_same_run_id_is_idempotent_and_updates(store):
    assert store.upsert(make_record()) == "written"

    updated = make_record(
        id="m2",
        summary="更新后的摘要。",
        summary_hash="h2",
        source_urls=["https://example.com/b"],
        embedding=[0.0, 1.0, 0.0],
        created_at=datetime(2026, 11, 5, 8, 0, tzinfo=timezone.utc),
    )
    assert store.upsert(updated) == "written"
    assert store.count(scope="default") == 1

    record = store.search_candidates(
        scope="default", embedding_model="ollama:bge-m3"
    )[0]
    assert record.id == "m1"
    assert record.summary == "更新后的摘要。"
    assert record.source_urls == ["https://example.com/b"]
    assert record.created_at == CREATED_AT


def test_duplicate_summary_hash_is_skipped(store):
    assert store.upsert(make_record()) == "written"

    duplicate = make_record(id="m2", run_id="r2", summary_hash="h1")
    assert store.upsert(duplicate) == "duplicate"
    assert store.count(scope="default") == 1


def test_scope_filters_candidates(store):
    store.upsert(make_record(id="m1", run_id="r1", summary_hash="h1"))
    store.upsert(
        make_record(id="m2", scope="other", run_id="r2", summary_hash="h2")
    )

    assert len(
        store.search_candidates(scope="default", embedding_model="ollama:bge-m3")
    ) == 1
    assert len(
        store.search_candidates(scope="other", embedding_model="ollama:bge-m3")
    ) == 1
    assert store.count(scope="default") == 1
    assert store.count(scope="other") == 1


def test_embedding_model_filters_candidates(store):
    store.upsert(make_record(id="m1", run_id="r1", summary_hash="h1"))
    store.upsert(
        make_record(
            id="m2",
            run_id="r2",
            summary_hash="h2",
            embedding_model="openai:text-embedding-3-small",
        )
    )

    records = store.search_candidates(
        scope="default", embedding_model="ollama:bge-m3"
    )
    assert [record.id for record in records] == ["m1"]


def test_status_filters_candidates(store):
    store.upsert(make_record(id="m1", run_id="r1", summary_hash="h1"))
    store.upsert(
        make_record(
            id="m2", run_id="r2", summary_hash="h2", status="archived"
        )
    )

    records = store.search_candidates(
        scope="default", embedding_model="ollama:bge-m3"
    )
    assert [record.id for record in records] == ["m1"]


def test_mark_used_updates_time_and_count(store):
    store.upsert(make_record())
    store.mark_used(["m1"])

    record = store.search_candidates(
        scope="default", embedding_model="ollama:bge-m3"
    )[0]
    assert record.use_count == 1
    assert record.last_used_at is not None

    store.mark_used(["m1"])
    record = store.search_candidates(
        scope="default", embedding_model="ollama:bge-m3"
    )[0]
    assert record.use_count == 2


def test_delete_scope_only_removes_target(store):
    store.upsert(make_record(id="m1", run_id="r1", summary_hash="h1"))
    store.upsert(
        make_record(id="m2", scope="other", run_id="r2", summary_hash="h2")
    )

    assert store.delete_scope("default") == 1
    assert store.count(scope="default") == 0
    assert store.count(scope="other") == 1


def test_embedding_dim_mismatch_is_rejected():
    with pytest.raises(ValueError):
        make_record(embedding_dim=4)


def test_store_normalizes_embedding_on_write(store):
    store.upsert(make_record(embedding=[2.0, 0.0, 0.0]))

    record = store.search_candidates(
        scope="default", embedding_model="ollama:bge-m3"
    )[0]
    assert record.embedding == pytest.approx([1.0, 0.0, 0.0])
