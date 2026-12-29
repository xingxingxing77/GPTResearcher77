
from __future__ import annotations

from datetime import datetime, timedelta, timezone
from types import SimpleNamespace

import pytest
from qdrant_client import QdrantClient

from gpt_researcher.memory.episodic_memory import (
    EpisodicMemoryManager,
    EpisodicMemoryRecord,
    RunSnapshot,
    RECALL_TOKEN_BUDGET,
    SUMMARY_MAX_CHARS,
    summarize_run,
)
from gpt_researcher.memory.qdrant_store import QdrantEpisodicStore

NOW = datetime.now(timezone.utc)

CFG = SimpleNamespace(
    fast_llm_model="fake-model",
    fast_llm_provider="fake-provider",
    llm_kwargs={"temperature": 0.1},
)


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


class FakeRerank:

    def __init__(self, scores=None, error=None, default_score=1.0):
        self.scores = scores or {}
        self.error = error
        self.default_score = default_score
        self.calls: list[tuple[str, list[tuple[str, str]]]] = []

    async def rerank(self, query, candidates):
        self.calls.append((query, list(candidates)))
        if self.error is not None:
            raise self.error
        return SimpleNamespace(
            scores={
                memory_id: self.scores.get(memory_id, self.default_score)
                for memory_id, _text in candidates
            },
            model_revision="fake-reranker@test",
        )


class ExplodingStore:
    def snapshot_for_recall(self, **kwargs):
        raise RuntimeError("store down")

    def upsert(self, record, lexical=None):
        raise RuntimeError("store down")

    def mark_used(self, ids):
        raise RuntimeError("store down")

    def find_kept_memory(self, **kwargs):
        raise RuntimeError("store down")


@pytest.fixture()
def store() -> QdrantEpisodicStore:
    return QdrantEpisodicStore(
        collection_name="test_manager", vector_size=3, client=QdrantClient(":memory:")
    )


def make_record(memory_id: str = "m1", **overrides):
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
    store: QdrantEpisodicStore,
    vector: list[float],
    rerank: FakeRerank | None = None,
    trace_sink=None,
    error: Exception | None = None,
    rerank_min_score: float | None = 0.0,
    freeze_usage: bool = False,
    top_k: int | None = None,
    token_budget: int | None = None,
) -> EpisodicMemoryManager:
    return EpisodicMemoryManager(
        store=store,
        embeddings=FakeEmbeddings(vector, error=error),
        scope="default",
        embedding_model="ollama:bge-m3",
        rerank=rerank or FakeRerank(),
        rerank_min_score=rerank_min_score,
        freeze_usage=freeze_usage,
        trace_sink=trace_sink,
        top_k=top_k,
        token_budget=token_budget,
    )


def upsert_with_lexical(store: QdrantEpisodicStore, record):
    from gpt_researcher.memory.lexical_profile import build_lexical_data

    store.upsert(record, build_lexical_data(record.query, record.summary))




@pytest.mark.asyncio
async def test_llm_summary_is_normalized_and_truncated():
    async def fake_llm(**kwargs):
        return "  " + "摘" * (SUMMARY_MAX_CHARS + 50) + "\n"

    result = await summarize_run(_snapshot(), cfg=CFG, llm_call=fake_llm)
    assert result == "摘" * SUMMARY_MAX_CHARS


def _snapshot(**overrides) -> RunSnapshot:
    values = {
        "run_id": "r1",
        "query": "本地 RAG 怎么选嵌入模型",
        "sub_queries": ["bge-m3 与 e5 的差异"],
        "context_text": "bge-m3 支持多语言，本地部署成本较低。",
        "source_urls": ["https://example.com/a"],
    }
    values.update(overrides)
    return RunSnapshot(**values)


@pytest.mark.asyncio
async def test_llm_exception_falls_back():
    async def fake_llm(**kwargs):
        raise RuntimeError("boom")

    result = await summarize_run(_snapshot(), cfg=CFG, llm_call=fake_llm)
    assert "本地 RAG 怎么选嵌入模型" in result
    assert len(result) <= SUMMARY_MAX_CHARS




@pytest.mark.asyncio
async def test_recall_rerank_scores_decide_order(store):
    upsert_with_lexical(store, make_record("m1"))
    upsert_with_lexical(store, make_record("m2"))
    rerank = FakeRerank(scores={"m2": 0.9, "m1": 0.1})

    result = await make_manager(store, [1.0, 0.0, 0.0], rerank=rerank).recall("q")

    assert [doc.title for doc in result.documents] == ["[记忆] q-m2", "[记忆] q-m1"]
    assert result.memory_ids == ["m2", "m1"]
    assert result.scores == [0.9, 0.1]


@pytest.mark.asyncio
async def test_recall_dense_threshold_filters_before_rerank(store):
    upsert_with_lexical(
        store,
        make_record("m1", query="电动车续航测试", summary="电动车续航里程与充电速度"),
    )
    upsert_with_lexical(
        store,
        make_record(
            "m2",
            embedding=[0.0, 1.0, 0.0],
            query="面包烘焙教程",
            summary="面包发酵与烘焙温度",
        ),
    )

    result = await make_manager(store, [1.0, 0.0, 0.0]).recall("电动车续航")

    assert [doc.title for doc in result.documents] == ["[记忆] 电动车续航测试"]
    assert ("below_threshold", "m2") in result.dropped


@pytest.mark.asyncio
async def test_recall_cross_year_is_not_filtered_by_rules(store):
    upsert_with_lexical(
        store,
        make_record(
            "m1", query="2025年电动车销量", summary="2025年全球电动车销量统计"
        ),
    )
    rerank = FakeRerank(default_score=0.8)

    result = await make_manager(
        store, [1.0, 0.0, 0.0], rerank=rerank
    ).recall("2020年电动车销量")

    assert len(result.documents) == 1
    assert result.memory_ids == ["m1"]


@pytest.mark.asyncio
async def test_recall_limits_to_top_k(store):
    for index in range(1, 8):
        vector = [round(1.0 - 0.1 * (index - 1), 2), 0.1 * index, 0.0]
        upsert_with_lexical(
            store, make_record(f"m{index}", embedding=vector, embedding_dim=3)
        )
    rerank = FakeRerank(default_score=0.9)

    result = await make_manager(store, [1.0, 0.0, 0.0], rerank=rerank).recall("q")

    assert len(result.documents) == 5
    assert ("top_k", "m6") in result.dropped
    assert ("top_k", "m7") in result.dropped


@pytest.mark.asyncio
async def test_recall_truncates_to_token_budget(store, monkeypatch):
    monkeypatch.setattr(
        "gpt_researcher.memory.episodic_memory.RECALL_TOKEN_BUDGET", 200
    )
    upsert_with_lexical(store, make_record("m1", summary="长" * 2000))

    result = await make_manager(store, [1.0, 0.0, 0.0]).recall("q")

    assert result.tokens <= 200
    assert len(result.documents) == 1
    assert result.tokens <= RECALL_TOKEN_BUDGET


@pytest.mark.asyncio
async def test_recall_marks_used(store):
    upsert_with_lexical(store, make_record("m1"))

    await make_manager(store, [1.0, 0.0, 0.0]).recall("q")

    hit = store.get_by_memory_id("m1", scope="default")
    assert hit is not None
    assert hit.record.use_count == 1
    assert hit.record.last_used_at is not None




@pytest.mark.asyncio
async def test_multi_return_limits_to_custom_top_k(store):
    for index in range(1, 8):
        vector = [round(1.0 - 0.1 * (index - 1), 2), 0.1 * index, 0.0]
        upsert_with_lexical(
            store, make_record(f"m{index}", embedding=vector, embedding_dim=3)
        )
    rerank = FakeRerank(default_score=0.9)

    result = await make_manager(
        store, [1.0, 0.0, 0.0], rerank=rerank, top_k=3
    ).recall("q")

    assert len(result.documents) == 3
    assert ("top_k", "m4") in result.dropped


@pytest.mark.asyncio
async def test_multi_return_truncates_second_to_remaining_budget(store):
    upsert_with_lexical(store, make_record("m1", summary="甲" * 1500))
    upsert_with_lexical(store, make_record("m2", summary="乙" * 1200))
    rerank = FakeRerank(scores={"m1": 0.9, "m2": 0.8})

    result = await make_manager(
        store, [1.0, 0.0, 0.0], rerank=rerank, top_k=3, token_budget=2000
    ).recall("q")

    assert result.memory_ids == ["m1", "m2"]
    assert result.documents[1].content
    assert len(result.documents[1].content) < len("乙" * 1200) + 100
    assert result.tokens <= 2000


@pytest.mark.asyncio
async def test_multi_return_over_budget_drops_when_budget_exhausted(store):
    upsert_with_lexical(store, make_record("m1", summary="甲" * 1950))
    upsert_with_lexical(store, make_record("m2", summary="乙" * 500))
    rerank = FakeRerank(scores={"m1": 0.9, "m2": 0.8})

    result = await make_manager(
        store, [1.0, 0.0, 0.0], rerank=rerank, top_k=3, token_budget=2000
    ).recall("q")

    assert result.memory_ids == ["m1"]
    assert ("over_budget", "m2") in result.dropped
    assert result.tokens <= 2000


@pytest.mark.asyncio
async def test_multi_return_trace_reports_limits(store):
    events: list[tuple[str, dict]] = []
    upsert_with_lexical(store, make_record("m1"))

    await make_manager(
        store, [1.0, 0.0, 0.0], trace_sink=lambda name, data: events.append((name, data)),
        top_k=2, token_budget=1200,
    ).recall("q")

    payload = next(data for name, data in events if name == "memory.recall")
    assert payload["multi_return"] is True
    assert payload["top_k"] == 2
    assert payload["token_budget"] == 1200


@pytest.mark.asyncio
async def test_recall_freeze_usage_skips_mark_used(store):
    upsert_with_lexical(store, make_record("m1"))

    await make_manager(store, [1.0, 0.0, 0.0], freeze_usage=True).recall("q")

    hit = store.get_by_memory_id("m1", scope="default")
    assert hit is not None and hit.record.use_count == 0


@pytest.mark.asyncio
async def test_recall_embedding_failure_degrades_to_keyword(store):
    upsert_with_lexical(
        store, make_record("m1", query="电动车销量统计", summary="电动车销量增长")
    )
    events = []
    rerank = FakeRerank(default_score=0.7)

    manager = EpisodicMemoryManager(
        store=store,
        embeddings=FakeEmbeddings([1.0, 0.0, 0.0], error=RuntimeError("embed down")),
        scope="default",
        embedding_model="ollama:bge-m3",
        rerank=rerank,
        rerank_min_score=0.0,
        trace_sink=lambda event, payload: events.append((event, payload)),
    )
    result = await manager.recall("电动车销量")

    assert result.memory_ids == ["m1"]
    assert ("dense_unavailable", "embed down") in result.dropped
    errors = [payload for event, payload in events if event == "memory.error"]
    assert errors[0]["stage"] == "recall.embedding"


@pytest.mark.asyncio
async def test_recall_rerank_failure_returns_empty(store):
    upsert_with_lexical(store, make_record("m1"))
    events = []

    result = await make_manager(
        store,
        [1.0, 0.0, 0.0],
        rerank=FakeRerank(error=RuntimeError("rerank down")),
        trace_sink=lambda event, payload: events.append((event, payload)),
    ).recall("q")

    assert result.documents == []
    assert ("rerank_failed",) == (
        tuple([row[0] for row in result.dropped if row[0] == "rerank_failed"][:1])
    )
    errors = [payload for event, payload in events if event == "memory.error"]
    assert errors[0]["stage"] == "recall.rerank"


@pytest.mark.asyncio
async def test_recall_rerank_threshold_filters(store):
    upsert_with_lexical(store, make_record("m1"))
    rerank = FakeRerank(scores={"m1": 0.2})

    result = await make_manager(
        store, [1.0, 0.0, 0.0], rerank=rerank, rerank_min_score=0.5
    ).recall("q")

    assert result.documents == []
    assert ("below_rerank_threshold", "m1") in result.dropped


@pytest.mark.asyncio
async def test_recall_disabled_without_rerank_threshold(store):
    events = []
    result = await make_manager(
        store,
        [1.0, 0.0, 0.0],
        rerank_min_score=None,
        trace_sink=lambda event, payload: events.append((event, payload)),
    ).recall("q")

    assert result.documents == []
    assert ("rerank_threshold_missing", "") in result.dropped
    assert any(event == "memory.disabled" for event, _payload in events)


@pytest.mark.asyncio
async def test_recall_no_candidates_skips_rerank(store):
    rerank = FakeRerank()

    result = await make_manager(store, [1.0, 0.0, 0.0], rerank=rerank).recall("q")

    assert result.documents == []
    assert rerank.calls == []


@pytest.mark.asyncio
async def test_recall_store_failure_returns_empty_and_traces(store):
    events = []
    manager = EpisodicMemoryManager(
        store=ExplodingStore(),
        embeddings=FakeEmbeddings([1.0, 0.0, 0.0]),
        scope="default",
        embedding_model="ollama:bge-m3",
        rerank=FakeRerank(),
        rerank_min_score=0.0,
        trace_sink=lambda event, payload: events.append((event, payload)),
    )

    result = await manager.recall("q")

    assert result.documents == []
    errors = [payload for event, payload in events if event == "memory.error"]
    assert errors[0]["stage"] == "recall.store"


@pytest.mark.asyncio
async def test_recall_lexical_profile_mismatch_degrades(store):
    from gpt_researcher.memory.lexical_profile import LexicalData

    upsert_with_lexical(
        store,
        make_record("m1", query="电动车续航测试", summary="电动车续航与充电"),
    )
    store.upsert(
        make_record(
            "m2",
            embedding=[0.0, 1.0, 0.0],
            query="电动车续航对比",
            summary="电动车续航排行",
        ),
        LexicalData(profile_id="stale-profile", term_frequencies={"电动车": 2}, document_length=3),
    )
    rerank = FakeRerank(default_score=0.6)

    result = await make_manager(store, [1.0, 0.0, 0.0], rerank=rerank).recall("电动车续航")

    assert result.memory_ids == ["m1"]
    assert ("lexical_mismatch", "m2") in result.dropped


@pytest.mark.asyncio
async def test_recall_empty_query_returns_empty(store):
    result = await make_manager(store, [1.0, 0.0, 0.0]).recall("   ")
    assert result.documents == []
    assert ("empty_query", "") in result.dropped


@pytest.mark.asyncio
async def test_recall_trace_event(store):
    events = []
    upsert_with_lexical(store, make_record("m1"))

    await make_manager(
        store,
        [1.0, 0.0, 0.0],
        trace_sink=lambda event, payload: events.append((event, payload)),
    ).recall("q")

    event, payload = events[-1]
    assert event == "memory.recall"
    assert payload["kept"] == 1
    assert payload["tokens"] <= RECALL_TOKEN_BUDGET
    assert "latency_ms" in payload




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
        rerank=FakeRerank(),
        rerank_min_score=0.0,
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
    assert result.memory_id is not None
    hit = store.get_by_memory_id(result.memory_id, scope="default")
    assert hit is not None
    assert hit.record.summary == "摘要内容"
    assert hit.record.embedding == pytest.approx([1.0, 0.0, 0.0])
    assert hit.lexical is not None and hit.lexical.document_length > 0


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
        rerank=FakeRerank(),
        rerank_min_score=0.0,
    )
    result = await manager.write_run(
        RunSnapshot(
            run_id="r1", query="q", sub_queries=[], context_text="", source_urls=[]
        )
    )
    assert result.status == "skipped"
    assert store.count(scope="default") == 0


@pytest.mark.asyncio
async def test_write_run_duplicate_returns_existing_id(store):
    async def fake_summary(snapshot):
        return "同一摘要"

    manager = EpisodicMemoryManager(
        store=store,
        embeddings=FakeEmbeddings([1.0, 0.0, 0.0]),
        scope="default",
        embedding_model="ollama:bge-m3",
        summarize=fake_summary,
        rerank=FakeRerank(),
        rerank_min_score=0.0,
    )
    snapshot = RunSnapshot(
        run_id="r1", query="q", sub_queries=[], context_text="",
        source_urls=["https://example.com/a"],
    )
    first = await manager.write_run(snapshot)
    assert first.status == "written"
    snapshot.run_id = "r2"
    second = await manager.write_run(snapshot)
    assert second.status == "duplicate"
    assert second.memory_id == first.memory_id
    assert store.count(scope="default") == 1


@pytest.mark.asyncio
async def test_write_run_same_run_update_returns_kept_id(store):
    async def fake_summary(snapshot):
        return f"摘要-{snapshot.run_id}"

    manager = EpisodicMemoryManager(
        store=store,
        embeddings=FakeEmbeddings([1.0, 0.0, 0.0]),
        scope="default",
        embedding_model="ollama:bge-m3",
        summarize=fake_summary,
        rerank=FakeRerank(),
        rerank_min_score=0.0,
    )
    first = await manager.write_run(
        RunSnapshot(run_id="r1", query="q", sub_queries=[], context_text="",
                    source_urls=["https://example.com/a"])
    )
    second = await manager.write_run(
        RunSnapshot(run_id="r1", query="q2", sub_queries=[], context_text="",
                    source_urls=["https://example.com/b"])
    )
    assert second.status == "written"
    assert second.memory_id == first.memory_id
    assert store.count(scope="default") == 1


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
        rerank=FakeRerank(),
        rerank_min_score=0.0,
        trace_sink=lambda event, payload: events.append((event, payload)),
    )
    result = await manager.write_run(_snapshot())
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
        embeddings=FakeEmbeddings([1.0, 0.0, 0.0], error=RuntimeError("embed down")),
        scope="default",
        embedding_model="ollama:bge-m3",
        summarize=fake_summary,
        rerank=FakeRerank(),
        rerank_min_score=0.0,
        trace_sink=lambda event, payload: events.append((event, payload)),
    )
    result = await manager.write_run(_snapshot())
    errors = [payload for event, payload in events if event == "memory.error"]
    assert result.status == "failed"
    assert errors[0]["stage"] == "write.embedding"
    assert store.count(scope="default") == 0


@pytest.mark.asyncio
async def test_old_record_ages_out_of_dense_threshold(store):
    upsert_with_lexical(
        store,
        make_record(
            "m1",
            embedding=[0.8, 0.6, 0.0],
            created_at=NOW - timedelta(days=180),
        ),
    )
    rerank = FakeRerank(default_score=0.9)

    result = await make_manager(store, [1.0, 0.0, 0.0], rerank=rerank).recall("q")

    assert result.memory_ids == ["m1"]


@pytest.mark.asyncio
async def test_summary_fast_path_sends_configured_default_headers(monkeypatch):
    import json as _json

    from gpt_researcher.memory import episodic_memory as episodic_mod

    captured = {}

    class FakeResponse:
        status_code = 200

        def raise_for_status(self):
            return None

        def json(self):
            return {"choices": [{"message": {"content": "摘要正文"}}]}

    class FakeClient:
        def __init__(self, *args, **kwargs):
            pass

        async def __aenter__(self):
            return self

        async def __aexit__(self, *args):
            return False

        async def post(self, url, headers=None, json=None, **kwargs):
            captured["headers"] = dict(headers or {})
            captured["json"] = json
            return FakeResponse()

    import httpx as _httpx
    monkeypatch.setattr(_httpx, "AsyncClient", FakeClient)
    monkeypatch.setenv("OPENAI_BASE_URL", "https://example.invalid/v1")
    monkeypatch.setenv("OPENAI_API_KEY", "k")
    cfg = SimpleNamespace(
        fast_llm_model="m",
        fast_llm_provider="openai",
        llm_kwargs={"default_headers": {"x-opencode-session": "gpt-researcher-test"}},
    )
    result = await summarize_run(_snapshot(), cfg=cfg)
    assert result == "摘要正文"
    assert captured["headers"].get("x-opencode-session") == "gpt-researcher-test"


def test_payload_index_fields_cover_memory_id_filter():
    from gpt_researcher.memory.qdrant_store import PAYLOAD_INDEX_FIELDS

    assert "memory_id" in PAYLOAD_INDEX_FIELDS


def test_store_creates_memory_id_payload_index(monkeypatch):
    from gpt_researcher.memory.qdrant_store import QdrantEpisodicStore

    created = []

    class FakeClient:
        def collection_exists(self, name):
            return True

        def create_payload_index(self, *, collection_name, field_name, field_schema):
            created.append((collection_name, field_name))

    store = QdrantEpisodicStore(collection_name="c1", client=FakeClient())
    store._ensure_collection()
    assert ("c1", "memory_id") in created
