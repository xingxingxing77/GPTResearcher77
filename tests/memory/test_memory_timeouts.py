"""E7.1：摘要/嵌入超时保护测试（D4 混合语义：嵌入超时走关键词降级）。"""

from __future__ import annotations

import asyncio
import time
from datetime import datetime, timezone
from types import SimpleNamespace

import pytest
from qdrant_client import QdrantClient

from gpt_researcher.memory import episodic_memory as episodic
from gpt_researcher.memory.episodic_memory import (
    EpisodicMemoryManager,
    RunSnapshot,
    summarize_run,
)
from gpt_researcher.memory.lexical_profile import build_lexical_data
from gpt_researcher.memory.qdrant_store import QdrantEpisodicStore
from gpt_researcher.memory.rerank_client import RerankClient


class SlowEmbeddings:
    def __init__(self, vector, delay=0.2):
        self.vector = vector
        self.delay = delay

    def embed_query(self, text):
        time.sleep(self.delay)
        return self.vector


class FakeRerank:
    def __init__(self, default_score=1.0):
        self.default_score = default_score
        self.calls = 0

    async def rerank(self, query, candidates):
        self.calls += 1
        return SimpleNamespace(
            scores={memory_id: self.default_score for memory_id, _ in candidates},
            model_revision="fake@test",
        )


def make_snapshot() -> RunSnapshot:
    return RunSnapshot(
        run_id="r1",
        query="超时测试查询",
        sub_queries=[],
        context_text="超时测试上下文",
        source_urls=["https://example.com/a"],
    )


@pytest.fixture()
def store() -> QdrantEpisodicStore:
    return QdrantEpisodicStore(
        collection_name="test_timeouts", vector_size=3, client=QdrantClient(":memory:")
    )


def _seed(store: QdrantEpisodicStore) -> None:
    record = episodic.EpisodicMemoryRecord(
        id="m1", scope="default", query="超时测试查询", summary="超时测试摘要内容",
        source_urls=["https://example.com/a"], embedding=[1.0, 0.0, 0.0],
        embedding_model="ollama:bge-m3", embedding_dim=3, run_id="r-m1",
        summary_hash="h-m1", created_at=datetime.now(timezone.utc),
    )
    store.upsert(record, build_lexical_data(record.query, record.summary))


def _manager(store, embeddings, trace_sink=None) -> EpisodicMemoryManager:
    return EpisodicMemoryManager(
        store=store,
        embeddings=embeddings,
        scope="default",
        embedding_model="ollama:bge-m3",
        rerank=FakeRerank(),
        rerank_min_score=0.0,
        trace_sink=trace_sink,
    )


@pytest.mark.asyncio
async def test_summarize_run_timeout_falls_back(monkeypatch):
    monkeypatch.setattr(episodic, "SUMMARY_TIMEOUT_SECONDS", 0.01)
    cfg = SimpleNamespace(
        fast_llm_model="fake-model",
        fast_llm_provider="fake-provider",
        llm_kwargs={},
    )

    async def slow_llm(**kwargs):
        await asyncio.sleep(0.2)
        return "超时后不应采用"

    started = time.perf_counter()
    result = await summarize_run(make_snapshot(), cfg=cfg, llm_call=slow_llm)
    elapsed = time.perf_counter() - started

    assert "超时测试查询" in result
    assert "超时后不应采用" not in result
    assert elapsed < 1.0


@pytest.mark.asyncio
async def test_recall_embedding_timeout_degrades_to_keyword(store, monkeypatch):
    """嵌入超时 → 稠密路缺席，关键词候选经重排交付（研究继续）。"""
    monkeypatch.setattr(episodic, "EMBEDDING_TIMEOUT_SECONDS", 0.01)
    _seed(store)
    events = []
    rerank = FakeRerank()
    manager = _manager(
        store,
        SlowEmbeddings([1.0, 0.0, 0.0]),
        trace_sink=lambda event, payload: events.append((event, payload)),
    )
    manager.rerank = rerank

    started = time.perf_counter()
    result = await manager.recall("超时测试查询")
    elapsed = time.perf_counter() - started

    errors = [payload for event, payload in events if event == "memory.error"]
    assert errors[0]["stage"] == "recall.embedding"
    assert errors[0]["error_type"] == "TimeoutError"
    assert rerank.calls == 1
    assert result.memory_ids == ["m1"]
    assert any(reason == "dense_unavailable" for reason, _ in result.dropped)
    assert elapsed < 5.0


@pytest.mark.asyncio
async def test_write_embedding_timeout_returns_failed_and_traces(
    store, monkeypatch
):
    monkeypatch.setattr(episodic, "EMBEDDING_TIMEOUT_SECONDS", 0.01)
    events = []

    async def fake_summary(snapshot):
        return "摘要"

    manager = EpisodicMemoryManager(
        store=store,
        embeddings=SlowEmbeddings([1.0, 0.0, 0.0]),
        scope="default",
        embedding_model="ollama:bge-m3",
        summarize=fake_summary,
        rerank=FakeRerank(),
        rerank_min_score=0.0,
        trace_sink=lambda event, payload: events.append((event, payload)),
    )

    started = time.perf_counter()
    result = await manager.write_run(make_snapshot())
    elapsed = time.perf_counter() - started

    errors = [payload for event, payload in events if event == "memory.error"]
    assert result.status == "failed"
    assert errors[0]["stage"] == "write.embedding"
    assert errors[0]["error_type"] == "TimeoutError"
    assert store.count(scope="default") == 0
    assert elapsed < 1.0
