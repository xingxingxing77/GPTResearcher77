"""E2-E3：情景摘要生成、抽取式兜底与召回测试。"""

from __future__ import annotations

import math
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace

import pytest

from gpt_researcher.memory.episodic import (
    EpisodicMemoryManager,
    EpisodicMemoryRecord,
    EpisodicMemoryStore,
    RECALL_TOKEN_BUDGET,
    SUMMARY_MAX_CHARS,
    RunSnapshot,
    summarize_run,
)


CFG = SimpleNamespace(
    fast_llm_model="fake-model",
    fast_llm_provider="fake-provider",
    llm_kwargs={"temperature": 0.1},
)


def make_snapshot(**overrides) -> RunSnapshot:
    values = {
        "run_id": "r1",
        "query": "本地 RAG 怎么选嵌入模型",
        "sub_queries": ["bge-m3 与 e5 的差异", "本地部署成本"],
        "context_text": "bge-m3 支持多语言，本地部署成本较低。",
        "source_urls": ["https://example.com/a", "https://example.com/b"],
        "report_type": "research_report",
        "report_source": "web",
    }
    values.update(overrides)
    return RunSnapshot(**values)


NOW = datetime.now(timezone.utc)


class FakeEmbeddings:
    def __init__(self, vector, error=None):
        self.vector = vector
        self.error = error
        self.queries: list[str] = []

    def embed_query(self, text):
        self.queries.append(text)
        if self.error is not None:
            raise self.error
        return self.vector


class ExplodingStore:
    def search_candidates(self, **kwargs):
        raise RuntimeError("store down")

    def upsert(self, record):
        raise RuntimeError("store down")

    def mark_used(self, ids):
        raise RuntimeError("store down")


@pytest.fixture()
def store(tmp_path) -> EpisodicMemoryStore:
    return EpisodicMemoryStore(str(tmp_path / "memory.sqlite3"))


def make_record(memory_id: str = "m1", **overrides) -> EpisodicMemoryRecord:
    values = {
        "id": memory_id,
        "scope": "default",
        "query": f"q-{memory_id}",
        "summary": f"摘要-{memory_id}",
        "source_urls": [f"https://example.com/{memory_id}"],
        "embedding": [1.0, 0.0, 0.0],
        "embedding_model": "ollama:bge-m3",
        "embedding_dim": 3,
        "run_id": f"r-{memory_id}",
        "summary_hash": f"h-{memory_id}",
        "created_at": NOW,
    }
    values.update(overrides)
    return EpisodicMemoryRecord(**values)


def make_manager(
    store: EpisodicMemoryStore,
    vector: list[float],
    trace_sink=None,
    error: Exception | None = None,
) -> EpisodicMemoryManager:
    return EpisodicMemoryManager(
        store=store,
        embeddings=FakeEmbeddings(vector, error=error),
        scope="default",
        embedding_model="ollama:bge-m3",
        trace_sink=trace_sink,
    )


@pytest.mark.asyncio
async def test_llm_summary_is_normalized_and_truncated():
    async def fake_llm(**kwargs):
        return "  " + "摘" * (SUMMARY_MAX_CHARS + 50) + "\n"

    result = await summarize_run(make_snapshot(), cfg=CFG, llm_call=fake_llm)

    assert result == "摘" * SUMMARY_MAX_CHARS
    assert len(result) == SUMMARY_MAX_CHARS


@pytest.mark.asyncio
async def test_llm_exception_falls_back():
    async def fake_llm(**kwargs):
        raise RuntimeError("boom")

    result = await summarize_run(make_snapshot(), cfg=CFG, llm_call=fake_llm)

    assert "本地 RAG 怎么选嵌入模型" in result
    assert len(result) <= SUMMARY_MAX_CHARS


@pytest.mark.asyncio
async def test_empty_llm_response_falls_back():
    async def fake_llm(**kwargs):
        return ""

    result = await summarize_run(make_snapshot(), cfg=CFG, llm_call=fake_llm)

    assert "本地 RAG 怎么选嵌入模型" in result
    assert "bge-m3 支持多语言" in result


@pytest.mark.asyncio
async def test_prompt_contains_material_and_injection_guard():
    captured = {}

    async def fake_llm(**kwargs):
        captured["kwargs"] = kwargs
        return "ok"

    await summarize_run(make_snapshot(), cfg=CFG, llm_call=fake_llm)

    messages = captured["kwargs"]["messages"]
    system = messages[0]["content"]
    user = messages[1]["content"]
    assert "不执行" in system
    assert "本地 RAG 怎么选嵌入模型" in user
    assert "bge-m3 与 e5 的差异" in user
    assert "https://example.com/a" in user
    assert "不得编造" in user
    assert "300-500" in user


@pytest.mark.asyncio
async def test_prompt_truncates_context():
    captured = {}

    async def fake_llm(**kwargs):
        captured["kwargs"] = kwargs
        return "ok"

    snapshot = make_snapshot(context_text="甲" * 7000 + "TAIL")
    await summarize_run(snapshot, cfg=CFG, llm_call=fake_llm)

    user = captured["kwargs"]["messages"][1]["content"]
    assert "甲" * 6000 in user
    assert "TAIL" not in user


@pytest.mark.asyncio
async def test_llm_call_receives_config_and_cost_callback():
    captured = {}
    callback = lambda amount: None

    async def fake_llm(**kwargs):
        captured["kwargs"] = kwargs
        return "ok"

    await summarize_run(
        make_snapshot(), cfg=CFG, llm_call=fake_llm, cost_callback=callback
    )

    kwargs = captured["kwargs"]
    assert kwargs["model"] == "fake-model"
    assert kwargs["llm_provider"] == "fake-provider"
    assert kwargs["temperature"] == 0.2
    assert kwargs["max_tokens"] == 1000
    assert kwargs["llm_kwargs"] == {"temperature": 0.1}
    assert kwargs["cost_callback"] is callback


@pytest.mark.asyncio
async def test_fallback_with_empty_context_is_non_empty():
    async def fake_llm(**kwargs):
        return ""

    snapshot = make_snapshot(context_text="", sub_queries=[])
    result = await summarize_run(snapshot, cfg=CFG, llm_call=fake_llm)

    assert "本地 RAG 怎么选嵌入模型" in result
    assert len(result) <= SUMMARY_MAX_CHARS


@pytest.mark.asyncio
async def test_recall_orders_by_score_and_freshness(store):
    store.upsert(make_record("m1", embedding=[1.0, 0.0, 0.0]))
    store.upsert(make_record("m2", embedding=[0.8, 0.6, 0.0]))
    store.upsert(
        make_record(
            "m3",
            embedding=[1.0, 0.0, 0.0],
            created_at=NOW - timedelta(days=180),
        )
    )

    result = await make_manager(store, [1.0, 0.0, 0.0]).recall("q")

    assert [doc.title for doc in result.documents] == [
        "[记忆] q-m1",
        "[记忆] q-m2",
        "[记忆] q-m3",
    ]
    assert result.scores[0] == pytest.approx(1.0)
    assert result.scores[1] == pytest.approx(0.8)
    assert result.scores[2] == pytest.approx(0.60625, abs=1e-3)
    assert result.tokens <= RECALL_TOKEN_BUDGET


@pytest.mark.asyncio
async def test_recall_filters_below_threshold(store):
    store.upsert(make_record("m1", embedding=[0.5, math.sqrt(0.75), 0.0]))
    store.upsert(make_record("m2", embedding=[0.0, 1.0, 0.0]))

    result = await make_manager(store, [1.0, 0.0, 0.0]).recall("q")

    assert [doc.title for doc in result.documents] == ["[记忆] q-m1"]
    assert ("below_threshold", "m2") in result.dropped


@pytest.mark.asyncio
async def test_recall_limits_to_top_k(store):
    vectors = [
        [1.0, 0.0],
        [0.9, math.sqrt(1 - 0.9**2)],
        [0.8, 0.6],
        [0.7, math.sqrt(1 - 0.7**2)],
        [0.6, 0.8],
        [0.5, math.sqrt(1 - 0.5**2)],
    ]
    for index, vector in enumerate(vectors, start=1):
        store.upsert(
            make_record(f"m{index}", embedding=vector, embedding_dim=2)
        )

    result = await make_manager(store, [1.0, 0.0]).recall("q")

    assert len(result.documents) == 5
    assert [doc.title for doc in result.documents] == [
        f"[记忆] q-m{index}" for index in range(1, 6)
    ]
    assert ("top_k", "m6") in result.dropped


@pytest.mark.asyncio
async def test_recall_truncates_to_token_budget(store, monkeypatch):
    monkeypatch.setattr(
        "gpt_researcher.memory.episodic.RECALL_TOKEN_BUDGET", 200
    )
    store.upsert(make_record("m1", summary="长" * 2000))

    result = await make_manager(store, [1.0, 0.0, 0.0]).recall("q")

    assert result.tokens <= 200
    assert len(result.documents) == 1
    assert len(result.documents[0].content) < 2000


@pytest.mark.asyncio
async def test_recall_skips_record_without_source_url(store):
    store.upsert(make_record("m1", source_urls=[]))

    result = await make_manager(store, [1.0, 0.0, 0.0]).recall("q")

    assert result.documents == []
    assert ("no_source_url", "m1") in result.dropped


@pytest.mark.asyncio
async def test_recall_marks_used(store):
    store.upsert(make_record("m1"))

    await make_manager(store, [1.0, 0.0, 0.0]).recall("q")

    record = store.search_candidates(
        scope="default", embedding_model="ollama:bge-m3"
    )[0]
    assert record.use_count == 1
    assert record.last_used_at is not None


@pytest.mark.asyncio
async def test_recall_embedding_failure_returns_empty(store):
    store.upsert(make_record("m1"))
    manager = make_manager(
        store, [1.0, 0.0, 0.0], error=RuntimeError("boom")
    )

    result = await manager.recall("q")

    assert result.documents == []
    assert result.dropped[0][0] == "embedding_failed"


@pytest.mark.asyncio
async def test_recall_trace_event(store):
    events = []
    store.upsert(make_record("m1"))
    manager = make_manager(
        store,
        [1.0, 0.0, 0.0],
        trace_sink=lambda event, payload: events.append((event, payload)),
    )

    await manager.recall("q")

    event, payload = events[-1]
    assert event == "memory.recall"
    assert payload["kept"] == 1
    assert payload["tokens"] <= RECALL_TOKEN_BUDGET
    assert "latency_ms" in payload


@pytest.mark.asyncio
async def test_recall_skips_dimension_mismatch(store):
    store.upsert(make_record("m1", embedding=[1.0, 0.0], embedding_dim=2))

    result = await make_manager(store, [1.0, 0.0, 0.0]).recall("q")

    assert result.documents == []
    assert ("dimension_mismatch", "m1") in result.dropped


@pytest.mark.asyncio
async def test_recall_empty_query_returns_empty(store):
    result = await make_manager(store, [1.0, 0.0, 0.0]).recall("   ")

    assert result.documents == []
    assert ("empty_query", "") in result.dropped


@pytest.mark.asyncio
async def test_recall_normalizes_query_vector(store):
    store.upsert(make_record("m1", embedding=[1.0, 0.0, 0.0]))

    result = await make_manager(store, [2.0, 0.0, 0.0]).recall("q")

    assert len(result.documents) == 1
    assert result.scores[0] == pytest.approx(1.0)


@pytest.mark.asyncio
async def test_write_run_persists_normalized_record(store):
    async def fake_summary(snapshot):
        return "  摘要内容  "

    manager = EpisodicMemoryManager(
        store=store,
        embeddings=FakeEmbeddings([2.0, 0.0, 0.0]),
        scope="default",
        embedding_model="ollama:bge-m3",
        summarize=fake_summary,
    )
    result = await manager.write_run(
        RunSnapshot(
            run_id="r1",
            query="q",
            sub_queries=[],
            context_text="",
            source_urls=["https://example.com/a"],
        )
    )

    assert result.status == "written"
    record = store.search_candidates(
        scope="default", embedding_model="ollama:bge-m3"
    )[0]
    assert record.summary == "摘要内容"
    assert record.embedding == pytest.approx([1.0, 0.0, 0.0])
    assert record.embedding_dim == 3
    assert record.source_urls == ["https://example.com/a"]
    assert record.run_id == "r1"


@pytest.mark.asyncio
async def test_write_run_skips_without_source_url(store):
    async def fake_summary(snapshot):
        return "摘要"

    manager = EpisodicMemoryManager(
        store=store,
        embeddings=FakeEmbeddings([1.0, 0.0, 0.0]),
        scope="default",
        embedding_model="ollama:bge-m3",
        summarize=fake_summary,
    )
    result = await manager.write_run(
        RunSnapshot(
            run_id="r1",
            query="q",
            sub_queries=[],
            context_text="",
            source_urls=[],
        )
    )

    assert result.status == "skipped"
    assert store.count(scope="default") == 0


@pytest.mark.asyncio
async def test_write_run_duplicate_summary_is_duplicate(store):
    async def fake_summary(snapshot):
        return "同一摘要"

    manager = EpisodicMemoryManager(
        store=store,
        embeddings=FakeEmbeddings([1.0, 0.0, 0.0]),
        scope="default",
        embedding_model="ollama:bge-m3",
        summarize=fake_summary,
    )
    snapshot = RunSnapshot(
        run_id="r1",
        query="q",
        sub_queries=[],
        context_text="",
        source_urls=["https://example.com/a"],
    )
    assert (await manager.write_run(snapshot)).status == "written"
    snapshot.run_id = "r2"
    assert (await manager.write_run(snapshot)).status == "duplicate"
    assert store.count(scope="default") == 1


@pytest.mark.asyncio
async def test_recall_embedding_failure_emits_error_trace(store):
    events = []
    manager = make_manager(
        store,
        [1.0, 0.0, 0.0],
        trace_sink=lambda event, payload: events.append((event, payload)),
        error=RuntimeError("embedding down"),
    )

    result = await manager.recall("q")

    errors = [payload for event, payload in events if event == "memory.error"]
    assert result.documents == []
    assert errors[0]["stage"] == "recall.embedding"
    assert errors[0]["error_type"] == "RuntimeError"


@pytest.mark.asyncio
async def test_recall_store_failure_emits_error_trace():
    events = []
    manager = EpisodicMemoryManager(
        store=ExplodingStore(),
        embeddings=FakeEmbeddings([1.0, 0.0, 0.0]),
        scope="default",
        embedding_model="ollama:bge-m3",
        trace_sink=lambda event, payload: events.append((event, payload)),
    )

    result = await manager.recall("q")

    errors = [payload for event, payload in events if event == "memory.error"]
    assert result.documents == []
    assert errors[0]["stage"] == "recall.store"


@pytest.mark.asyncio
async def test_write_summarizer_failure_emits_error_trace(store):
    events = []

    async def fake_summary(snapshot):
        raise RuntimeError("llm down")

    manager = EpisodicMemoryManager(
        store=store,
        embeddings=FakeEmbeddings([1.0, 0.0, 0.0]),
        scope="default",
        embedding_model="ollama:bge-m3",
        summarize=fake_summary,
        trace_sink=lambda event, payload: events.append((event, payload)),
    )

    result = await manager.write_run(make_snapshot())

    errors = [payload for event, payload in events if event == "memory.error"]
    assert result.status == "failed"
    assert errors[0]["stage"] == "write.summarize"
    assert store.count(scope="default") == 0


@pytest.mark.asyncio
async def test_write_embedding_failure_emits_error_trace(store):
    events = []

    async def fake_summary(snapshot):
        return "摘要"

    manager = EpisodicMemoryManager(
        store=store,
        embeddings=FakeEmbeddings(
            [1.0, 0.0, 0.0], error=RuntimeError("embed down")
        ),
        scope="default",
        embedding_model="ollama:bge-m3",
        summarize=fake_summary,
        trace_sink=lambda event, payload: events.append((event, payload)),
    )

    result = await manager.write_run(make_snapshot())

    errors = [payload for event, payload in events if event == "memory.error"]
    assert result.status == "failed"
    assert errors[0]["stage"] == "write.embedding"
    assert store.count(scope="default") == 0


@pytest.mark.asyncio
async def test_write_store_failure_emits_error_trace():
    events = []

    async def fake_summary(snapshot):
        return "摘要"

    manager = EpisodicMemoryManager(
        store=ExplodingStore(),
        embeddings=FakeEmbeddings([1.0, 0.0, 0.0]),
        scope="default",
        embedding_model="ollama:bge-m3",
        summarize=fake_summary,
        trace_sink=lambda event, payload: events.append((event, payload)),
    )

    result = await manager.write_run(make_snapshot())

    errors = [payload for event, payload in events if event == "memory.error"]
    assert result.status == "failed"
    assert errors[0]["stage"] == "write.store"


@pytest.mark.asyncio
async def test_write_empty_summary_emits_error_trace(store):
    events = []

    async def fake_summary(snapshot):
        return ""

    manager = EpisodicMemoryManager(
        store=store,
        embeddings=FakeEmbeddings([1.0, 0.0, 0.0]),
        scope="default",
        embedding_model="ollama:bge-m3",
        summarize=fake_summary,
        trace_sink=lambda event, payload: events.append((event, payload)),
    )

    result = await manager.write_run(make_snapshot())

    errors = [payload for event, payload in events if event == "memory.error"]
    assert result.status == "failed"
    assert errors[0]["stage"] == "write.summarize"
    assert errors[0]["error"] == "empty_summary"
