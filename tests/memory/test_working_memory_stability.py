"""plan/103：工作记忆稳定性与退化边界单测。

覆盖：任务记忆块节选/截断说明、三档缺失说法、无密钥不提供工具、回退补全额度、
任务记忆存储损坏先备份、task_memory_status 五种取值、四组形状无关夹具。
"""

from __future__ import annotations

import asyncio
import importlib
import json
import sys
from datetime import datetime
from pathlib import Path

import pytest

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

def _chat_mod():
    return importlib.import_module("backend.chat.chat")


def _backend_module(name: str):
    backend_dir = str(REPO_ROOT / "backend")
    if backend_dir not in sys.path:
        sys.path.insert(0, backend_dir)
    return importlib.import_module(name)


def _snapshot(truncated: bool = False, evidence_count: int = 1, excerpt: str = "alpha beta details") -> dict:
    evidence = []
    for index in range(1, evidence_count + 1):
        evidence.append(
            {
                "citation_id": index,
                "title": f"Source {index}",
                "url": f"https://example.test/{index}",
                "excerpt": excerpt if index == 1 else f"zeta eta theta {index}",
                "fetched_at": "",
                "first_query_id": 1,
                "query_ids": [1],
            }
        )
    return {
        "version": 1,
        "research_id": "r-stability",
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
        "sub_queries": [],
        "open_questions": [],
        "learnings": [],
        "truncated": truncated,
    }


def test_task_memory_block_marks_excerpt_prefix_and_truncation() -> None:
    chat = _chat_mod()
    block = chat.build_task_memory_block(_snapshot(truncated=True), "alpha")
    assert "节选" in block
    assert "不是全文" in block
    assert "裁剪" in block
    assert "truncated" in block or "未展示" in block
    assert "alpha beta details" in block


def test_task_memory_block_no_selected_evidence_uses_excerpt_wording() -> None:
    chat = _chat_mod()
    block = chat.build_task_memory_block(_snapshot(evidence_count=12), "omega")
    assert "证据摘句里没有找到" in block
    assert "不能断定资料里没有" in block
    assert "不要编造" in block


def test_task_memory_rules_separate_three_kinds_of_missing() -> None:
    chat = _chat_mod()
    prompt = chat.build_chat_system_prompt(
        "report text",
        question="q",
        task_memory=_snapshot(),
        now=datetime(1800, 1, 2, 3, 4, 5),
    )
    assert "本次研究的资料中没有找到" in prompt
    assert "本次保存的证据摘句里没有找到" in prompt
    assert "不能断定资料里没有" in prompt
    assert "节选" in prompt
    assert "不要调用 quick_search 重新搜索" in prompt


def test_prompt_without_task_memory_is_identical_when_search_unavailable() -> None:
    chat = _chat_mod()
    now = datetime(1800, 1, 2, 3, 4, 5)
    base = chat.build_chat_system_prompt("报告正文", question="用户提问", task_memory=None, now=now)
    base2 = chat.build_chat_system_prompt(
        "报告正文", question="用户提问", task_memory=None, now=now, search_available=False
    )
    assert base == base2
    assert "本次研究任务记忆" not in base2
    assert "追问规则" not in base2
    assert base2.endswith("报告：报告正文\n\n            ")


def test_task_memory_prompt_warns_when_search_key_missing() -> None:
    chat = _chat_mod()
    now = datetime(1800, 1, 2, 3, 4, 5)
    with_key = chat.build_chat_system_prompt("r", question="q", task_memory=_snapshot(), now=now)
    no_key = chat.build_chat_system_prompt(
        "r", question="q", task_memory=_snapshot(), now=now, search_available=False
    )
    assert "联网搜索不可用" in no_key
    assert "联网搜索不可用" not in with_key


def test_no_search_key_skips_tool_binding_and_passes_token_limit(monkeypatch) -> None:
    chat = _chat_mod()

    class _Config:
        smart_llm_model = "fake-model"
        smart_llm_provider = "openai"
        llm_kwargs = {}
        smart_token_limit = 65536

    agent = chat.ChatAgentWithMemory.__new__(chat.ChatAgentWithMemory)
    agent.config = _Config()
    agent.search_metadata = None
    agent.tavily_client = None
    captured = {}

    async def _tools_not_expected(**kwargs):
        raise AssertionError("无密钥时不应走带工具补全")

    async def _plain_completion(**kwargs):
        captured.update(kwargs)
        return "plain answer"

    monkeypatch.setattr(chat, "create_chat_completion_with_tools", _tools_not_expected)
    _install_gateway(monkeypatch, chat, _plain_completion)

    async def run() -> None:
        response, metadata = await agent.process_chat_completion(
            [{"role": "user", "content": "question"}]
        )
        assert response == "plain answer"
        assert metadata == []

    asyncio.run(run())
    assert captured["max_tokens"] == 65536


def test_with_search_key_binds_tools_and_passes_token_limit(monkeypatch) -> None:
    chat = _chat_mod()

    class _Config:
        smart_llm_model = "fake-model"
        smart_llm_provider = "openai"
        llm_kwargs = {}
        smart_token_limit = 65536

    agent = chat.ChatAgentWithMemory.__new__(chat.ChatAgentWithMemory)
    agent.config = _Config()
    agent.search_metadata = None
    agent.tavily_client = object()
    captured = {}

    async def _tools(**kwargs):
        captured.update(kwargs)
        return "tool answer", []

    async def _plain_completion(**kwargs):
        raise AssertionError("有密钥且工具轮正常时不应走普通补全")

    monkeypatch.setattr(chat, "create_chat_completion_with_tools", _tools)
    _install_gateway(monkeypatch, chat, _plain_completion)

    async def run() -> None:
        response, metadata = await agent.process_chat_completion(
            [{"role": "user", "content": "question"}]
        )
        assert response == "tool answer"
        assert metadata == []

    asyncio.run(run())
    assert captured["max_tokens"] == 65536


def test_empty_response_retry_uses_smart_token_limit(monkeypatch) -> None:
    chat = _chat_mod()

    class _Config:
        smart_llm_model = "fake-model"
        smart_llm_provider = "openai"
        llm_kwargs = {}
        smart_token_limit = 65536

    agent = chat.ChatAgentWithMemory.__new__(chat.ChatAgentWithMemory)
    agent.config = _Config()
    agent.search_metadata = None
    agent.tavily_client = object()
    captured = {}

    async def _empty_with_tools(**kwargs):
        return "", []

    async def _plain_completion(**kwargs):
        captured.update(kwargs)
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
    assert captured["max_tokens"] == 65536


def test_corrupt_task_memory_store_is_backed_up_and_rebuilt(tmp_path) -> None:
    store_mod = _backend_module("server.task_memory_store")
    path = tmp_path / "task_memory.json"
    path.write_text("{not json", encoding="utf-8")
    store = store_mod.TaskMemoryStore(path)

    async def run() -> None:
        snapshot, status = await store.get_with_status("r1")
        assert snapshot is None
        assert status == "store_corrupt"
        assert await store.put("r1", {"version": 1, "x": 1}) is True
        backups = list(tmp_path.glob("task_memory.corrupt-*.json"))
        assert len(backups) == 1
        assert backups[0].read_text(encoding="utf-8") == "{not json"
        stored = json.loads(path.read_text(encoding="utf-8"))
        assert stored["r1"] == {"version": 1, "x": 1}
        snapshot2, status2 = await store.get_with_status("r1")
        assert snapshot2 == {"version": 1, "x": 1}
        assert status2 == "used"

    asyncio.run(run())


def test_unreadable_store_path_is_not_treated_as_corruption(tmp_path) -> None:
    store_mod = _backend_module("server.task_memory_store")
    # 路径是目录：读不出，但不是 JSON 损坏，不应触发改名备份
    store = store_mod.TaskMemoryStore(tmp_path)

    async def run() -> None:
        snapshot, status = await store.get_with_status("r1")
        assert snapshot is None
        assert status != "store_corrupt"
        assert await store.put("r1", {"a": 1}) is False

    asyncio.run(run())
    assert list(tmp_path.parent.glob("*.corrupt-*")) == []


def test_load_task_memory_status_five_values(tmp_path, monkeypatch) -> None:
    store_mod = _backend_module("server.task_memory_store")
    monkeypatch.setenv("TASK_MEMORY_STORE_PATH", str(tmp_path / "tm.json"))
    monkeypatch.setenv("WORKING_MEMORY_TASK_MEMORY", "true")
    store_mod._default_store = None
    store_mod._default_store_path = None

    async def run() -> None:
        assert await store_mod.load_task_memory_status(None, None) == "no_id"
        assert await store_mod.load_task_memory_status("missing", None) == "not_found"
        store = store_mod.get_task_memory_store()
        assert await store.put("r1", {"version": 1}) is True
        assert await store_mod.load_task_memory_status("r1", None) == "used"
        assert await store_mod.load_task_memory_status(None, "r1") == "used"
        store.path.write_text("{not json", encoding="utf-8")
        assert await store_mod.load_task_memory_status("r1", None) == "store_corrupt"
        monkeypatch.setenv("WORKING_MEMORY_TASK_MEMORY", "false")
        assert await store_mod.load_task_memory_status("r1", None) == "disabled"

    asyncio.run(run())


def test_api_chat_reports_task_memory_status(monkeypatch) -> None:
    app_mod = _backend_module("server.app")
    chat_mod = _chat_mod()

    class _FakeAgent:
        def __init__(self, report, config_path="default", headers=None, vector_store=None, task_memory=None):
            pass

        async def chat(self, messages, websocket=None):
            return "answer", []

    async def _fake_load(research_id):
        return None

    async def _fake_status(research_id, session_id=None):
        return "store_corrupt"

    monkeypatch.setattr(chat_mod, "ChatAgentWithMemory", _FakeAgent)
    monkeypatch.setattr(app_mod, "ChatAgentWithMemory", _FakeAgent)
    monkeypatch.setattr(app_mod, "load_task_memory", _fake_load)
    monkeypatch.setattr(app_mod, "load_task_memory_status", _fake_status)

    async def run() -> None:
        req = app_mod.ChatRequest(
            report="r", messages=[{"role": "user", "content": "hello"}], research_id="r-corrupt"
        )
        response = await app_mod.chat(req)
        meta = response["response"]["metadata"]
        assert meta["task_memory_used"] is False
        assert meta["task_memory_status"] == "store_corrupt"

    asyncio.run(run())


def test_no_search_key_retries_empty_response_once(monkeypatch) -> None:
    chat = _chat_mod()

    class _Config:
        smart_llm_model = "fake-model"
        smart_llm_provider = "openai"
        llm_kwargs = {}
        smart_token_limit = 65536

    agent = chat.ChatAgentWithMemory.__new__(chat.ChatAgentWithMemory)
    agent.config = _Config()
    agent.search_metadata = None
    agent.tavily_client = None
    calls = {"n": 0}

    async def _plain(**kwargs):
        calls["n"] += 1
        return "" if calls["n"] == 1 else "second answer"

    _install_gateway(monkeypatch, chat, _plain)

    async def run() -> None:
        response, metadata = await agent.process_chat_completion(
            [{"role": "user", "content": "question"}]
        )
        assert response == "second answer"
        assert metadata == []
        assert calls["n"] == 2

    asyncio.run(run())
