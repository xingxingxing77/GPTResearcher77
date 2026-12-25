"""plan/99：多智能体研究通道接入工作记忆的单测。"""

from __future__ import annotations

import asyncio
import copy
import importlib
import json
import sys
from pathlib import Path

import pytest

from multi_agents.memory.task_memory import merge_task_memory_snapshots

REPO_ROOT = Path(__file__).resolve().parents[2]


def _backend_module(name: str):
    backend_dir = str(REPO_ROOT / "backend")
    if backend_dir not in sys.path:
        sys.path.insert(0, backend_dir)
    return importlib.import_module(name)


def _evidence(citation_id: int, url: str, excerpt: str, *, title: str = "") -> dict:
    return {
        "citation_id": citation_id,
        "title": title or f"Title {citation_id}",
        "url": url,
        "excerpt": excerpt,
        "fetched_at": "1800-01-01T00:00:00",
        "first_query_id": citation_id,
        "query_ids": [citation_id],
    }


def _snapshot(
    *,
    query: str = "sub question",
    evidence: list[dict] | None = None,
    reuse_evidence: list[dict] | None = None,
    sub_queries: list[dict] | None = None,
    facets: list[dict] | None = None,
    learnings: list[dict] | None = None,
    open_questions: list[str] | None = None,
    reuse: dict | None = None,
    truncated: bool = False,
) -> dict:
    return {
        "version": 1,
        "research_id": "sub-research",
        "session_id": "sub-session",
        "parent_research_id": "",
        "saved_at": "1800-01-01T00:00:00",
        "query": query,
        "role": "analyst",
        "facets": facets or [],
        "evidence": evidence or [],
        "reuse_evidence": reuse_evidence or [],
        "reuse": reuse,
        "semantic_reuse": None,
        "weak_evidence": None,
        "llm_rewrite": None,
        "sub_queries": sub_queries or [],
        "open_questions": open_questions or [],
        "learnings": learnings or [],
        "truncated": truncated,
    }


# ------------------------------------------------------------------ 快照合并


def test_merge_dedupes_evidence_and_remaps_references() -> None:
    snap1 = _snapshot(
        query="initial question",
        evidence=[
            {
                **_evidence(1, "https://example.test/a", "alpha body", title="Alpha"),
                "first_query_id": 10,
                "query_ids": [10, 11],
            },
            _evidence(2, "https://example.test/b", "beta body", title="Beta"),
        ],
        sub_queries=[
            {"query_id": 10, "text": "alpha query", "status": "done", "zero_reason": "", "recovered_by": "", "evidence_refs": [1, 2]},
            {"query_id": 11, "text": "beta query", "status": "done", "zero_reason": "", "recovered_by": "", "evidence_refs": [2]},
        ],
        reuse_evidence=[
            {"citation_id": 1, "title": "Alpha", "url": "https://example.test/a", "text": "alpha body full", "fetched_at": "1800-01-01T00:00:00"}
        ],
        reuse={
            "enabled": True,
            "source_research_id": "prev-1",
            "source_saved_at": "1799-12-31T00:00:00",
            "skipped_reason": "",
            "reused": [{"old_citation_id": 1, "new_citation_id": 1, "url": "https://example.test/a", "title": "Alpha", "fetched_at": "1800-01-01T00:00:00", "query": "alpha query"}],
            "skipped_retrieval_count": 1,
            "unmatched_subqueries": 0,
            "conflicts": [],
        },
        facets=[
            {
                "facet_id": 1,
                "text": "facet one",
                "plan_status": "covered",
                "evidence_status": "covered",
                "answer_status": "answered",
                "answer_quote": "quote one",
                "slots": [{"label": "slot one", "state": "met", "kind": "direct", "quote": "quote one"}],
                "report_absences": [],
                "uncovered_segments": [],
            }
        ],
    )
    snap2 = _snapshot(
        query="section question",
        evidence=[
            _evidence(1, "https://example.test/a", "alpha body", title="Alpha"),
            _evidence(2, "https://example.test/b", "beta body", title="Beta"),
            _evidence(3, "https://example.test/c", "gamma body", title="Gamma"),
        ],
        sub_queries=[
            {"query_id": 1, "text": "alpha again", "status": "done", "zero_reason": "", "recovered_by": "", "evidence_refs": [1, 3]},
            {"query_id": 2, "text": "beta again", "status": "done", "zero_reason": "", "recovered_by": "", "evidence_refs": [2]},
        ],
        reuse_evidence=[
            {"citation_id": 3, "title": "Gamma", "url": "https://example.test/c", "text": "gamma body full", "fetched_at": "1800-01-01T00:00:00"}
        ],
        reuse={
            "enabled": False,
            "source_research_id": "",
            "source_saved_at": "",
            "skipped_reason": "",
            "reused": [],
            "skipped_retrieval_count": 0,
            "unmatched_subqueries": 1,
            "conflicts": [],
        },
        learnings=[{"text": "learning one", "citation_url": "https://example.test/c"}],
        open_questions=["open one"],
    )
    before = copy.deepcopy([snap1, snap2])
    merged = merge_task_memory_snapshots(
        [snap1, snap2],
        research_id="r-merged",
        session_id="s-1",
        parent_research_id="p-1",
        query="main question",
        role="multi_agent",
        saved_at="1800-01-02T00:00:00",
    )

    assert [item["citation_id"] for item in merged["evidence"]] == [1, 2, 3]
    assert [item["url"] for item in merged["evidence"]] == [
        "https://example.test/a",
        "https://example.test/b",
        "https://example.test/c",
    ]
    assert merged["research_id"] == "r-merged"
    assert merged["session_id"] == "s-1"
    assert merged["parent_research_id"] == "p-1"
    assert merged["query"] == "main question"
    assert merged["role"] == "multi_agent"
    assert merged["saved_at"] == "1800-01-02T00:00:00"
    assert merged["truncated"] is False

    # 子查询编号连续重排，引用编号跟随合并后的证据编号
    assert [item["query_id"] for item in merged["sub_queries"]] == [1, 2, 3, 4]
    assert [item["evidence_refs"] for item in merged["sub_queries"]] == [[1, 2], [2], [1, 3], [2]]
    assert merged["evidence"][0]["first_query_id"] == 1
    assert merged["evidence"][0]["query_ids"] == [1, 2]
    assert merged["evidence"][2]["first_query_id"] == 3

    assert [item["citation_id"] for item in merged["reuse_evidence"]] == [1, 3]
    assert merged["reuse_evidence"][0]["text"] == "alpha body full"
    assert merged["reuse"]["enabled"] is True
    assert merged["reuse"]["source_research_id"] == "prev-1"
    assert merged["reuse"]["skipped_retrieval_count"] == 1
    assert merged["reuse"]["unmatched_subqueries"] == 1
    assert merged["reuse"]["reused"][0]["new_citation_id"] == 1
    assert [facet["facet_id"] for facet in merged["facets"]] == [1]
    assert merged["learnings"][0]["text"] == "learning one"
    assert merged["open_questions"] == ["open one"]
    assert [snap1, snap2] == before


def test_merge_keeps_same_url_different_content_and_same_content_different_url() -> None:
    snap1 = _snapshot(
        evidence=[
            _evidence(1, "https://example.test/a", "body one"),
            _evidence(2, "https://example.test/a", "body two"),
        ]
    )
    snap2 = _snapshot(
        evidence=[
            _evidence(1, "https://example.test/b", "body one"),
        ]
    )
    merged = merge_task_memory_snapshots([snap1, snap2], research_id="r1")
    assert [item["citation_id"] for item in merged["evidence"]] == [1, 2, 3]
    assert [item["url"] for item in merged["evidence"]] == [
        "https://example.test/a",
        "https://example.test/a",
        "https://example.test/b",
    ]


def test_merge_caps_evidence_count_and_marks_truncated() -> None:
    evidence = [
        _evidence(i, f"https://example.test/{i}", f"body {i}") for i in range(1, 46)
    ]
    sub_queries = [
        {"query_id": 1, "text": "many", "status": "done", "zero_reason": "", "recovered_by": "", "evidence_refs": [1, 45]}
    ]
    merged = merge_task_memory_snapshots(
        [_snapshot(evidence=evidence, sub_queries=sub_queries)],
        research_id="r-cap",
    )
    assert len(merged["evidence"]) == 40
    assert [item["citation_id"] for item in merged["evidence"]] == list(range(1, 41))
    assert merged["truncated"] is True
    assert merged["sub_queries"][0]["evidence_refs"] == [1]


def test_merge_caps_reuse_evidence_and_text_length() -> None:
    reuse_evidence = []
    for index in range(1, 26):
        reuse_evidence.append(
            {
                "citation_id": index,
                "title": f"Title {index}",
                "url": f"https://example.test/r{index}",
                "text": f"prefix-{index} " + ("word " * 400),
                "fetched_at": "1800-01-01T00:00:00",
            }
        )
    evidence = [_evidence(i, f"https://example.test/r{i}", f"body {i}") for i in range(1, 26)]
    merged = merge_task_memory_snapshots(
        [_snapshot(evidence=evidence, reuse_evidence=reuse_evidence)],
        research_id="r-reuse",
    )
    assert len(merged["reuse_evidence"]) == 20
    assert merged["truncated"] is True
    assert all(len(item["text"]) <= 1200 for item in merged["reuse_evidence"])
    assert merged["reuse_evidence"][0]["text"].endswith("…")


def test_merge_caps_facets_slots_and_learnings() -> None:
    facet = {
        "facet_id": 1,
        "text": "facet text",
        "plan_status": "covered",
        "evidence_status": "covered",
        "answer_status": "answered",
        "answer_quote": "quote",
        "slots": [{"label": f"slot {i}", "state": "met", "kind": "direct", "quote": "q"} for i in range(9)],
        "report_absences": [{"item": f"item {i}", "quote": "q"} for i in range(13)],
        "uncovered_segments": ["segment"],
    }
    snap = _snapshot(
        facets=[facet for _ in range(31)],
        learnings=[{"text": f"learning {i}", "citation_url": "https://example.test"} for i in range(21)],
        open_questions=[f"question {i}" for i in range(21)],
    )
    merged = merge_task_memory_snapshots([snap], research_id="r-caps")
    assert len(merged["facets"]) == 30
    assert len(merged["facets"][0]["slots"]) == 8
    assert len(merged["facets"][0]["report_absences"]) == 12
    assert len(merged["learnings"]) == 20
    assert len(merged["open_questions"]) == 20
    assert merged["truncated"] is True


def test_merge_enforces_byte_cap_and_marks_truncated() -> None:
    facets = []
    for index in range(30):
        facets.append(
            {
                "facet_id": index + 1,
                "text": "方面" + "文字" * 250,
                "plan_status": "covered",
                "evidence_status": "covered",
                "answer_status": "answered",
                "answer_quote": "引句" * 150,
                "slots": [
                    {"label": "位" + "字" * 250, "state": "met", "kind": "direct", "quote": "引句" * 150}
                    for _ in range(8)
                ],
                "report_absences": [],
                "uncovered_segments": [],
            }
        )
    merged = merge_task_memory_snapshots([_snapshot(facets=facets)], research_id="r-bytes")
    size = len(json.dumps(merged, ensure_ascii=False).encode("utf-8"))
    assert size <= 64 * 1024
    assert merged["truncated"] is True


def test_merge_propagates_truncated_flag_and_handles_empty_input() -> None:
    merged = merge_task_memory_snapshots(
        [_snapshot(truncated=True)],
        research_id="r-trunc",
        saved_at="1800-01-01T00:00:00",
    )
    assert merged["truncated"] is True
    empty = merge_task_memory_snapshots([], research_id="r-empty", saved_at="1800-01-01T00:00:00")
    assert empty["research_id"] == "r-empty"
    assert empty["session_id"] == "r-empty"
    assert empty["parent_research_id"] == ""
    assert empty["evidence"] == []
    assert empty["reuse_evidence"] == []
    assert empty["reuse"] is None
    assert empty["truncated"] is False


# ------------------------------------------------------------------ 图内接线


def test_research_agent_passes_session_reuse_and_exports_snapshot(monkeypatch) -> None:
    researcher_mod = importlib.import_module("multi_agents.agents.researcher")
    captured: list[dict] = []

    class _FakeResearcher:
        def __init__(self, **kwargs):
            self.kwargs = kwargs
            captured.append(kwargs)
            self.query = kwargs["query"]

        async def conduct_research(self):
            return None

        async def write_report(self):
            return f"report for {self.query}"

        def export_task_memory(self, research_id="", session_id="", parent_research_id=""):
            return _snapshot(
                query=self.query,
                evidence=[_evidence(1, f"https://example.test/{self.query}", f"body {self.query}")],
            )

    monkeypatch.setattr(researcher_mod, "GPTResearcher", _FakeResearcher)
    agent = researcher_mod.ResearchAgent()
    reuse_payload = {"enabled": True, "evidence": [{"citation_id": 1, "text": "alpha beta"}]}
    task = {
        "query": "main question",
        "research_id": "r-main",
        "session_id": "s-1",
        "parent_research_id": "p-1",
        "session_reuse": reuse_payload,
    }

    initial = asyncio.run(agent.run_initial_research({"task": task}))
    assert initial["initial_research"] == "report for main question"
    assert len(initial["task_memory_snapshots"]) == 1
    assert captured[0]["session_reuse"] == reuse_payload
    assert captured[0]["query"] == "main question"

    depth = asyncio.run(agent.run_depth_research({"task": task, "topic": "section one"}))
    assert depth["draft"] == {"section one": "report for section one"}
    assert len(depth["task_memory_snapshots"]) == 1
    assert captured[1]["session_reuse"] == reuse_payload
    assert captured[1]["report_type"] == "subtopic_report"


def test_research_agent_export_failure_does_not_break_research(monkeypatch) -> None:
    researcher_mod = importlib.import_module("multi_agents.agents.researcher")

    class _FakeResearcher:
        def __init__(self, **kwargs):
            self.query = kwargs["query"]

        async def conduct_research(self):
            return None

        async def write_report(self):
            return "report ok"

        def export_task_memory(self, **kwargs):
            raise RuntimeError("export failed")

    monkeypatch.setattr(researcher_mod, "GPTResearcher", _FakeResearcher)
    agent = researcher_mod.ResearchAgent()
    result = asyncio.run(agent.run_initial_research({"task": {"query": "q"}}))
    assert result["initial_research"] == "report ok"
    assert "task_memory_snapshots" not in result


def test_editor_parallel_research_collects_snapshots_and_keeps_empty_update(monkeypatch) -> None:
    editor_mod = importlib.import_module("multi_agents.agents.editor")

    class _FakeChain:
        async def ainvoke(self, task_input, config=None):
            topic = task_input["topic"]
            return {
                "draft": {topic: f"draft {topic}"},
                "task_memory_snapshots": [
                    _snapshot(
                        query=topic,
                        evidence=[_evidence(1, f"https://example.test/{topic}", f"body {topic}")],
                    )
                ],
            }

    class _FakeWorkflow:
        def compile(self):
            return _FakeChain()

    agent = editor_mod.EditorAgent()
    monkeypatch.setattr(agent, "_create_workflow", lambda: _FakeWorkflow())
    state = {
        "task": {"query": "main", "research_id": "r-main"},
        "sections": ["section one", "section two"],
        "title": "Title",
        "research_data": {},
    }
    update = asyncio.run(agent.run_parallel_research(state))
    assert update["research_data"] == {
        "section one": "draft section one",
        "section two": "draft section two",
    }
    assert len(update["task_memory_snapshots"]) == 2
    assert "task_memory_snapshots" not in asyncio.run(
        editor_mod.EditorAgent().run_parallel_research(
            {"sections": ["A"], "research_data": {"A": "existing"}, "task": {"query": "q"}}
        )
    )


def test_publisher_merges_task_memory_without_overwriting_report(monkeypatch) -> None:
    publisher_mod = importlib.import_module("multi_agents.agents.publisher")
    publisher = publisher_mod.PublisherAgent("tmp-output")
    state = {
        "task": {
            "query": "main question",
            "research_id": "r-main",
            "session_id": "s-1",
            "parent_research_id": "p-1",
            "publish_formats": {},
        },
        "sections": ["section one"],
        "research_data": {"section one": "draft section one"},
        "sources": [],
        "headers": {},
        "task_memory_snapshots": [
            _snapshot(
                query="initial",
                evidence=[_evidence(1, "https://example.test/a", "alpha body")],
            ),
            _snapshot(
                query="section one",
                evidence=[
                    _evidence(1, "https://example.test/a", "alpha body"),
                    _evidence(2, "https://example.test/b", "beta body"),
                ],
            ),
        ],
    }
    result = asyncio.run(publisher.run(state))
    assert "draft section one" in result["report"]
    assert result["task_memory"]["research_id"] == "r-main"
    assert result["task_memory"]["session_id"] == "s-1"
    assert result["task_memory"]["parent_research_id"] == "p-1"
    assert [item["citation_id"] for item in result["task_memory"]["evidence"]] == [1, 2]


def test_run_research_task_wires_session_fields_into_task(monkeypatch, tmp_path) -> None:
    main_mod = importlib.import_module("multi_agents.main")
    captured: dict = {}

    class _FakeChiefEditor:
        def __init__(self, task, websocket=None, stream_output=None, tone=None, headers=None):
            captured["task"] = task

        async def run_research_task(self):
            task = captured["task"]
            return {
                "report": "multi report",
                "task_memory": {
                    "version": 1,
                    "research_id": task.get("research_id"),
                    "session_id": task.get("session_id"),
                    "parent_research_id": task.get("parent_research_id"),
                },
            }

    monkeypatch.setattr(main_mod, "ChiefEditorAgent", _FakeChiefEditor)
    task_path = tmp_path / "task.json"
    task_path.write_text(
        json.dumps({"query": "old", "max_sections": 1, "model": "demo"}),
        encoding="utf-8",
    )
    monkeypatch.setenv("MULTI_AGENTS_TASK_PATH", str(task_path))
    monkeypatch.delenv("STRATEGIC_LLM", raising=False)
    reuse_payload = {"enabled": True, "evidence": [{"citation_id": 1, "text": "alpha"}]}

    result = asyncio.run(
        main_mod.run_research_task(
            "new query",
            session_reuse=reuse_payload,
            session_id="s-1",
            parent_research_id="p-1",
            research_id="r-2",
        )
    )
    task = captured["task"]
    assert task["query"] == "new query"
    assert task["max_sections"] == 1
    assert task["model"] == "demo"
    assert task["session_reuse"] == reuse_payload
    assert task["session_id"] == "s-1"
    assert task["parent_research_id"] == "p-1"
    assert task["research_id"] == "r-2"
    assert result["task_memory"]["research_id"] == "r-2"
    assert result["report"] == "multi report"


# ------------------------------------------------------------------ 后端接线与桥接接口


def test_save_task_memory_snapshot_writes_session_fields(tmp_path, monkeypatch) -> None:
    store_mod = _backend_module("server.task_memory_store")
    monkeypatch.setenv("TASK_MEMORY_STORE_PATH", str(tmp_path / "task_memory.json"))
    monkeypatch.delenv("WORKING_MEMORY_TASK_MEMORY", raising=False)
    snapshot = _snapshot(
        query="main",
        evidence=[_evidence(1, "https://example.test/a", "alpha body")],
    )

    async def run() -> None:
        assert await store_mod.save_task_memory_snapshot(
            snapshot, "r-saved", session_id="s-1", parent_research_id="p-1"
        ) is True
        saved = await store_mod.load_task_memory("r-saved")
        assert saved["research_id"] == "r-saved"
        assert saved["session_id"] == "s-1"
        assert saved["parent_research_id"] == "p-1"
        assert saved["evidence"][0]["citation_id"] == 1

        monkeypatch.setenv("WORKING_MEMORY_TASK_MEMORY", "false")
        assert await store_mod.save_task_memory_snapshot(snapshot, "r-off") is False
        assert await store_mod.load_task_memory("r-off") is None
        monkeypatch.delenv("WORKING_MEMORY_TASK_MEMORY", raising=False)

        assert await store_mod.save_task_memory_snapshot(None, "r-bad") is False
        assert await store_mod.save_task_memory_snapshot(snapshot, "") is False
        assert await store_mod.save_task_memory_snapshot({"bad": object()}, "r-bad2") is False

    asyncio.run(run())


def test_websocket_start_multi_agents_passes_reuse_and_saves_snapshot(monkeypatch) -> None:
    server_utils = _backend_module("server.server_utils")
    captured: dict = {}
    snapshot = _snapshot(
        query="main",
        evidence=[_evidence(1, "https://example.test/a", "alpha body")],
    )
    reuse_payload = {"enabled": True, "evidence": [{"citation_id": 1, "text": "alpha body"}]}

    class _FakeManager:
        async def start_streaming(self, *args, **kwargs):
            captured["args"] = args
            captured["kwargs"] = kwargs
            return "multi agent report", snapshot

    async def _fake_resolve(**kwargs):
        captured["resolve"] = kwargs
        return {
            "session_id": "s-1",
            "parent_research_id": "p-1",
            "parent_snapshot": {"research_id": "p-1"},
            "reuse_payload": reuse_payload,
        }

    async def _fake_save_snapshot(data, research_id, session_id=None, parent_research_id=None):
        captured["snapshot"] = data
        captured["save"] = (research_id, session_id, parent_research_id)
        return True

    async def _fake_generate(report, filename):
        captured["report_for_files"] = report
        return {"pdf": "a.pdf", "docx": "a.docx", "md": "a.md"}

    class _FakeWebSocket:
        def __init__(self):
            self.sent = []

        async def send_json(self, data):
            self.sent.append(data)

    monkeypatch.setattr(server_utils, "resolve_and_build_reuse", _fake_resolve)
    monkeypatch.setattr(server_utils, "save_task_memory_snapshot", _fake_save_snapshot)
    monkeypatch.setattr(server_utils, "generate_report_files", _fake_generate)
    ws = _FakeWebSocket()
    payload = json.dumps(
        {
            "task": "multi question",
            "report_type": "multi_agents",
            "report_source": "web",
            "tone": "Objective",
            "research_id": "r-ws-ma",
            "session_id": "s-1",
            "parent_research_id": "p-1",
        }
    )

    async def run() -> None:
        await server_utils.handle_start_command(ws, "start " + payload, _FakeManager())
        assert captured["kwargs"]["session_reuse"] == reuse_payload
        assert captured["kwargs"]["research_id"] == "r-ws-ma"
        assert captured["kwargs"]["session_id"] == "s-1"
        assert captured["kwargs"]["parent_research_id"] == "p-1"
        assert captured["kwargs"]["return_researcher"] is True
        assert captured["snapshot"] is snapshot
        assert captured["save"] == ("r-ws-ma", "s-1", "p-1")
        assert captured["report_for_files"] == "multi agent report"
        assert any(item.get("type") == "path" for item in ws.sent)

    asyncio.run(run())


def test_dispatch_agent_multi_agents_returns_snapshot_only_when_requested(monkeypatch) -> None:
    manager_mod = _backend_module("server.websocket_manager")
    captured: dict = {}
    snapshot = {"version": 1, "evidence": []}

    async def _fake_run_multi_agent_task(**kwargs):
        captured.update(kwargs)
        return {"report": "multi report", "task_memory": snapshot}

    class _FakeLogs:
        async def send_json(self, data):
            return None

    monkeypatch.setattr(manager_mod, "run_multi_agent_task", _fake_run_multi_agent_task)
    reuse = {"enabled": True, "evidence": []}

    async def run() -> None:
        result = await manager_mod._dispatch_agent(
            task="q",
            report_type=manager_mod.ReportType.MultiAgents.value,
            report_source="web",
            source_urls=[],
            document_urls=[],
            tone=manager_mod.Tone.Objective,
            websocket=None,
            logs_handler=_FakeLogs(),
            return_researcher=True,
            session_reuse=reuse,
            research_id="r-1",
            session_id="s-1",
            parent_research_id="p-1",
        )
        assert result == ("multi report", snapshot)
        assert captured["session_reuse"] == reuse
        assert captured["research_id"] == "r-1"
        assert captured["session_id"] == "s-1"
        assert captured["parent_research_id"] == "p-1"

        plain = await manager_mod._dispatch_agent(
            task="q",
            report_type=manager_mod.ReportType.MultiAgents.value,
            report_source="web",
            source_urls=[],
            document_urls=[],
            tone=manager_mod.Tone.Objective,
            websocket=None,
            logs_handler=_FakeLogs(),
            return_researcher=False,
        )
        assert plain == "multi report"

    asyncio.run(run())


def test_http_write_report_multi_agents_saves_snapshot(monkeypatch) -> None:
    app_mod = _backend_module("server.app")
    captured: dict = {}
    snapshot = _snapshot(query="main", evidence=[_evidence(1, "https://example.test/a", "alpha body")])

    async def _fake_resolve(**kwargs):
        return {"session_id": "s-http", "parent_research_id": "p-http", "reuse_payload": None}

    async def _fake_run_agent(**kwargs):
        captured["run_kwargs"] = kwargs
        return "multi report body", snapshot

    async def _fake_write_md_to_word(report, research_id):
        captured["docx_report"] = report
        return "a.docx"

    async def _fake_write_md_to_pdf(report, research_id):
        captured["pdf_report"] = report
        return "a.pdf"

    async def _fake_save_snapshot(data, research_id, session_id=None, parent_research_id=None):
        captured["saved"] = (data, research_id, session_id, parent_research_id)
        return True

    monkeypatch.setattr(app_mod, "resolve_and_build_reuse", _fake_resolve)
    monkeypatch.setattr(app_mod, "run_agent", _fake_run_agent)
    monkeypatch.setattr(app_mod, "write_md_to_word", _fake_write_md_to_word)
    monkeypatch.setattr(app_mod, "write_md_to_pdf", _fake_write_md_to_pdf)
    monkeypatch.setattr(app_mod, "save_task_memory_snapshot", _fake_save_snapshot)
    request = app_mod.ResearchRequest(
        task="multi question",
        report_type="multi_agents",
        report_source="web",
        tone="Objective",
        repo_name="",
        branch_name="",
        session_id="s-http",
        parent_research_id="p-http",
    )
    response = asyncio.run(app_mod.write_report(request, research_id="r-http"))
    assert captured["run_kwargs"]["session_id"] == "s-http"
    assert captured["run_kwargs"]["parent_research_id"] == "p-http"
    assert captured["docx_report"] == "multi report body"
    assert captured["pdf_report"] == "multi report body"
    assert captured["saved"] == (snapshot, "r-http", "s-http", "p-http")
    assert response["research_id"] == "r-http"


def test_task_memory_reuse_endpoint_returns_only_payload(monkeypatch) -> None:
    app_mod = _backend_module("server.app")
    captured: dict = {}
    payload = {
        "enabled": True,
        "source_research_id": "p-1",
        "evidence": [{"citation_id": 1, "url": "https://example.test/a", "text": "alpha body"}],
        "sub_queries": [],
    }

    async def _fake_resolve(**kwargs):
        captured.update(kwargs)
        return {
            "session_id": "s-1",
            "parent_research_id": "p-1",
            "parent_snapshot": {"research_id": "p-1", "evidence": [{"excerpt": "full"}]},
            "reuse_payload": payload,
        }

    monkeypatch.setattr(app_mod, "resolve_and_build_reuse", _fake_resolve)
    response = asyncio.run(
        app_mod.get_task_memory_reuse(
            session_id="s-1", parent_research_id="p-1", exclude_research_id="r-2"
        )
    )
    assert captured == {
        "session_id": "s-1",
        "parent_research_id": "p-1",
        "exclude_research_id": "r-2",
    }
    assert response["session_id"] == "s-1"
    assert response["parent_research_id"] == "p-1"
    assert response["reuse"] == payload
    assert "parent_snapshot" not in response
    assert "snapshot" not in response


def test_task_memory_snapshot_endpoint_saves_and_passes_through_failure(monkeypatch) -> None:
    app_mod = _backend_module("server.app")
    captured: dict = {}

    async def _fake_save(snapshot, research_id, session_id=None, parent_research_id=None):
        captured["save"] = (snapshot, research_id, session_id, parent_research_id)
        return True

    monkeypatch.setattr(app_mod, "save_task_memory_snapshot", _fake_save)
    snapshot = {"version": 1, "evidence": []}
    payload = app_mod.TaskMemorySnapshotRequest(
        research_id="r-2",
        session_id="s-1",
        parent_research_id="r-1",
        snapshot=snapshot,
    )
    response = asyncio.run(app_mod.submit_task_memory_snapshot(payload))
    assert response == {"success": True, "saved": True}
    assert captured["save"] == (snapshot, "r-2", "s-1", "r-1")

    async def _failing_save(*args, **kwargs):
        raise RuntimeError("store failed")

    monkeypatch.setattr(app_mod, "save_task_memory_snapshot", _failing_save)
    failed = asyncio.run(app_mod.submit_task_memory_snapshot(payload))
    assert failed == {"success": False, "saved": False}


def test_chat_falls_back_to_session_snapshot_and_handles_missing(monkeypatch) -> None:
    app_mod = _backend_module("server.app")
    captured: list = []

    class _FakeAgent:
        def __init__(self, report, config_path="default", headers=None, task_memory=None):
            captured.append(task_memory)

        async def chat(self, messages, websocket=None):
            return "answer", []

    snapshot = _snapshot(query="main", evidence=[_evidence(1, "https://example.test/a", "alpha body")])

    async def _fake_load(research_id):
        return None

    async def _fake_load_session(session_id):
        return snapshot if session_id == "s-1" else None

    monkeypatch.setattr(app_mod, "ChatAgentWithMemory", _FakeAgent)
    monkeypatch.setattr(app_mod, "load_task_memory", _fake_load)
    monkeypatch.setattr(app_mod, "load_task_memory_for_session", _fake_load_session)

    async def run() -> None:
        req = app_mod.ChatRequest(
            report="r",
            messages=[{"role": "user", "content": "alpha"}],
            research_id="missing",
            session_id="s-1",
        )
        response = await app_mod.chat(req)
        assert captured[0] is snapshot
        assert response["response"]["metadata"]["task_memory_used"] is True

        req_miss = app_mod.ChatRequest(
            report="r",
            messages=[{"role": "user", "content": "alpha"}],
            research_id="missing",
            session_id="other",
        )
        response_miss = await app_mod.chat(req_miss)
        assert captured[1] is None
        assert response_miss["response"]["metadata"]["task_memory_used"] is False

    asyncio.run(run())
