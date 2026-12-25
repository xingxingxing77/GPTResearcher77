"""plan/94：跨轮研究会话复用的单测。"""

from __future__ import annotations

import asyncio
import importlib
import json
import sys
from datetime import datetime, timedelta
from pathlib import Path

from gpt_researcher.context.context_model import Origin, SourceDocument
from gpt_researcher.context.research_context import ResearchContext
from gpt_researcher.context.session_reuse import (
    SESSION_REUSE_MAX_CANDIDATES,
    SESSION_REUSE_MAX_EVIDENCE,
    SESSION_REUSE_TEXT_CHARS,
    build_reused_source,
    find_conflict,
    is_session_reuse_expired,
    saved_at_age_days,
    select_reuse_candidates,
)
from gpt_researcher.stages.research_conductor import ResearchConductor

REPO_ROOT = Path(__file__).resolve().parents[2]


def _backend_module(name: str):
    backend_dir = str(REPO_ROOT / "backend")
    if backend_dir not in sys.path:
        sys.path.insert(0, backend_dir)
    return importlib.import_module(name)


def _evidence_row(citation_id: int, title: str, text: str, url: str | None = None) -> dict:
    return {
        "citation_id": citation_id,
        "url": url or f"https://example.test/{citation_id}",
        "title": title,
        "text": text,
        "fetched_at": "1800-12-15T10:00:00",
        "source_research_id": "prev",
    }


# ------------------------------------------------------------------ 匹配与冲突


def test_select_reuse_candidates_matches_and_caps() -> None:
    evidence = [
        _evidence_row(1, "Alpha project", "alpha beta details about capacity"),
        _evidence_row(2, "Unrelated doc", "nothing common here"),
        _evidence_row(3, "Gamma note", "gamma delta value"),
    ]
    assignments = select_reuse_candidates(["alpha beta capacity"], evidence)
    assert len(assignments) == 1
    candidates = assignments[0]["candidates"]
    assert candidates
    assert candidates[0]["citation_id"] == 1
    assert len(candidates) <= SESSION_REUSE_MAX_CANDIDATES


def test_select_reuse_candidates_no_match_returns_empty() -> None:
    evidence = [_evidence_row(1, "Alpha", "alpha beta")]
    assignments = select_reuse_candidates(["zzzz yyyy"], evidence)
    assert assignments[0]["candidates"] == []


def test_select_reuse_candidates_uses_previous_sub_query_links() -> None:
    evidence = [
        _evidence_row(1, "Doc one", "unique content one"),
        _evidence_row(2, "Doc two", "unique content two"),
    ]
    previous_sub_queries = [
        {"text": "special linked phrase", "evidence_refs": [2]},
    ]
    assignments = select_reuse_candidates(
        ["special linked phrase"], evidence, previous_sub_queries
    )
    candidates = assignments[0]["candidates"]
    assert candidates and candidates[0]["citation_id"] == 2


def test_find_conflict_same_url_and_title_change() -> None:
    old = _evidence_row(1, "Old title", "old body", url="https://example.test/a/")
    same_url_doc = SourceDocument(
        url="https://example.test/a", title="Other", content="new body", origin=Origin.WEB
    )
    conflict = find_conflict(old, [same_url_doc])
    assert conflict is not None and conflict["reason"] == "same_url"

    old_title = _evidence_row(2, "Shared title", "old body", url="https://old.example/1")
    same_title_doc = SourceDocument(
        url="https://new.example/1", title="Shared   Title", content="different", origin=Origin.WEB
    )
    conflict = find_conflict(old_title, [same_title_doc])
    assert conflict is not None and conflict["reason"] == "same_title_content_changed"

    same_content_doc = SourceDocument(
        url="https://new.example/2", title="Shared Title", content="old body", origin=Origin.WEB
    )
    assert find_conflict(old_title, [same_content_doc]) is None

    prefetched = SourceDocument(
        url="https://old.example/1", title="Old title", content="old body", origin=Origin.PREFETCHED
    )
    assert find_conflict(old, [prefetched]) is None


def test_build_reused_source_adds_provenance_and_date() -> None:
    old = _evidence_row(1, "Alpha title", "alpha body")
    doc = build_reused_source(old, source_research_id="prev-1", source_saved_at="1800-12-15T10:00:00")
    assert doc is not None
    assert doc.origin == Origin.PREFETCHED
    assert "复用 · 上一轮 1800-12-15" in doc.title
    assert "Alpha title" in doc.title
    assert "复用自上一轮研究 prev-1" in doc.content
    assert "抓取日期 1800-12-15" in doc.content
    assert doc.content.endswith("alpha body")
    assert doc.fetched_at.isoformat().startswith("1800-12-15")


def test_session_reuse_expiry() -> None:
    now = datetime(1800, 12, 15, 12, 0, 0)
    recent = (now - timedelta(days=2)).isoformat()
    old = (now - timedelta(days=31)).isoformat()
    assert saved_at_age_days(recent, now=now) == 2.0
    assert is_session_reuse_expired(recent, 30, now=now) is False
    assert is_session_reuse_expired(old, 30, now=now) is True
    assert is_session_reuse_expired("", 30, now=now) is False


# ------------------------------------------------------------------ 快照导出扩展


def test_export_snapshot_has_session_and_reuse_evidence() -> None:
    rc = ResearchContext(core_query="q")
    long_text = "内容" * 800
    docs = rc.observe(
        [
            SourceDocument(
                url="https://example.test/long",
                title="Long doc",
                content=long_text,
                origin=Origin.WEB,
            )
        ]
    )
    entry = rc.begin_sub_query("q")
    rc.link_evidence(entry.query_id, docs)
    rc.set_reuse_meta({"enabled": True, "reused": [{"old_citation_id": 7}], "conflicts": []})
    snapshot = rc.export_task_memory(
        research_id="r2", session_id="s1", parent_research_id="r1"
    )
    assert snapshot["session_id"] == "s1"
    assert snapshot["parent_research_id"] == "r1"
    assert snapshot["reuse"]["enabled"] is True
    assert snapshot["reuse"]["reused"] == [{"old_citation_id": 7}]
    reuse_evidence = snapshot["reuse_evidence"]
    assert len(reuse_evidence) == 1
    assert len(reuse_evidence[0]["text"]) == SESSION_REUSE_TEXT_CHARS
    assert reuse_evidence[0]["text"].endswith("…")

    fresh_rc = ResearchContext(core_query="q")
    snapshot_default = fresh_rc.export_task_memory(research_id="r-default")
    assert snapshot_default["session_id"] == "r-default"
    assert snapshot_default["parent_research_id"] == ""
    assert snapshot_default["reuse"] is None


def test_export_snapshot_reuse_evidence_uses_original_text_for_reused_source() -> None:
    rc = ResearchContext(core_query="q")
    docs = rc.observe(
        [
            SourceDocument(
                url="https://example.test/reused",
                title="[复用 · 上一轮 1800-12-15] Title",
                content="（复用自上一轮研究 prev，抓取日期 1800-12-15；来源：u）\noriginal text",
                origin=Origin.PREFETCHED,
            )
        ]
    )
    entry = rc.begin_sub_query("q")
    rc.link_evidence(entry.query_id, docs)
    assert rc.has_reused_sources() is False
    rc.mark_reused_source(
        docs[0].citation_id,
        source_research_id="prev",
        fetched_at="1800-12-15T09:00:00",
        original_text="original text only",
    )
    assert rc.has_reused_sources() is True
    snapshot = rc.export_task_memory(research_id="r3", session_id="s1")
    assert snapshot["reuse_evidence"][0]["text"] == "original text only"
    assert snapshot["reuse_evidence"][0]["source_research_id"] == "prev"


def test_export_snapshot_caps_reuse_evidence() -> None:
    rc = ResearchContext(core_query="q")
    docs = rc.observe(
        [
            SourceDocument(
                url=f"https://example.test/{i}",
                title=f"Doc {i}",
                content=f"body {i}",
                origin=Origin.WEB,
            )
            for i in range(25)
        ]
    )
    entry = rc.begin_sub_query("q")
    rc.link_evidence(entry.query_id, docs)
    snapshot = rc.export_task_memory(research_id="r4")
    assert len(snapshot["reuse_evidence"]) == SESSION_REUSE_MAX_EVIDENCE
    assert snapshot["truncated"] is True


# ------------------------------------------------------------------ 存储、会话查找与复用载荷


def _reset_store(monkeypatch, tmp_path) -> None:
    store_mod = _backend_module("server.task_memory_store")
    monkeypatch.setenv("TASK_MEMORY_STORE_PATH", str(tmp_path / "task_memory.json"))
    store_mod._default_store = None
    store_mod._default_store_path = None


def test_task_memory_store_find_latest_by_session(tmp_path, monkeypatch) -> None:
    _reset_store(monkeypatch, tmp_path)
    store_mod = _backend_module("server.task_memory_store")
    store = store_mod.TaskMemoryStore(tmp_path / "task_memory.json")

    async def run() -> None:
        await store.put("r1", {"research_id": "r1", "session_id": "s1", "saved_at": "1800-12-15T10:00:00"})
        await store.put("r2", {"research_id": "r2", "session_id": "s1", "saved_at": "1800-12-15T11:00:00"})
        await store.put("r3", {"research_id": "r3", "session_id": "s2", "saved_at": "1800-12-15T12:00:00"})
        latest = await store.find_latest_by_session("s1")
        assert latest["research_id"] == "r2"
        latest_excluding = await store.find_latest_by_session("s1", exclude_research_id="r2")
        assert latest_excluding["research_id"] == "r1"
        assert await store.find_latest_by_session("s1", exclude_research_id="r1") is not None
        assert (await store.find_latest_by_session("s2"))["research_id"] == "r3"
        assert await store.find_latest_by_session("missing") is None

    asyncio.run(run())


def test_build_session_reuse_payload_modes(tmp_path, monkeypatch) -> None:
    _reset_store(monkeypatch, tmp_path)
    store_mod = _backend_module("server.task_memory_store")
    now = datetime(1800, 12, 15, 12, 0, 0)
    fresh = {
        "research_id": "r1",
        "session_id": "s1",
        "saved_at": (now - timedelta(days=1)).isoformat(),
        "evidence": [],
        "reuse_evidence": [_evidence_row(1, "Title", "body")],
        "sub_queries": [{"text": "q"}],
    }
    payload = store_mod.build_session_reuse_payload(fresh, now=now)
    assert payload is not None and payload["enabled"] is True
    assert payload["source_research_id"] == "r1"
    assert payload["evidence"][0]["text"] == "body"
    assert payload["sub_queries"] == [{"text": "q"}]

    expired = dict(fresh, saved_at=(now - timedelta(days=31)).isoformat())
    payload_expired = store_mod.build_session_reuse_payload(expired, now=now)
    assert payload_expired["enabled"] is False
    assert payload_expired["skipped_reason"] == "expired"

    monkeypatch.setenv("WORKING_MEMORY_SESSION_REUSE", "false")
    payload_disabled = store_mod.build_session_reuse_payload(fresh, now=now)
    assert payload_disabled["enabled"] is False
    assert payload_disabled["skipped_reason"] == "disabled"
    monkeypatch.setenv("WORKING_MEMORY_SESSION_REUSE", "true")

    fallback = dict(fresh, reuse_evidence=[], evidence=[{"citation_id": 1, "title": "T", "url": "u", "excerpt": "excerpt", "fetched_at": ""}])
    payload_fallback = store_mod.build_session_reuse_payload(fallback, now=now)
    assert payload_fallback["enabled"] is True
    assert payload_fallback["evidence"][0]["text"] == "excerpt"

    no_evidence = dict(fresh, reuse_evidence=[], evidence=[])
    payload_none = store_mod.build_session_reuse_payload(no_evidence, now=now)
    assert payload_none["enabled"] is False
    assert payload_none["skipped_reason"] == "no_evidence"


def test_resolve_and_build_reuse_parent_and_session(tmp_path, monkeypatch) -> None:
    _reset_store(monkeypatch, tmp_path)
    store_mod = _backend_module("server.task_memory_store")
    store = store_mod.TaskMemoryStore(tmp_path / "task_memory.json")

    async def run() -> None:
        await store.put(
            "r1",
            {
                "research_id": "r1",
                "session_id": "s1",
                "saved_at": (datetime.now() - timedelta(days=1)).isoformat(timespec="seconds"),
                "reuse_evidence": [_evidence_row(1, "Alpha", "alpha body")],
                "sub_queries": [],
            },
        )
        resolved = await store_mod.resolve_and_build_reuse(session_id="s1", exclude_research_id="r2")
        assert resolved["session_id"] == "s1"
        assert resolved["parent_research_id"] == "r1"
        assert resolved["reuse_payload"]["enabled"] is True

        resolved_parent = await store_mod.resolve_and_build_reuse(
            session_id="other", parent_research_id="r1", exclude_research_id="r2"
        )
        assert resolved_parent["session_id"] == "s1"
        assert resolved_parent["parent_research_id"] == "r1"

        missing = await store_mod.resolve_and_build_reuse(
            parent_research_id="r-missing", exclude_research_id="r3"
        )
        assert missing["parent_research_id"] == "r-missing"
        assert missing["reuse_payload"]["enabled"] is False
        assert missing["reuse_payload"]["skipped_reason"] == "parent_not_found"

        no_session = await store_mod.resolve_and_build_reuse(exclude_research_id="r4")
        assert no_session["session_id"] == "r4"
        assert no_session["reuse_payload"] is None

    asyncio.run(run())


def test_api_chat_can_load_by_session_id(monkeypatch) -> None:
    app_mod = _backend_module("server.app")
    captured = {}

    class _FakeAgent:
        def __init__(self, report, config_path="default", headers=None, vector_store=None, task_memory=None):
            captured["task_memory"] = task_memory

        async def chat(self, messages, websocket=None):
            return "ok", []

    async def _fake_load(research_id):
        return None

    async def _fake_load_session(session_id):
        return {"version": 1, "research_id": "latest"} if session_id == "s1" else None

    monkeypatch.setattr(app_mod, "ChatAgentWithMemory", _FakeAgent)
    monkeypatch.setattr(app_mod, "load_task_memory", _fake_load)
    monkeypatch.setattr(app_mod, "load_task_memory_for_session", _fake_load_session)

    async def run() -> None:
        req = app_mod.ChatRequest(
            report="r",
            messages=[{"role": "user", "content": "q"}],
            session_id="s1",
        )
        response = await app_mod.chat(req)
        assert captured["task_memory"]["research_id"] == "latest"
        assert response["response"]["metadata"]["task_memory_used"] is True

        req_miss = app_mod.ChatRequest(
            report="r", messages=[{"role": "user", "content": "q"}], session_id="s-miss"
        )
        response_miss = await app_mod.chat(req_miss)
        assert captured["task_memory"] is None
        assert response_miss["response"]["metadata"]["task_memory_used"] is False

    asyncio.run(run())


def test_save_task_memory_passes_session_fields(tmp_path, monkeypatch) -> None:
    _reset_store(monkeypatch, tmp_path)
    store_mod = _backend_module("server.task_memory_store")

    class _Researcher:
        def export_task_memory(self, research_id: str = "", session_id: str = "", parent_research_id: str = "") -> dict:
            return {
                "version": 1,
                "research_id": research_id,
                "session_id": session_id,
                "parent_research_id": parent_research_id,
                "reuse": {"enabled": True},
            }

    async def run() -> None:
        assert await store_mod.save_task_memory_from_researcher(
            _Researcher(), "r2", session_id="s1", parent_research_id="r1"
        ) is True
        saved = await store_mod.load_task_memory("r2")
        assert saved["session_id"] == "s1"
        assert saved["parent_research_id"] == "r1"

    asyncio.run(run())


# ------------------------------------------------------------------ 研究流程：跳过检索、冲突、失效


class _FakeResearcher:
    def __init__(self, reuse=None):
        self.research_context = ResearchContext(core_query="query")
        self.session_reuse = reuse
        self.report_type = "research_report"
        self.query = "query"


def _make_conductor(reuse, monkeypatch):
    researcher = _FakeResearcher(reuse)
    conductor = ResearchConductor(researcher)
    calls: list[str] = []

    async def _fake_process(sub_query, scraped_data=None, query_domains=None, **kwargs):
        calls.append(sub_query)
        doc = SourceDocument(
            url="https://new.example/1",
            title="New source title",
            content="new retrieved content",
            origin=Origin.WEB,
        )
        researcher.research_context.observe([doc])
        entry = researcher.research_context.begin_sub_query(sub_query)
        researcher.research_context.link_evidence(entry.query_id, [doc])
        researcher.research_context.finish_sub_query(sub_query, "done")
        return f"来源：https://new.example/1\n标题：New source title\n内容：new retrieved content\n"

    monkeypatch.setattr(conductor, "_process_sub_query", _fake_process)
    return conductor, researcher, calls


def _reuse_payload() -> dict:
    return {
        "enabled": True,
        "source_research_id": "prev-1",
        "source_saved_at": "1800-12-15T10:00:00",
        "skipped_reason": "",
        "evidence": [
            _evidence_row(1, "Alpha project", "alpha beta capacity details"),
            _evidence_row(2, "Gamma note", "gamma delta value"),
        ],
        "sub_queries": [],
    }


def test_conductor_reuses_evidence_and_skips_retrieval(monkeypatch) -> None:
    conductor, researcher, calls = _make_conductor(_reuse_payload(), monkeypatch)

    async def run() -> list[str]:
        return await conductor._collect_sub_query_contexts(
            ["alpha beta capacity"], [], [], ledger_enabled=True
        )

    results = asyncio.run(run())
    assert calls == []
    assert len(results) == 1
    assert "复用自上一轮研究 prev-1" in results[0]
    assert "复用 · 上一轮 1800-12-15" in results[0]
    meta = researcher.research_context.reuse_meta
    assert meta["enabled"] is True
    assert meta["skipped_retrieval_count"] == 1
    assert meta["unmatched_subqueries"] == 0
    assert len(meta["reused"]) == 1
    assert meta["reused"][0]["old_citation_id"] == 1

    snapshot = researcher.research_context.export_task_memory(
        research_id="r2", session_id="s1", parent_research_id="prev-1"
    )
    assert snapshot["reuse"]["skipped_retrieval_count"] == 1
    assert snapshot["reuse_evidence"][0]["text"] == "alpha beta capacity details"
    assert "复用自上一轮研究 prev-1" not in snapshot["reuse_evidence"][0]["text"]


def test_conductor_retrieves_when_no_candidate_matches(monkeypatch) -> None:
    conductor, researcher, calls = _make_conductor(_reuse_payload(), monkeypatch)

    async def run() -> list[str]:
        return await conductor._collect_sub_query_contexts(
            ["zzzz unrelated topic"], [], [], ledger_enabled=True
        )

    results = asyncio.run(run())
    assert calls == ["zzzz unrelated topic"]
    assert "new retrieved content" in results[0]
    meta = researcher.research_context.reuse_meta
    assert meta["reused"] == []
    assert meta["unmatched_subqueries"] == 1
    assert meta["skipped_retrieval_count"] == 0


def test_conductor_conflict_uses_new_retrieval_and_records(monkeypatch) -> None:
    payload = _reuse_payload()
    payload["evidence"] = [
        {
            **_evidence_row(1, "Alpha project", "alpha beta old capacity", url="https://new.example/1"),
        }
    ]
    conductor, researcher, calls = _make_conductor(payload, monkeypatch)

    async def run() -> list[str]:
        # 第一条子查询匹配旧证据；第二条不匹配先触发新检索，新检索返回同 URL 不同内容 → 冲突
        return await conductor._collect_sub_query_contexts(
            ["alpha beta capacity", "zzzz unrelated topic"], [], [], ledger_enabled=True
        )

    results = asyncio.run(run())
    assert len(calls) == 2  # 先检索不匹配的，再因冲突改检索匹配的
    assert any("new retrieved content" in text for text in results)
    assert all("alpha beta old capacity" not in text for text in results)
    meta = researcher.research_context.reuse_meta
    assert meta["reused"] == []
    assert meta["conflicts"]
    assert meta["conflicts"][0]["reason"] == "same_url"
    assert meta["skipped_retrieval_count"] == 0


def test_conductor_expired_or_disabled_payload_runs_plain_retrieval(monkeypatch) -> None:
    payload = {
        "enabled": False,
        "source_research_id": "prev-1",
        "source_saved_at": "1800-11-01T10:00:00",
        "skipped_reason": "expired",
        "evidence": [_evidence_row(1, "Alpha", "alpha beta capacity")],
        "sub_queries": [],
    }
    conductor, researcher, calls = _make_conductor(payload, monkeypatch)

    async def run() -> list[str]:
        return await conductor._collect_sub_query_contexts(
            ["alpha beta capacity"], [], [], ledger_enabled=True
        )

    results = asyncio.run(run())
    assert calls == ["alpha beta capacity"]
    assert "new retrieved content" in results[0]
    meta = researcher.research_context.reuse_meta
    assert meta["enabled"] is False
    assert meta["skipped_reason"] == "expired"
    assert meta["reused"] == []


# ------------------------------------------------------------------ plan/100 去重与来源上限


def test_select_reuse_candidates_dedupes_identical_source_identity() -> None:
    evidence = [
        _evidence_row(
            1,
            "Alpha project",
            "alpha beta capacity details",
            url="https://example.test/shared/",
        ),
        _evidence_row(
            2,
            "Alpha copy",
            "alpha beta capacity details",
            url="https://EXAMPLE.test/shared",
        ),
    ]
    assignments = select_reuse_candidates(
        ["alpha beta capacity", "alpha beta capacity details"], evidence
    )
    assert len(assignments) == 2
    for item in assignments:
        candidates = item["candidates"]
        assert len(candidates) == 1
        assert candidates[0]["citation_id"] == 1


def test_select_reuse_candidates_global_cap_three_with_previous_order_tie() -> None:
    evidence = [
        _evidence_row(1, "Alpha doc", "alpha amber anchor"),
        _evidence_row(2, "Beta doc", "beta birch breeze"),
        _evidence_row(3, "Gamma doc", "gamma ginkgo grain"),
        _evidence_row(4, "Delta doc", "delta dune drift"),
    ]
    sub_queries = [
        "alpha amber anchor",
        "beta birch breeze",
        "gamma ginkgo grain",
        "delta dune drift",
    ]
    assignments = select_reuse_candidates(sub_queries, evidence)
    assert [item["candidates"][0]["citation_id"] for item in assignments[:3]] == [1, 2, 3]
    assert assignments[3]["candidates"] == []


def test_select_reuse_candidates_ranks_by_highest_overlap_across_subqueries() -> None:
    evidence = [
        _evidence_row(1, "", "alpha beta"),
        _evidence_row(2, "", "gamma delta epsilon zeta"),
        _evidence_row(3, "", "gamma delta epsilon"),
        _evidence_row(4, "", "gamma delta"),
    ]
    assignments = select_reuse_candidates(
        ["alpha beta", "gamma delta epsilon zeta"], evidence
    )
    assert [c["citation_id"] for c in assignments[0]["candidates"]] == [1]
    assert [c["citation_id"] for c in assignments[1]["candidates"]] == [2, 3]


def test_conductor_renders_shared_source_once_and_links_all_subqueries(monkeypatch) -> None:
    payload = {
        "enabled": True,
        "source_research_id": "prev-1",
        "source_saved_at": "1800-12-15T10:00:00",
        "skipped_reason": "",
        "evidence": [
            _evidence_row(
                1,
                "Alpha project",
                "alpha beta capacity details",
                url="https://example.test/shared",
            ),
            _evidence_row(2, "Gamma note", "gamma delta value"),
        ],
        "sub_queries": [],
    }
    conductor, researcher, calls = _make_conductor(payload, monkeypatch)
    queries = ["alpha beta capacity", "alpha beta capacity details"]

    async def run() -> list[str]:
        return await conductor._collect_sub_query_contexts(
            queries, [], [], ledger_enabled=True
        )

    results = asyncio.run(run())
    assert calls == []
    assert "复用自上一轮研究 prev-1" in results[0]
    assert results[1] == ""
    combined = " ".join(text for text in results if text)
    assert combined.count("alpha beta capacity details") == 1

    states = {q.text: q for q in researcher.research_context.state.sub_queries}
    for query in queries:
        assert states[query].status == "done"
        assert states[query].evidence_refs == [1]

    meta = researcher.research_context.reuse_meta
    assert meta["skipped_retrieval_count"] == 2
    assert meta["unmatched_subqueries"] == 0
    assert [r["query"] for r in meta["reused"]] == queries
    assert [r["rendered"] for r in meta["reused"]] == [True, False]
    assert meta["unique_source_count"] == 1
    assert len(meta["unique_sources"]) == 1
    assert meta["unique_sources"][0]["old_citation_id"] == 1
    assert meta["unique_sources"][0]["new_citation_id"] == 1
    assert meta["unique_sources"][0]["query_indices"] == [0, 1]
    assert meta["deduped_count"] == 1

    snapshot = researcher.research_context.export_task_memory(
        research_id="r2", session_id="s1", parent_research_id="prev-1"
    )
    reuse_snapshot = snapshot["reuse"]
    assert reuse_snapshot["unique_source_count"] == 1
    assert reuse_snapshot["unique_sources"][0]["url"] == "https://example.test/shared"
    assert reuse_snapshot["deduped_count"] == 1
    assert [r["rendered"] for r in reuse_snapshot["reused"]] == [True, False]
    assert len(snapshot["reuse_evidence"]) == 1


def test_conductor_over_cap_subquery_falls_back_to_retrieval(monkeypatch) -> None:
    payload = {
        "enabled": True,
        "source_research_id": "prev-1",
        "source_saved_at": "1800-12-15T10:00:00",
        "skipped_reason": "",
        "evidence": [
            _evidence_row(1, "Alpha doc", "alpha amber anchor"),
            _evidence_row(2, "Beta doc", "beta birch breeze"),
            _evidence_row(3, "Gamma doc", "gamma ginkgo grain"),
            _evidence_row(4, "Delta doc", "delta dune drift"),
        ],
        "sub_queries": [],
    }
    conductor, researcher, calls = _make_conductor(payload, monkeypatch)
    queries = [
        "alpha amber anchor",
        "beta birch breeze",
        "gamma ginkgo grain",
        "delta dune drift",
    ]

    async def run() -> list[str]:
        return await conductor._collect_sub_query_contexts(
            queries, [], [], ledger_enabled=True
        )

    results = asyncio.run(run())
    assert calls == [queries[3]]
    for index in range(3):
        assert "复用自上一轮研究 prev-1" in results[index]
    assert "new retrieved content" in results[3]
    meta = researcher.research_context.reuse_meta
    assert meta["skipped_retrieval_count"] == 3
    assert meta["unmatched_subqueries"] == 1
    assert meta["unique_source_count"] == 3
    assert [s["old_citation_id"] for s in meta["unique_sources"]] == [1, 2, 3]
    assert len(meta["reused"]) == 3
    assert meta["deduped_count"] == 0


def test_conductor_conflict_removes_shared_source_for_all_subqueries(monkeypatch) -> None:
    payload = {
        "enabled": True,
        "source_research_id": "prev-1",
        "source_saved_at": "1800-12-15T10:00:00",
        "skipped_reason": "",
        "evidence": [
            _evidence_row(
                1,
                "Alpha project",
                "alpha beta capacity details",
                url="https://new.example/1",
            )
        ],
        "sub_queries": [],
    }
    conductor, researcher, calls = _make_conductor(payload, monkeypatch)
    queries = ["alpha beta capacity", "alpha beta capacity details", "zzzz unrelated topic"]

    async def run() -> list[str]:
        return await conductor._collect_sub_query_contexts(
            queries, [], [], ledger_enabled=True
        )

    results = asyncio.run(run())
    assert sorted(calls) == sorted(queries)
    assert all("new retrieved content" in text for text in results)
    meta = researcher.research_context.reuse_meta
    assert meta["reused"] == []
    assert meta["unique_sources"] == []
    assert meta["unique_source_count"] == 0
    assert meta["deduped_count"] == 0
    assert meta["skipped_retrieval_count"] == 0
    assert meta["conflicts"] and meta["conflicts"][0]["reason"] == "same_url"
