"""E7.1：摘要/嵌入超时保护测试。"""

from __future__ import annotations

import asyncio
import time
from types import SimpleNamespace

import pytest

from gpt_researcher.memory import episodic
from gpt_researcher.memory.episodic import (
    EpisodicMemoryManager,
    EpisodicMemoryStore,
    RunSnapshot,
    summarize_run,
)


class SlowEmbeddings:
    def __init__(self, vector, delay=0.2):
        self.vector = vector
        self.delay = delay

    def embed_query(self, text):
        time.sleep(self.delay)
        return self.vector


def make_snapshot() -> RunSnapshot:
    return RunSnapshot(
        run_id="r1",
        query="超时测试查询",
        sub_queries=[],
        context_text="超时测试上下文",
        source_urls=["https://example.com/a"],
    )


@pytest.fixture()
def store(tmp_path) -> EpisodicMemoryStore:
    return EpisodicMemoryStore(str(tmp_path / "memory.sqlite3"))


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
async def test_recall_embedding_timeout_returns_empty_and_traces(
    store, monkeypatch
):
    monkeypatch.setattr(episodic, "EMBEDDING_TIMEOUT_SECONDS", 0.01)
    events = []
    manager = EpisodicMemoryManager(
        store=store,
        embeddings=SlowEmbeddings([1.0, 0.0, 0.0]),
        scope="default",
        embedding_model="ollama:bge-m3",
        trace_sink=lambda event, payload: events.append((event, payload)),
    )

    started = time.perf_counter()
    result = await manager.recall("q")
    elapsed = time.perf_counter() - started

    errors = [payload for event, payload in events if event == "memory.error"]
    assert result.documents == []
    assert errors[0]["stage"] == "recall.embedding"
    assert errors[0]["error_type"] == "TimeoutError"
    assert elapsed < 1.0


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
