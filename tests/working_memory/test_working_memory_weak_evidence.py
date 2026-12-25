"""plan/97：弱证据检出与有界模型改写单测。"""

from __future__ import annotations

import asyncio
import time
from types import SimpleNamespace

import pytest

from gpt_researcher.config.variables.default import DEFAULT_CONFIG
from gpt_researcher.context.context_model import Origin, SourceDocument
from gpt_researcher.context.research_context import ResearchContext
from gpt_researcher.context.weak_evidence import (
    LLM_REWRITE_MAX_CONCURRENCY,
    LLM_REWRITE_MAX_GAPS,
    LLM_REWRITE_MAX_QUERIES,
    LLM_REWRITE_QUERY_MAX_CHARS,
    LLM_REWRITE_TIMEOUT_S,
    LLM_REWRITE_TOTAL_TIMEOUT_S,
    WEAK_EVIDENCE_MAX_SIMILARITY,
    max_chunk_similarity,
    parse_rewrite_queries,
    source_chunks,
)
from gpt_researcher.stages.research_conductor import ResearchConductor
from gpt_researcher.tools.model_gateway import ModelOutcome
import gpt_researcher.stages.research_conductor as researcher_module


class _FakeGateway:
    """把旧的假模型函数适配成网关替身（保留入参，异常转成失败结局）。"""

    def __init__(self, fake_llm):
        self._fake_llm = fake_llm

    async def text(self, tier, messages, **kwargs):
        call = {**kwargs, "messages": messages}
        try:
            text = await self._fake_llm(**call)
        except AssertionError:
            raise
        except Exception as exc:  # noqa: BLE001 —— 模拟网关的失败结局
            return ModelOutcome(ok=False, reason="error", error_type=type(exc).__name__)
        return ModelOutcome(ok=True, text=text)


def _install_fake_llm(monkeypatch, fake_llm) -> None:
    monkeypatch.setattr(
        researcher_module,
        "ModelGateway",
        lambda *args, **kwargs: _FakeGateway(fake_llm),
    )


def _doc(url: str, title: str, content: str) -> SourceDocument:
    return SourceDocument(url=url, title=title, content=content, origin=Origin.WEB)


class _FakeEmbeddings:
    def __init__(
        self,
        mapping: dict[str, list[float]] | None = None,
        default: list[float] | None = None,
        mode: str = "ok",
    ) -> None:
        self.mapping = mapping or {}
        self.default = default or [0.0, 1.0]
        self.mode = mode
        self.calls = 0
        self.texts: list[str] = []

    def embed_documents(self, texts):
        self.calls += 1
        self.texts.extend(list(texts))
        if self.mode == "fail":
            raise RuntimeError("embedding down")
        if self.mode == "timeout":
            time.sleep(0.2)
        vectors = []
        for text in texts:
            vector = self.default
            for key, value in self.mapping.items():
                if key in str(text):
                    vector = value
                    break
            vectors.append(list(vector))
        return vectors


class _FakeMemory:
    def __init__(self, embeddings: _FakeEmbeddings) -> None:
        self._embeddings = embeddings

    def get_embeddings(self):
        return self._embeddings


def _make_conductor(
    embeddings: _FakeEmbeddings | None = None,
    *,
    weak: bool = True,
    rewrite: bool = True,
    semantic: bool = True,
):
    rc = ResearchContext(core_query="query")
    fake_embeddings = embeddings or _FakeEmbeddings()
    rc._deps = SimpleNamespace(
        memory=_FakeMemory(fake_embeddings),
        trace_sink=None,
        cfg=None,
        verbose=False,
        role=None,
        websocket=None,
        cost_callback=None,
        kwargs={},
        prompt_family=None,
    )
    cfg = SimpleNamespace(
        working_memory_ledger_semantic=semantic,
        working_memory_weak_evidence=weak,
        working_memory_llm_rewrite=rewrite,
        fast_llm_provider="openai",
        fast_llm_model="mock-model",
        fast_token_limit=65536,
        llm_kwargs={},
    )
    researcher = SimpleNamespace(research_context=rc, cfg=cfg, costs=0.0)
    researcher.get_costs = lambda: researcher.costs
    researcher.add_costs = lambda cost: setattr(
        researcher, "costs", researcher.costs + float(cost)
    )
    conductor = ResearchConductor(researcher)
    return conductor, rc, fake_embeddings, researcher


def _seed_evidence(rc: ResearchContext, query: str, doc: SourceDocument):
    entry = rc.begin_sub_query(query)
    added = rc.observe([doc])
    rc.link_evidence(entry.query_id, added)
    rc.finish_sub_query(query, "done", retriever_error_signal=True)
    return entry, added[0]


def _seed_no_evidence_gap(rc: ResearchContext, query: str):
    entry = rc.begin_sub_query(query)
    rc.finish_sub_query(query, "done", retriever_error_signal=True)
    assert entry.zero_reason == "no_evidence"
    return entry


def _seed_weak_gap(
    rc: ResearchContext,
    conductor: ResearchConductor,
    query: str,
    weak_doc: SourceDocument,
):
    entry, source = _seed_evidence(rc, query, weak_doc)
    asyncio.run(conductor._apply_weak_evidence_detection([query], [""]))
    assert entry.zero_reason == "weak_evidence"
    return entry, source


# ------------------------------------------------------------------ 纯函数与配置


def test_config_defaults_and_constants() -> None:
    assert DEFAULT_CONFIG["WORKING_MEMORY_WEAK_EVIDENCE"] is True
    # plan/98：有界改写改为最多 3 缺口并行 + 10 秒总时限，默认开启（回滚用环境变量关闭）。
    assert DEFAULT_CONFIG["WORKING_MEMORY_LLM_REWRITE"] is True
    assert 0.45 <= WEAK_EVIDENCE_MAX_SIMILARITY <= 0.65
    assert LLM_REWRITE_MAX_GAPS == 3
    assert LLM_REWRITE_MAX_CONCURRENCY == 3
    assert LLM_REWRITE_MAX_QUERIES == 3
    assert LLM_REWRITE_QUERY_MAX_CHARS == 200
    assert LLM_REWRITE_TIMEOUT_S == 10.0
    assert LLM_REWRITE_TOTAL_TIMEOUT_S == 10.0


def test_source_chunks_and_max_similarity() -> None:
    source = _doc("https://example.test/a", "title", "第一句。第二句！第三句？")
    chunks = source_chunks(source)
    assert chunks == ["第一句", "第二句", "第三句"] or len(chunks) == 3
    score, chunk = max_chunk_similarity([1.0, 0.0], chunks, [[0.2, 0.9], [0.8, 0.6], [0.0, 1.0]])
    assert chunk in chunks
    assert 0.0 <= score <= 1.0
    assert max_chunk_similarity([1.0, 0.0], [], []) == (0.0, "")


def test_parse_rewrite_queries_valid_and_invalid() -> None:
    parsed = parse_rewrite_queries(
        '```json\n["查询甲", "查询乙", "查询甲", "查询丙", "查询丁"]\n```',
        "原查询",
    )
    assert parsed == ["查询甲", "查询乙", "查询丙"]
    assert parse_rewrite_queries('["原查询", "新查询"]', "原查询") == ["新查询"]
    assert parse_rewrite_queries("[]", "原查询") == []
    assert parse_rewrite_queries("不是 JSON", "原查询") is None
    assert parse_rewrite_queries('{"a": 1}', "原查询") is None
    assert parse_rewrite_queries('["", "查询"]', "原查询") is None
    assert parse_rewrite_queries('[1, "查询"]', "原查询") is None
    assert parse_rewrite_queries('["' + "长" * 201 + '"]', "原查询") is None
    assert parse_rewrite_queries('["' + "长" * 200 + '"]', "原查询") == ["长" * 200]


# ------------------------------------------------------------------ 弱证据检出


def test_weak_evidence_detection_marks_low_similarity(monkeypatch) -> None:
    monkeypatch.setattr(researcher_module, "WEAK_EVIDENCE_MAX_SIMILARITY", 0.5)
    embeddings = _FakeEmbeddings(
        mapping={
            "q_strong": [1.0, 0.0],
            "doc_strong": [0.6, 0.8],
            "q_weak": [1.0, 0.0],
            "doc_weak": [0.3, 0.9539392014],
        }
    )
    conductor, rc, fake, _ = _make_conductor(embeddings)
    strong_entry, strong_doc = _seed_evidence(
        rc, "q_strong", _doc("https://example.test/s", "doc_strong", "doc_strong 答案")
    )
    weak_entry, weak_doc = _seed_evidence(
        rc, "q_weak", _doc("https://example.test/w", "doc_weak", "doc_weak 杂项")
    )
    results = asyncio.run(
        conductor._apply_weak_evidence_detection(
            ["q_strong", "q_weak"], ["strong ctx", "weak ctx"]
        )
    )
    assert results == ["strong ctx", "weak ctx"]
    assert strong_entry.zero_reason == ""
    assert weak_entry.zero_reason == "weak_evidence"
    assert fake.calls == 1
    meta = rc.weak_evidence_meta
    assert meta["enabled"] is True
    assert meta["threshold"] == 0.5
    assert meta["checked"] == 2
    assert meta["embedding_calls"] == 1
    assert len(meta["detected"]) == 1
    detected = meta["detected"][0]
    assert detected["query"] == "q_weak"
    assert detected["citation_id"] == weak_doc.citation_id
    assert detected["url"] == "https://example.test/w"
    assert detected["title"] == "doc_weak"
    assert detected["max_similarity"] < 0.5
    snapshot = rc.export_task_memory(research_id="r-weak")
    assert snapshot["weak_evidence"]["detected"][0]["query"] == "q_weak"
    assert snapshot["sub_queries"][1]["zero_reason"] == "weak_evidence"
    assert snapshot["llm_rewrite"] is None
    assert strong_doc.citation_id in strong_entry.evidence_refs


def test_weak_evidence_embedding_failure_and_timeout_fail_open(monkeypatch) -> None:
    for mode, expected_reason in (("fail", "RuntimeError"), ("timeout", "embedding_timeout")):
        embeddings = _FakeEmbeddings(mode=mode)
        conductor, rc, _, _ = _make_conductor(embeddings)
        entry, _ = _seed_evidence(
            rc, "q_plain", _doc("https://example.test/a", "d", "普通正文")
        )
        if mode == "timeout":
            monkeypatch.setattr(researcher_module, "WEAK_EVIDENCE_TIMEOUT_S", 0.01)
        else:
            monkeypatch.setattr(researcher_module, "WEAK_EVIDENCE_TIMEOUT_S", 20.0)
        results = asyncio.run(
            conductor._apply_weak_evidence_detection(["q_plain"], ["ctx"])
        )
        assert results == ["ctx"]
        assert entry.zero_reason == ""
        meta = rc.weak_evidence_meta
        assert meta["detected"] == []
        assert meta["failed_reason"] == expected_reason


def test_weak_evidence_switch_off() -> None:
    embeddings = _FakeEmbeddings()
    conductor, rc, fake, _ = _make_conductor(embeddings, weak=False)
    entry, _ = _seed_evidence(
        rc, "q_off", _doc("https://example.test/a", "d", "正文")
    )
    results = asyncio.run(conductor._apply_weak_evidence_detection(["q_off"], ["ctx"]))
    assert results == ["ctx"]
    assert entry.zero_reason == ""
    assert fake.calls == 0
    meta = rc.weak_evidence_meta
    assert meta["enabled"] is False
    assert meta["failed_reason"] == "disabled"
    assert meta["detected"] == []


# ------------------------------------------------------------------ 语义复用覆盖弱证据


def test_semantic_reuse_rescues_weak_evidence_gap() -> None:
    embeddings = _FakeEmbeddings(mapping={"alias": [1.0, 0.0]})
    conductor, rc, _, _ = _make_conductor(embeddings)
    seed_entry, target = _seed_evidence(
        rc,
        "alias seed question",
        _doc("https://example.test/target", "alias target", "alias target answer content"),
    )
    weak_entry, _ = _seed_weak_gap(
        rc,
        conductor,
        "alias gap question",
        _doc("https://example.test/noise", "noise", "noise unrelated body"),
    )
    results = asyncio.run(
        conductor._apply_semantic_gap_reuse(
            ["alias seed question", "alias gap question"],
            ["seed ctx", "weak ctx"],
        )
    )
    assert "alias target answer content" in results[1]
    assert weak_entry.recovered_by == "ledger_semantic"
    assert weak_entry.zero_reason == ""
    assert target.citation_id in weak_entry.evidence_refs
    assert seed_entry.zero_reason == ""
    meta = rc.semantic_reuse_meta
    assert meta["gaps"] == 1
    assert meta["recovered"][0]["prior_reason"] == "weak_evidence"
    assert meta["recovered"][0]["citation_id"] == target.citation_id
    snapshot = rc.export_task_memory(research_id="r-sem")
    assert snapshot["sub_queries"][-1]["recovered_by"] == "ledger_semantic"


def test_semantic_reuse_skips_unrelated_gap_reasons() -> None:
    embeddings = _FakeEmbeddings(mapping={"alias": [1.0, 0.0]})
    conductor, rc, fake, _ = _make_conductor(embeddings)
    _seed_evidence(
        rc,
        "alias seed question",
        _doc("https://example.test/target", "alias target", "alias target answer"),
    )
    error_entry = rc.begin_sub_query("alias error question")
    rc.finish_sub_query("alias error question", "done", retrieval_errors=["HTTP500"])
    assert error_entry.zero_reason == "retrieval_error"
    results = asyncio.run(
        conductor._apply_semantic_gap_reuse(
            ["alias seed question", "alias error question"], ["ctx", ""]
        )
    )
    assert results[1] == ""
    assert error_entry.zero_reason == "retrieval_error"
    assert error_entry.recovered_by == ""
    meta = rc.semantic_reuse_meta
    assert meta["gaps"] == 0
    assert meta["recovered"] == []
    assert fake.calls == 0


# ------------------------------------------------------------------ 有界模型改写


def test_bounded_rewrite_recovers_gap_once_and_records_fields(monkeypatch) -> None:
    embeddings = _FakeEmbeddings(mapping={"rewrite": [1.0, 0.0]})
    conductor, rc, _, researcher = _make_conductor(embeddings)
    entry = _seed_no_evidence_gap(rc, "rewrite question")
    llm_calls: list[dict] = []

    async def fake_llm(**kwargs):
        llm_calls.append(kwargs)
        callback = kwargs.get("cost_callback")
        if callback:
            callback(0.25)
        return '["rewrite alpha", "rewrite beta"]'

    async def fake_process(
        sub_query,
        scraped_data=None,
        query_domains=None,
        state_text=None,
        search_query=None,
    ):
        if search_query == "rewrite alpha":
            added = rc.observe(
                [_doc("https://example.test/new", "rewrite doc", "rewrite answer content")]
            )
            rc.link_evidence(entry.query_id, added)
            return "rewrite context body"
        raise AssertionError("成功拿到证据后不应继续尝试下一条改写查询")

    _install_fake_llm(monkeypatch, fake_llm)
    conductor._process_sub_query = fake_process
    results = asyncio.run(
        conductor._apply_bounded_llm_rewrite(["rewrite question"], [""], None, [])
    )
    assert results[0] == "rewrite context body"
    assert entry.zero_reason == ""
    assert entry.recovered_by == "llm_rewrite"
    assert len(llm_calls) == 1
    assert llm_calls[0]["model"] == "mock-model"
    assert llm_calls[0]["llm_provider"] == "openai"
    assert llm_calls[0]["max_tokens"] == 65536
    assert "JSON" in llm_calls[0]["messages"][0]["content"]
    meta = rc.llm_rewrite_meta
    assert meta["enabled"] is True
    assert meta["failed_reason"] == ""
    assert meta["gaps"] == 1
    assert meta["llm_calls"] == 1
    assert meta["retrieval_calls"] == 1
    assert meta["relevance_checks"] == 1
    assert meta["recovered"] == 1
    assert meta["budget_overrun"] is False
    assert meta["model"] == "openai:mock-model"
    assert meta["cost_usd"] == pytest.approx(researcher.costs)
    assert meta["concurrency"] == 1
    assert meta["max_concurrent_llm"] == 1
    assert meta["stage_seconds"] == pytest.approx(meta["seconds"])
    assert meta["llm_phase_seconds"] >= 0.0
    attempt = meta["attempted"][0]
    assert attempt["status"] == "recovered"
    assert attempt["queries"] == ["rewrite alpha", "rewrite beta"]
    assert attempt["queries_tried"] == ["rewrite alpha"]
    assert attempt["recovered_query"] == "rewrite alpha"
    assert attempt["cost_usd"] == pytest.approx(0.25)
    assert attempt["relevance_score"] >= WEAK_EVIDENCE_MAX_SIMILARITY
    assert attempt["seconds"] >= attempt["llm_seconds"]
    assert attempt["timeout_scope"] == ""
    snapshot = rc.export_task_memory(research_id="r-rewrite")
    assert snapshot["llm_rewrite"]["llm_calls"] == 1
    assert snapshot["sub_queries"][0]["recovered_by"] == "llm_rewrite"


def test_bounded_rewrite_timeout_error_parse_failure_keep_gap(monkeypatch) -> None:
    for mode, expected_status in (
        ("timeout", "llm_timeout"),
        ("error", "llm_error"),
        ("parse", "parse_failed"),
    ):
        embeddings = _FakeEmbeddings(mapping={"rewrite": [1.0, 0.0]})
        conductor, rc, _, _ = _make_conductor(embeddings)
        entry = _seed_no_evidence_gap(rc, "rewrite question")

        async def fake_llm(**kwargs):
            if mode == "timeout":
                await asyncio.sleep(0.2)
                return '["late"]'
            if mode == "error":
                raise RuntimeError("llm down")
            return "not json"

        _install_fake_llm(monkeypatch, fake_llm)
        if mode == "timeout":
            monkeypatch.setattr(researcher_module, "LLM_REWRITE_TIMEOUT_S", 0.01)
        else:
            monkeypatch.setattr(researcher_module, "LLM_REWRITE_TIMEOUT_S", 10.0)
        results = asyncio.run(
            conductor._apply_bounded_llm_rewrite(["rewrite question"], [""], None, [])
        )
        assert results == [""]
        assert entry.zero_reason == "no_evidence"
        assert entry.recovered_by == ""
        meta = rc.llm_rewrite_meta
        assert meta["llm_calls"] == 1
        assert meta["retrieval_calls"] == 0
        assert meta["attempted"][0]["status"] == expected_status
        assert meta["attempted"][0]["error"] in ("TimeoutError", "RuntimeError", "parse_failed")


def test_bounded_rewrite_rejects_weak_new_evidence(monkeypatch) -> None:
    embeddings = _FakeEmbeddings(mapping={"rewrite": [1.0, 0.0]}, default=[0.0, 1.0])
    conductor, rc, _, _ = _make_conductor(embeddings)
    entry = _seed_no_evidence_gap(rc, "rewrite question")

    async def fake_llm(**kwargs):
        return '["rewrite weak"]'

    async def fake_process(
        sub_query,
        scraped_data=None,
        query_domains=None,
        state_text=None,
        search_query=None,
    ):
        added = rc.observe(
            [_doc("https://example.test/unrelated", "noise", "unrelated body noise")]
        )
        rc.link_evidence(entry.query_id, added)
        return "unrelated context"

    _install_fake_llm(monkeypatch, fake_llm)
    conductor._process_sub_query = fake_process
    results = asyncio.run(
        conductor._apply_bounded_llm_rewrite(["rewrite question"], [""], None, [])
    )
    assert results == [""]
    assert entry.zero_reason == "no_evidence"
    assert entry.recovered_by == ""
    assert entry.evidence_refs == []
    assert rc.state.evidence == []
    meta = rc.llm_rewrite_meta
    assert meta["recovered"] == 0
    attempt = meta["attempted"][0]
    assert attempt["status"] == "no_evidence_found"
    assert attempt["rejected_queries"][0]["reason"] == "weak_result"


def test_bounded_rewrite_no_new_evidence_keeps_prior_weak_gap(monkeypatch) -> None:
    embeddings = _FakeEmbeddings(mapping={"alias": [1.0, 0.0]})
    conductor, rc, _, _ = _make_conductor(embeddings)
    entry, source = _seed_weak_gap(
        rc,
        conductor,
        "alias gap question",
        _doc("https://example.test/weak", "noise", "noise body"),
    )

    async def fake_llm(**kwargs):
        return '["alias retry one", "alias retry two", "alias retry three"]'

    async def fake_process(
        sub_query,
        scraped_data=None,
        query_domains=None,
        state_text=None,
        search_query=None,
    ):
        return ""

    _install_fake_llm(monkeypatch, fake_llm)
    conductor._process_sub_query = fake_process
    results = asyncio.run(
        conductor._apply_bounded_llm_rewrite(["alias gap question"], ["weak ctx"], None, [])
    )
    assert results == ["weak ctx"]
    assert entry.zero_reason == "weak_evidence"
    assert entry.recovered_by == ""
    assert entry.evidence_refs == [source.citation_id]
    meta = rc.llm_rewrite_meta
    assert meta["llm_calls"] == 1
    assert meta["retrieval_calls"] == 3
    assert meta["recovered"] == 0
    attempt = meta["attempted"][0]
    assert attempt["status"] == "no_evidence_found"
    assert len(attempt["queries_tried"]) == 3
    assert all(
        item["reason"] == "no_new_evidence" for item in attempt["rejected_queries"]
    )


def test_bounded_rewrite_caps_three_gaps_per_task(monkeypatch) -> None:
    embeddings = _FakeEmbeddings(mapping={"rewrite": [1.0, 0.0]})
    conductor, rc, _, _ = _make_conductor(embeddings)
    queries = [f"rewrite gap {i}" for i in range(LLM_REWRITE_MAX_GAPS + 1)]
    entries = [_seed_no_evidence_gap(rc, query) for query in queries]

    async def fake_llm(**kwargs):
        return "[]"

    _install_fake_llm(monkeypatch, fake_llm)
    asyncio.run(
        conductor._apply_bounded_llm_rewrite(queries, [""] * len(queries), None, [])
    )
    meta = rc.llm_rewrite_meta
    assert meta["gaps"] == LLM_REWRITE_MAX_GAPS
    assert meta["llm_calls"] == LLM_REWRITE_MAX_GAPS
    assert meta["concurrency"] == LLM_REWRITE_MAX_CONCURRENCY
    assert meta["max_concurrent_llm"] <= LLM_REWRITE_MAX_CONCURRENCY
    assert len(meta["attempted"]) == LLM_REWRITE_MAX_GAPS
    assert meta["budget_overrun"] is False
    assert all(entry.zero_reason == "no_evidence" for entry in entries)
    assert meta["attempted"][0]["status"] == "no_queries"


def test_bounded_rewrite_parallel_calls_up_to_three_gaps(monkeypatch) -> None:
    embeddings = _FakeEmbeddings(mapping={"rewrite": [1.0, 0.0]})
    conductor, rc, _, _ = _make_conductor(embeddings)
    queries = [f"rewrite parallel {i}" for i in range(LLM_REWRITE_MAX_GAPS)]
    entries = [_seed_no_evidence_gap(rc, query) for query in queries]
    active = {"now": 0, "max": 0, "calls": []}

    async def fake_llm(**kwargs):
        content = kwargs["messages"][0]["content"]
        active["calls"].append(content.split("问题：", 1)[-1].strip())
        active["now"] += 1
        active["max"] = max(active["max"], active["now"])
        try:
            await asyncio.sleep(0.08)
            return "[]"
        finally:
            active["now"] -= 1

    _install_fake_llm(monkeypatch, fake_llm)
    started = time.monotonic()
    results = asyncio.run(
        conductor._apply_bounded_llm_rewrite(queries, [""] * len(queries), None, [])
    )
    elapsed = time.monotonic() - started
    assert results == [""] * len(queries)
    assert active["max"] == LLM_REWRITE_MAX_CONCURRENCY == 3
    assert sorted(active["calls"]) == sorted(queries)
    assert elapsed < 0.22
    meta = rc.llm_rewrite_meta
    assert meta["enabled"] is True
    assert meta["gaps"] == LLM_REWRITE_MAX_GAPS
    assert meta["llm_calls"] == LLM_REWRITE_MAX_GAPS
    assert meta["concurrency"] == LLM_REWRITE_MAX_CONCURRENCY
    assert meta["max_concurrent_llm"] == LLM_REWRITE_MAX_CONCURRENCY
    assert meta["retrieval_calls"] == 0
    assert meta["recovered"] == 0
    assert meta["budget_overrun"] is False
    assert meta["stage_seconds"] == pytest.approx(meta["seconds"])
    assert meta["seconds"] > 0.0
    assert meta["llm_phase_seconds"] > 0.0
    assert len(meta["attempted"]) == LLM_REWRITE_MAX_GAPS
    for attempt in meta["attempted"]:
        assert attempt["status"] == "no_queries"
        assert attempt["seconds"] >= attempt["llm_seconds"]
        assert attempt["timeout_scope"] == ""
    assert all(entry.zero_reason == "no_evidence" for entry in entries)


def test_bounded_rewrite_total_timeout_keeps_fast_gaps_and_drops_pending(
    monkeypatch,
) -> None:
    embeddings = _FakeEmbeddings(mapping={"rewrite": [1.0, 0.0]})
    conductor, rc, _, _ = _make_conductor(embeddings)
    fast_query = "rewrite fast gap"
    slow_query = "rewrite slow gap"
    bad_query = "rewrite parse gap"
    fast_entry = _seed_no_evidence_gap(rc, fast_query)
    slow_entry = _seed_no_evidence_gap(rc, slow_query)
    bad_entry = _seed_no_evidence_gap(rc, bad_query)

    async def fake_llm(**kwargs):
        content = kwargs["messages"][0]["content"]
        if slow_query in content:
            await asyncio.sleep(0.4)
            return '["late query"]'
        if bad_query in content:
            return "not json"
        return '["rewrite fast alpha"]'

    async def fake_process(
        sub_query,
        scraped_data=None,
        query_domains=None,
        state_text=None,
        search_query=None,
    ):
        if search_query == "rewrite fast alpha":
            added = rc.observe(
                [_doc("https://example.test/fast", "rewrite doc", "rewrite answer content")]
            )
            rc.link_evidence(fast_entry.query_id, added)
            return "fast rewrite context"
        raise AssertionError("超时或解析失败的缺口不应触发检索")

    _install_fake_llm(monkeypatch, fake_llm)
    monkeypatch.setattr(researcher_module, "LLM_REWRITE_TOTAL_TIMEOUT_S", 0.08)
    monkeypatch.setattr(researcher_module, "LLM_REWRITE_TIMEOUT_S", 10.0)
    conductor._process_sub_query = fake_process
    started = time.monotonic()
    results = asyncio.run(
        conductor._apply_bounded_llm_rewrite(
            [fast_query, slow_query, bad_query], ["", "", ""], None, []
        )
    )
    elapsed = time.monotonic() - started
    assert elapsed < 0.35
    assert results == ["fast rewrite context", "", ""]
    assert fast_entry.zero_reason == ""
    assert fast_entry.recovered_by == "llm_rewrite"
    assert slow_entry.zero_reason == "no_evidence"
    assert slow_entry.recovered_by == ""
    assert bad_entry.zero_reason == "no_evidence"
    assert bad_entry.recovered_by == ""
    meta = rc.llm_rewrite_meta
    assert meta["gaps"] == 3
    assert meta["llm_calls"] == 3
    assert meta["retrieval_calls"] == 1
    assert meta["relevance_checks"] == 1
    assert meta["recovered"] == 1
    assert meta["concurrency"] == 3
    assert meta["max_concurrent_llm"] == 3
    assert meta["budget_overrun"] is False
    attempts = {item["query"]: item for item in meta["attempted"]}
    assert attempts[fast_query]["status"] == "recovered"
    assert attempts[slow_query]["status"] == "llm_timeout"
    assert attempts[slow_query]["error"] == "TimeoutError"
    assert attempts[slow_query]["timeout_scope"] == "stage"
    assert attempts[bad_query]["status"] == "parse_failed"
    assert meta["stage_seconds"] == pytest.approx(meta["seconds"])


def test_bounded_rewrite_total_timeout_abandons_all_pending(monkeypatch) -> None:
    embeddings = _FakeEmbeddings(mapping={"rewrite": [1.0, 0.0]})
    conductor, rc, _, _ = _make_conductor(embeddings)
    queries = [f"rewrite all slow {i}" for i in range(LLM_REWRITE_MAX_GAPS)]
    entries = [_seed_no_evidence_gap(rc, query) for query in queries]

    async def fake_llm(**kwargs):
        await asyncio.sleep(0.3)
        return '["late query"]'

    _install_fake_llm(monkeypatch, fake_llm)
    monkeypatch.setattr(researcher_module, "LLM_REWRITE_TOTAL_TIMEOUT_S", 0.05)
    monkeypatch.setattr(researcher_module, "LLM_REWRITE_TIMEOUT_S", 10.0)
    started = time.monotonic()
    results = asyncio.run(
        conductor._apply_bounded_llm_rewrite(queries, [""] * len(queries), None, [])
    )
    elapsed = time.monotonic() - started
    assert elapsed < 0.25
    assert results == [""] * len(queries)
    meta = rc.llm_rewrite_meta
    assert meta["gaps"] == LLM_REWRITE_MAX_GAPS
    assert meta["llm_calls"] == LLM_REWRITE_MAX_GAPS
    assert meta["retrieval_calls"] == 0
    assert meta["relevance_checks"] == 0
    assert meta["recovered"] == 0
    assert len(meta["attempted"]) == LLM_REWRITE_MAX_GAPS
    assert all(
        attempt["status"] == "llm_timeout"
        and attempt["error"] == "TimeoutError"
        and attempt["timeout_scope"] == "stage"
        for attempt in meta["attempted"]
    )
    assert all(entry.zero_reason == "no_evidence" for entry in entries)


def test_bounded_rewrite_per_gap_timeout_and_error_isolated(monkeypatch) -> None:
    embeddings = _FakeEmbeddings(mapping={"rewrite": [1.0, 0.0]})
    conductor, rc, _, _ = _make_conductor(embeddings)
    timeout_query = "rewrite timeout gap"
    error_query = "rewrite error gap"
    ok_query = "rewrite recover gap"
    timeout_entry = _seed_no_evidence_gap(rc, timeout_query)
    error_entry = _seed_no_evidence_gap(rc, error_query)
    ok_entry = _seed_no_evidence_gap(rc, ok_query)

    async def fake_llm(**kwargs):
        content = kwargs["messages"][0]["content"]
        if timeout_query in content:
            await asyncio.sleep(0.2)
            return '["late"]'
        if error_query in content:
            raise RuntimeError("llm down")
        return '["rewrite recover alpha"]'

    async def fake_process(
        sub_query,
        scraped_data=None,
        query_domains=None,
        state_text=None,
        search_query=None,
    ):
        if search_query == "rewrite recover alpha":
            added = rc.observe(
                [_doc("https://example.test/ok", "rewrite ok", "rewrite answer content")]
            )
            rc.link_evidence(ok_entry.query_id, added)
            return "recovered context"
        raise AssertionError("超时或失败的缺口不应触发检索")

    _install_fake_llm(monkeypatch, fake_llm)
    monkeypatch.setattr(researcher_module, "LLM_REWRITE_TIMEOUT_S", 0.03)
    monkeypatch.setattr(researcher_module, "LLM_REWRITE_TOTAL_TIMEOUT_S", 10.0)
    conductor._process_sub_query = fake_process
    results = asyncio.run(
        conductor._apply_bounded_llm_rewrite(
            [timeout_query, error_query, ok_query], ["", "", ""], None, []
        )
    )
    assert results == ["", "", "recovered context"]
    assert timeout_entry.zero_reason == "no_evidence"
    assert error_entry.zero_reason == "no_evidence"
    assert ok_entry.zero_reason == ""
    assert ok_entry.recovered_by == "llm_rewrite"
    meta = rc.llm_rewrite_meta
    assert meta["gaps"] == 3
    assert meta["llm_calls"] == 3
    assert meta["retrieval_calls"] == 1
    assert meta["relevance_checks"] == 1
    assert meta["recovered"] == 1
    attempts = {item["query"]: item for item in meta["attempted"]}
    assert attempts[timeout_query]["status"] == "llm_timeout"
    assert attempts[timeout_query]["timeout_scope"] == "call"
    assert attempts[error_query]["status"] == "llm_error"
    assert attempts[error_query]["error"] == "RuntimeError"
    assert attempts[ok_query]["status"] == "recovered"


def test_bounded_rewrite_budget_caps_gaps_calls_and_queries(monkeypatch) -> None:
    embeddings = _FakeEmbeddings(mapping={"rewrite": [1.0, 0.0]})
    conductor, rc, _, _ = _make_conductor(embeddings)
    queries = [f"rewrite budget {i}" for i in range(LLM_REWRITE_MAX_GAPS + 1)]
    entries = [_seed_no_evidence_gap(rc, query) for query in queries]
    llm_calls: list[dict] = []

    async def fake_llm(**kwargs):
        llm_calls.append(kwargs)
        return '["q one", "q two", "q three", "q four"]'

    async def fake_process(
        sub_query,
        scraped_data=None,
        query_domains=None,
        state_text=None,
        search_query=None,
    ):
        return ""

    _install_fake_llm(monkeypatch, fake_llm)
    conductor._process_sub_query = fake_process
    results = asyncio.run(
        conductor._apply_bounded_llm_rewrite(
            queries, [""] * len(queries), None, []
        )
    )
    assert results == [""] * len(queries)
    assert len(llm_calls) == LLM_REWRITE_MAX_GAPS
    meta = rc.llm_rewrite_meta
    assert meta["gaps"] == LLM_REWRITE_MAX_GAPS
    assert meta["llm_calls"] == LLM_REWRITE_MAX_GAPS
    assert meta["concurrency"] == LLM_REWRITE_MAX_CONCURRENCY
    assert meta["max_concurrent_llm"] <= LLM_REWRITE_MAX_CONCURRENCY
    assert meta["retrieval_calls"] == LLM_REWRITE_MAX_GAPS * LLM_REWRITE_MAX_QUERIES
    assert len(meta["attempted"]) == LLM_REWRITE_MAX_GAPS
    for attempt in meta["attempted"]:
        assert len(attempt["queries"]) == LLM_REWRITE_MAX_QUERIES
        assert len(attempt["queries_tried"]) == LLM_REWRITE_MAX_QUERIES
        assert attempt["status"] == "no_evidence_found"
    assert meta["budget_overrun"] is False
    assert all(entry.zero_reason == "no_evidence" for entry in entries)


def test_bounded_rewrite_switch_off(monkeypatch) -> None:
    embeddings = _FakeEmbeddings()
    conductor, rc, _, _ = _make_conductor(embeddings, rewrite=False)
    entry = _seed_no_evidence_gap(rc, "rewrite question")

    async def fail_if_called(**kwargs):
        raise AssertionError("关闭开关时不应调用模型")

    _install_fake_llm(monkeypatch, fail_if_called)
    results = asyncio.run(
        conductor._apply_bounded_llm_rewrite(["rewrite question"], [""], None, [])
    )
    assert results == [""]
    assert entry.zero_reason == "no_evidence"
    meta = rc.llm_rewrite_meta
    assert meta["enabled"] is False
    assert meta["failed_reason"] == "disabled"
    assert meta["llm_calls"] == 0
    assert meta["attempted"] == []
    assert meta["concurrency"] == 0
    assert meta["max_concurrent_llm"] == 0
    assert meta["stage_seconds"] == 0.0


def test_gap_recovery_runs_detection_then_semantic_then_rewrite(monkeypatch) -> None:
    embeddings = _FakeEmbeddings(
        mapping={
            "q_strong": [1.0, 0.0],
            "doc_strong": [1.0, 0.0],
            "q_weak": [1.0, 0.0],
            "doc_weak": [0.0, 1.0],
        }
    )
    conductor, rc, _, _ = _make_conductor(embeddings)
    _seed_evidence(
        rc, "q_strong", _doc("https://example.test/s", "doc_strong", "doc_strong 正文")
    )
    _seed_evidence(
        rc, "q_weak", _doc("https://example.test/w", "doc_weak", "doc_weak 正文")
    )
    _seed_no_evidence_gap(rc, "unmatched gap")

    async def fake_llm(**kwargs):
        return "[]"

    _install_fake_llm(monkeypatch, fake_llm)
    results = asyncio.run(
        conductor._apply_gap_recovery(
            ["q_strong", "q_weak", "unmatched gap"],
            ["strong ctx", "weak ctx", ""],
        )
    )
    assert results == ["strong ctx", "weak ctx", ""]
    snapshot = rc.export_task_memory(research_id="r-order")
    assert snapshot["weak_evidence"]["detected"][0]["query"] == "q_weak"
    assert snapshot["semantic_reuse"]["enabled"] is True
    assert snapshot["llm_rewrite"]["llm_calls"] == 2
    assert {
        item["query"] for item in snapshot["llm_rewrite"]["attempted"]
    } == {"q_weak", "unmatched gap"}
