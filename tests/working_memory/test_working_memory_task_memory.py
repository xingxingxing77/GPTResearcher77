"""plan/93：任务记忆快照导出、存储与报告后追问注入的单测。"""

from __future__ import annotations

import asyncio
import importlib
import json
import sys
from datetime import datetime
from pathlib import Path

import pytest

from gpt_researcher.context.context_model import FacetStatus, Origin, SourceDocument
from gpt_researcher.context.research_context import (
    TASK_MEMORY_VERSION,
    ResearchContext,
)

REPO_ROOT = Path(__file__).resolve().parents[2]



from gpt_researcher.tools.model_gateway import ModelOutcome


class _FakeGateway:
    def __init__(self, fake):
        self._fake = fake

    async def text(self, tier, messages, **kwargs):
        call = {**kwargs, "messages": messages}
        result = await self._fake(**call)
        if isinstance(result, ModelOutcome):
            return result
        return ModelOutcome(ok=True, text="" if result is None else str(result))


def _install_gateway(monkeypatch, module, fake):
    monkeypatch.setattr(module, "ModelGateway", lambda *a, **k: _FakeGateway(fake))

def _make_doc(url: str, content: str, title: str = "") -> SourceDocument:
    return SourceDocument(url=url, title=title, content=content, origin=Origin.WEB)


def _slot(label: str, state: str, *, kind: str = "direct", quote: str = "") -> dict:
    return {
        "slot": label,
        "state": state,
        "quote": quote,
        "kind": kind,
        "confirmation_required": False,
        "confirmation_quote": "",
    }


def _build_context() -> ResearchContext:
    rc = ResearchContext(core_query="测试研究问题", role="分析师")
    docs = rc.observe(
        [
            _make_doc("https://a.example/1", "第一份来源的正文 " * 300 + "TAILMARKER", title="来源一"),
            _make_doc("https://a.example/2", "第二份来源只有一小段。", title="来源二"),
        ]
    )
    entry = rc.begin_sub_query("子查询一")
    rc.link_evidence(entry.query_id, docs)
    rc.finish_sub_query("子查询一", "done")
    rc.set_facets(
        [
            FacetStatus(facet_id=1, text="方面一", covered_by=[1], status="covered"),
            FacetStatus(facet_id=2, text="方面二", covered_by=[1], status="uncovered"),
        ]
    )
    rc.record_facet_answers(
        [
            {
                "status": "answered",
                "quote": "报告里的回答原句。",
                "verified_by": "l1",
                "slots": [
                    _slot("信息位一", "met", quote="报告里的回答原句。"),
                    _slot("信息位二", "unmet"),
                ],
                "report_absences": [
                    {"item": "未披露的具体事项", "quote": "报告说资料没有这个事项。"}
                ],
                "slots_valid": True,
            },
            {"status": "missing", "quote": "", "slots": [], "slots_valid": False},
        ]
    )
    rc.record_answer_coverage_meta(source="llm", measured=True, seconds=1.0, error="")
    rc.add_open_question("还需要确认的问题")
    rc.note_learning("一条研究要点", citation="https://a.example/1")
    return rc


# ------------------------------------------------------------------ 快照导出


def test_export_task_memory_fields_and_evidence() -> None:
    rc = _build_context()
    snapshot = rc.export_task_memory(research_id="r-001")

    assert snapshot["version"] == TASK_MEMORY_VERSION
    assert snapshot["research_id"] == "r-001"
    assert snapshot["query"] == "测试研究问题"
    assert snapshot["role"] == "分析师"
    assert snapshot["truncated"] is False
    assert snapshot["saved_at"]
    assert len(snapshot["facets"]) == 2
    first = snapshot["facets"][0]
    assert first["text"] == "方面一"
    assert first["answer_status"] == "answered"
    assert first["answer_quote"] == "报告里的回答原句。"
    assert first["slots"][0]["label"] == "信息位一"
    assert first["slots"][1]["state"] == "unmet"
    assert first["report_absences"][0]["item"] == "未披露的具体事项"
    assert snapshot["facets"][1]["answer_status"] == "missing"
    assert len(snapshot["evidence"]) == 2
    first_evidence = snapshot["evidence"][0]
    assert first_evidence["citation_id"] == 1
    assert first_evidence["title"] == "来源一"
    assert first_evidence["url"] == "https://a.example/1"
    assert len(first_evidence["excerpt"]) == 300
    assert first_evidence["excerpt"].endswith("…")
    assert "第一份来源的正文" in first_evidence["excerpt"]
    second_evidence = snapshot["evidence"][1]
    assert second_evidence["excerpt"] == "第二份来源只有一小段。"
    assert snapshot["sub_queries"][0]["text"] == "子查询一"
    assert snapshot["sub_queries"][0]["evidence_refs"] == [1, 2]
    assert snapshot["open_questions"] == ["还需要确认的问题"]
    assert snapshot["learnings"][0]["text"] == "一条研究要点"
    # 不保存整篇正文，且可 JSON 序列化
    payload = json.dumps(snapshot, ensure_ascii=False)
    assert "TAILMARKER" not in payload
    assert json.loads(payload)["research_id"] == "r-001"


def test_export_task_memory_does_not_mutate_state() -> None:
    rc = _build_context()
    before = json.dumps(
        {
            "facets": [f.__dict__ for f in rc.state.facets],
            "evidence": [e.__dict__ for e in rc.state.evidence],
        },
        ensure_ascii=False,
        default=str,
    )
    rc.export_task_memory(research_id="r-002")
    after = json.dumps(
        {
            "facets": [f.__dict__ for f in rc.state.facets],
            "evidence": [e.__dict__ for e in rc.state.evidence],
        },
        ensure_ascii=False,
        default=str,
    )
    assert before == after


def test_export_task_memory_empty_context() -> None:
    rc = ResearchContext(core_query="")
    snapshot = rc.export_task_memory()
    assert snapshot["research_id"] == ""
    assert snapshot["facets"] == []
    assert snapshot["evidence"] == []
    assert snapshot["sub_queries"] == []
    assert snapshot["truncated"] is False


def test_export_task_memory_missing_source_keeps_metadata_only() -> None:
    rc = ResearchContext(core_query="q")
    entry = rc.begin_sub_query("q1")
    # 手工构造没有来源账本对应条目的证据引用
    from gpt_researcher.context.context_model import EvidenceRef

    rc.state.evidence.append(
        EvidenceRef(citation_id=99, url="https://missing.example", content_hash="h", first_query_id=entry.query_id)
    )
    snapshot = rc.export_task_memory(research_id="r-003")
    assert snapshot["evidence"] == [
        {
            "citation_id": 99,
            "title": "",
            "url": "https://missing.example",
            "excerpt": "",
            "fetched_at": "",
            "first_query_id": entry.query_id,
            "query_ids": [],
        }
    ]


def test_export_task_memory_caps_evidence_count() -> None:
    rc = ResearchContext(core_query="q")
    docs = rc.observe(
        [_make_doc(f"https://many.example/{i}", f"正文 {i}") for i in range(45)]
    )
    entry = rc.begin_sub_query("q")
    rc.link_evidence(entry.query_id, docs)
    snapshot = rc.export_task_memory(research_id="r-004")
    assert len(snapshot["evidence"]) == 40
    assert snapshot["truncated"] is True
    assert snapshot["evidence"][0]["citation_id"] == 1
    assert snapshot["evidence"][-1]["citation_id"] == 40


def test_export_task_memory_enforces_byte_cap() -> None:
    rc = ResearchContext(core_query="q")
    rc.set_facets(
        [
            FacetStatus(facet_id=i, text=f"方面{i}" + "文字" * 100, covered_by=[1], status="covered")
            for i in range(1, 31)
        ]
    )
    answers = []
    for _ in range(30):
        answers.append(
            {
                "status": "answered",
                "quote": "引句" * 140,
                "slots": [
                    _slot("位" + "字" * 120, "met", quote="引句" * 140),
                    _slot("位二" + "字" * 120, "unmet"),
                ]
                * 1,
                "report_absences": [
                    {"item": "事项" + "字" * 100, "quote": "报告原句" * 60}
                    for _ in range(12)
                ],
                "slots_valid": True,
            }
        )
    rc.record_facet_answers(answers)
    snapshot = rc.export_task_memory(research_id="r-005")
    size = len(json.dumps(snapshot, ensure_ascii=False).encode("utf-8"))
    assert size <= 64 * 1024
    assert snapshot["truncated"] is True


def test_gpt_researcher_export_wrapper() -> None:
    from gpt_researcher.agent import GPTResearcher

    class _Dummy:
        def __init__(self) -> None:
            self.research_context = ResearchContext(core_query="wrapper")

    dummy = _Dummy()
    snapshot = GPTResearcher.export_task_memory(dummy, research_id="r-006")  # type: ignore[arg-type]
    assert snapshot["research_id"] == "r-006"
    assert snapshot["query"] == "wrapper"


# ------------------------------------------------------------------ 存储


def _backend_module(name: str):
    backend_dir = str(REPO_ROOT / "backend")
    if backend_dir not in sys.path:
        sys.path.insert(0, backend_dir)
    return importlib.import_module(name)


def test_task_memory_store_roundtrip_and_corruption(tmp_path) -> None:
    store_mod = _backend_module("server.task_memory_store")
    store = store_mod.TaskMemoryStore(tmp_path / "task_memory.json")

    async def run() -> None:
        assert await store.get("missing") is None
        assert await store.put("r1", {"version": 1, "x": 2}) is True
        assert await store.put("r2", {"version": 1, "x": 3}) is True
        assert await store.get("r1") == {"version": 1, "x": 2}
        assert set(await store.list_ids()) == {"r1", "r2"}
        assert await store.delete("r1") is True
        assert await store.get("r1") is None
        assert await store.delete("r1") is False

        path = store.path
        path.write_text("{not json", encoding="utf-8")
        assert await store.get("r2") is None

    asyncio.run(run())


def test_task_memory_store_write_failure_is_fail_open(tmp_path) -> None:
    store_mod = _backend_module("server.task_memory_store")
    # 路径是一个目录，写入必然失败
    store = store_mod.TaskMemoryStore(tmp_path)

    async def run() -> None:
        assert await store.put("r1", {"a": 1}) is False
        assert await store.get("r1") is None

    asyncio.run(run())


def test_task_memory_switch_and_save_load(tmp_path, monkeypatch) -> None:
    store_mod = _backend_module("server.task_memory_store")
    monkeypatch.setenv("TASK_MEMORY_STORE_PATH", str(tmp_path / "tm.json"))
    monkeypatch.setenv("WORKING_MEMORY_TASK_MEMORY", "true")
    store_mod._default_store = None
    store_mod._default_store_path = None

    class _Researcher:
        def export_task_memory(self, research_id: str = "") -> dict:
            return {"version": 1, "research_id": research_id, "query": "q"}

    async def run() -> None:
        assert await store_mod.save_task_memory_from_researcher(_Researcher(), "r-save") is True
        loaded = await store_mod.load_task_memory("r-save")
        assert loaded is not None and loaded["research_id"] == "r-save"

        monkeypatch.setenv("WORKING_MEMORY_TASK_MEMORY", "false")
        assert await store_mod.save_task_memory_from_researcher(_Researcher(), "r-off") is False
        assert await store_mod.load_task_memory("r-save") is None

    asyncio.run(run())


def test_save_task_memory_failure_does_not_raise(monkeypatch, tmp_path) -> None:
    store_mod = _backend_module("server.task_memory_store")
    monkeypatch.setenv("TASK_MEMORY_STORE_PATH", str(tmp_path / "tm.json"))
    monkeypatch.setenv("WORKING_MEMORY_TASK_MEMORY", "true")
    store_mod._default_store = None
    store_mod._default_store_path = None

    class _Broken:
        def export_task_memory(self, research_id: str = "") -> dict:
            raise RuntimeError("boom")

    async def run() -> None:
        assert await store_mod.save_task_memory_from_researcher(_Broken(), "r-broken") is False

    asyncio.run(run())


# ------------------------------------------------------------------ 聊天提示词与证据选择


def _chat_mod():
    return importlib.import_module("backend.chat.chat")


def _snapshot_for_chat() -> dict:
    evidence = []
    for index in range(1, 13):
        evidence.append(
            {
                "citation_id": index,
                "title": f"Source {index}",
                "url": f"https://example.test/{index}",
                "excerpt": f"alpha beta content number {index}",
                "fetched_at": "",
                "first_query_id": 1,
                "query_ids": [1],
            }
        )
    evidence[2]["title"] = "Gamma report"
    evidence[2]["excerpt"] = "gamma delta details here"
    return {
        "version": 1,
        "research_id": "r-chat",
        "query": "test question",
        "role": "analyst",
        "facets": [
            {
                "facet_id": 1,
                "text": "alpha beta",
                "plan_status": "covered",
                "evidence_status": "covered",
                "answer_status": "missing",
                "answer_quote": "",
                "slots": [
                    {"label": "gamma delta", "state": "unmet", "kind": "direct", "quote": ""}
                ],
                "report_absences": [
                    {"item": "epsilon item", "quote": "report says epsilon is absent"}
                ],
                "uncovered_segments": [],
            }
        ],
        "evidence": evidence,
        "sub_queries": [{"query_id": 1, "text": "alpha query", "status": "done", "zero_reason": "", "evidence_refs": [1]}],
        "open_questions": [],
        "learnings": [],
        "truncated": False,
    }


def test_prompt_without_task_memory_matches_original_behavior() -> None:
    chat = _chat_mod()
    now = datetime(1800, 1, 2, 3, 4, 5)
    prompt = chat.build_chat_system_prompt("报告正文", question="用户提问", task_memory=None, now=now)
    assert "本次研究任务记忆" not in prompt
    assert "追问规则" not in prompt
    assert "假设当前时间是：1800-01-02 03:04:05。" in prompt
    assert "报告：报告正文" in prompt
    assert prompt.endswith("报告：报告正文\n\n            ")


def test_prompt_with_task_memory_injects_block_and_rules() -> None:
    chat = _chat_mod()
    snapshot = _snapshot_for_chat()
    prompt = chat.build_chat_system_prompt(
        "报告正文",
        question="gamma delta",
        task_memory=snapshot,
        now=datetime(1800, 1, 2, 3, 4, 5),
    )
    assert "【本次研究任务记忆】" in prompt
    assert "方面状态：" in prompt
    assert "alpha beta（报告未答）" in prompt
    assert "未满足信息位：gamma delta" in prompt
    assert "资料未提供：epsilon item" in prompt
    assert "[c3] Gamma report | https://example.test/3 | 摘句：gamma delta details here" in prompt
    assert "[c引用编号](链接)" in prompt
    assert "本次研究的资料中没有找到" in prompt
    assert "不要调用 quick_search 重新搜索" in prompt
    assert "不要用 quick_search 代替本次研究缺失的资料" in prompt
    assert "最新外部信息" in prompt


def test_process_chat_completion_retries_empty_response_without_tools(monkeypatch) -> None:
    chat = _chat_mod()

    class _Config:
        smart_llm_model = "fake-model"
        smart_llm_provider = "openai"
        llm_kwargs = {}
        smart_token_limit = 4096

    agent = chat.ChatAgentWithMemory.__new__(chat.ChatAgentWithMemory)
    agent.config = _Config()
    agent.search_metadata = None

    async def _empty_with_tools(**kwargs):
        return "", []

    async def _plain_completion(**kwargs):
        assert kwargs["max_tokens"] == 4096
        return "fallback answer"

    monkeypatch.setattr(chat, "create_chat_completion_with_tools", _empty_with_tools)
    _install_gateway(monkeypatch, chat, _plain_completion)

    async def run() -> None:
        response, metadata = await agent.process_chat_completion(
            [{"role": "user", "content": "question"}]
        )
        assert response == "fallback answer"
        assert metadata == []

    asyncio.run(run())


def test_select_relevant_evidence_prefers_overlap_and_caps() -> None:
    chat = _chat_mod()
    snapshot = _snapshot_for_chat()
    selected = chat.select_relevant_evidence(snapshot, "gamma delta", max_items=8)
    assert selected
    assert selected[0]["citation_id"] == 3
    assert len(selected) <= 8
    unrelated = chat.select_relevant_evidence(snapshot, "zzzzzz", max_items=8)
    assert unrelated == []


def test_select_relevant_evidence_returns_all_when_small() -> None:
    chat = _chat_mod()
    snapshot = _snapshot_for_chat()
    snapshot["evidence"] = snapshot["evidence"][:3]
    selected = chat.select_relevant_evidence(snapshot, "zzzzzz", max_items=8)
    assert [item["citation_id"] for item in selected] == [1, 2, 3]


# ------------------------------------------------------------------ 后端接口与 WebSocket 接线


def _app_mod():
    return _backend_module("server.app")


def test_api_chat_uses_task_memory_by_research_id(monkeypatch) -> None:
    app_mod = _app_mod()
    chat_mod = _chat_mod()
    captured = {}

    class _FakeAgent:
        def __init__(self, report, config_path="default", headers=None, vector_store=None, task_memory=None):
            captured["task_memory"] = task_memory

        async def chat(self, messages, websocket=None):
            return "answer", []

    async def _fake_load(research_id):
        if research_id == "r-hit":
            return _snapshot_for_chat()
        return None

    monkeypatch.setattr(chat_mod, "ChatAgentWithMemory", _FakeAgent)
    monkeypatch.setattr(app_mod, "ChatAgentWithMemory", _FakeAgent)
    monkeypatch.setattr(app_mod, "load_task_memory", _fake_load)

    async def run() -> None:
        req = app_mod.ChatRequest(
            report="r",
            messages=[{"role": "user", "content": "gamma delta"}],
            research_id="r-hit",
        )
        response = await app_mod.chat(req)
        assert captured["task_memory"]["research_id"] == "r-chat"
        assert response["response"]["metadata"]["task_memory_used"] is True

        req_miss = app_mod.ChatRequest(
            report="r", messages=[{"role": "user", "content": "hello"}], research_id="r-miss"
        )
        response_miss = await app_mod.chat(req_miss)
        assert captured["task_memory"] is None
        assert response_miss["response"]["metadata"]["task_memory_used"] is False

        req_none = app_mod.ChatRequest(
            report="r", messages=[{"role": "user", "content": "hello"}]
        )
        response_none = await app_mod.chat(req_none)
        assert captured["task_memory"] is None
        assert response_none["response"]["metadata"]["task_memory_used"] is False

    asyncio.run(run())


def test_websocket_chat_passes_task_memory(monkeypatch) -> None:
    server_utils = _backend_module("server.server_utils")
    captured = {}

    class _FakeAgent:
        def __init__(self, report, config_path="default", headers=None, task_memory=None):
            captured["task_memory"] = task_memory

        async def chat(self, messages, websocket=None):
            return "ws answer", []

    async def _fake_load(research_id):
        return {"version": 1, "research_id": research_id} if research_id == "r-ws" else None

    class _FakeWebSocket:
        def __init__(self):
            self.sent = []

        async def send_json(self, data):
            self.sent.append(data)

    monkeypatch.setattr(server_utils, "ChatAgentWithMemory", _FakeAgent)
    monkeypatch.setattr(server_utils, "load_task_memory", _fake_load)
    ws = _FakeWebSocket()
    payload = json.dumps(
        {"report": "r", "messages": [{"role": "user", "content": "q"}], "research_id": "r-ws"}
    )

    async def run() -> None:
        await server_utils.handle_chat_command(ws, "chat " + payload)
        assert captured["task_memory"]["research_id"] == "r-ws"
        assert ws.sent[-1]["metadata"]["task_memory_used"] is True

    asyncio.run(run())


def test_websocket_start_saves_task_memory_with_research_id(monkeypatch, tmp_path) -> None:
    server_utils = _backend_module("server.server_utils")
    saved = {}

    class _FakeResearcher:
        pass

    class _FakeManager:
        async def start_streaming(self, *args, **kwargs):
            saved["return_researcher"] = kwargs.get("return_researcher")
            return "report text", _FakeResearcher()

    async def _fake_generate_files(report, filename):
        return {"pdf": "a.pdf", "docx": "a.docx", "md": "a.md"}

    async def _fake_save(researcher, research_id, session_id=None, parent_research_id=None):
        saved["research_id"] = research_id
        saved["researcher"] = researcher
        saved["session_id"] = session_id
        saved["parent_research_id"] = parent_research_id
        return True

    class _FakeWebSocket:
        def __init__(self):
            self.sent = []

        async def send_json(self, data):
            self.sent.append(data)

    monkeypatch.setattr(server_utils, "generate_report_files", _fake_generate_files)
    monkeypatch.setattr(server_utils, "save_task_memory_from_researcher", _fake_save)
    ws = _FakeWebSocket()
    payload = json.dumps(
        {
            "task": "test question",
            "report_type": "research_report",
            "report_source": "web",
            "tone": "Objective",
            "research_id": "r-ws-start",
        }
    )

    async def run() -> None:
        await server_utils.handle_start_command(ws, "start " + payload, _FakeManager())
        assert saved["return_researcher"] is True
        assert saved["research_id"] == "r-ws-start"
        assert isinstance(saved["researcher"], _FakeResearcher)
        assert any(item.get("type") == "path" for item in ws.sent)

    asyncio.run(run())


# ---------------------------------------------------------------- 2026-12-27：快照引句去地址


def test_snapshot_cleans_urls_from_quotes_without_touching_ledger() -> None:
    """任务记忆快照的引句不带来源地址；账本原句保持原样（只读事实不改）。"""
    raw_quote = (
        "旧摘要只记录了一款2025年三层蜡布套装（[1](https://example.invalid/old-summary)）；"
        "长期记忆和本轮文档均未提供通常层数。"
    )
    rc = ResearchContext(core_query="测试研究问题")
    rc.set_facets(
        [FacetStatus(facet_id=1, text="蜡布通常几层一套", covered_by=[1], status="covered")]
    )
    rc.record_facet_answers(
        [
            {
                "status": "answered",
                "quote": raw_quote,
                "slots": [
                    _slot("蜡布层数", "met", quote=raw_quote, kind="absence"),
                ],
                "report_absences": [{"item": "蜡布层数", "quote": raw_quote}],
                "slots_valid": True,
            }
        ]
    )
    rc.record_answer_coverage_meta(source="llm", measured=True, seconds=1.0, error="")

    snapshot = rc.export_task_memory(research_id="r-clean")
    payload = json.dumps(snapshot, ensure_ascii=False)

    assert "example.invalid" not in payload
    assert "https://" not in payload
    assert snapshot["facets"][0]["slots"][0]["quote"] == (
        "旧摘要只记录了一款2025年三层蜡布套装（[1]）；长期记忆和本轮文档均未提供通常层数。"
    )
    assert snapshot["facets"][0]["report_absences"][0]["quote"] == (
        "旧摘要只记录了一款2025年三层蜡布套装（[1]）；长期记忆和本轮文档均未提供通常层数。"
    )
    # 账本里的原句不被快照清理改动
    assert rc.state.facets[0].slots[0]["quote"] == raw_quote
