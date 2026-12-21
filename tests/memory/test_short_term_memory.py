"""plan/105：短期对话记忆轻量实现单测。

覆盖：状态块标注与空状态、内存存储（过期/LRU/4 KB 上限/条数摘要上限）、
一次有界提取调用与解析/重置、提示词无状态逐字兼容、对话流程首轮不注入、
次轮注入并在提取失败时保留旧状态、无编号不读写、接口与 WebSocket 透传。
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


def _stm_mod():
    return importlib.import_module("backend.chat.short_term_memory")


def _backend_module(name: str):
    backend_dir = str(REPO_ROOT / "backend")
    if backend_dir not in sys.path:
        sys.path.insert(0, backend_dir)
    return importlib.import_module(name)


def _state(**overrides):
    state = {
        "constraints": ["回答不超过三条"],
        "user_facts": ["用户说预算是五万元"],
        "aliases": [{"alias": "小甲", "target": "项目甲"}],
        "corrections": [{"old": "旧叫法", "new": "新叫法"}],
        "summary": "前两轮确认了范围和预算",
    }
    state.update(overrides)
    return state


def test_block_contains_sections_labels_and_conflict_rule() -> None:
    stm = _stm_mod()
    block = stm.build_short_term_memory_block(_state())
    assert "【本会话短期记忆】" in block
    assert "回答不超过三条" in block
    assert "用户口述，不是证据" in block
    assert "预算是五万元" in block
    assert "小甲" in block and "项目甲" in block
    assert "旧叫法" in block and "新叫法" in block
    assert "之后用新代号/新说法，不再用旧的" in block
    assert "即使说明已停用" in block
    assert "两者并陈，不悄悄覆盖" in block


def test_empty_state_builds_no_block() -> None:
    stm = _stm_mod()
    assert stm.build_short_term_memory_block(None) == ""
    assert stm.build_short_term_memory_block(stm.empty_state()) == ""
    assert stm.build_short_term_memory_block({"constraints": [], "user_facts": [], "aliases": [], "corrections": [], "summary": ""}) == ""


def test_block_emphasizes_bracketed_literals_and_character_count() -> None:
    stm = _stm_mod()
    block = stm.build_short_term_memory_block(
        _state(
            constraints=[
                "每条结论后写（依据）",
                "全文不超过 120 字",
            ]
        )
    )
    assert "逐字标注" in block
    assert block.count("（依据）") >= 3
    assert "字符数" in block
    assert "标点" in block and "表格符号" in block
    assert "最后检查" in block


def test_store_ttl_lru_and_size_caps() -> None:
    stm = _stm_mod()
    now = {"value": 1000.0}
    store = stm.ShortTermMemoryStore(clock=lambda: now["value"], ttl_seconds=1800, max_sessions=2)

    assert store.get("k1") is None
    huge = _state(
        constraints=["约束" * 80 for _ in range(20)],
        user_facts=["事实" * 80 for _ in range(20)],
        aliases=[{"alias": "别名" * 40, "target": "指向" * 40} for _ in range(20)],
        corrections=[{"old": "旧" * 40, "new": "新" * 40} for _ in range(20)],
        summary="摘要" * 200,
    )
    store.save("k1", huge)
    saved = store.get("k1")
    assert saved is not None
    compact = json.dumps(saved, ensure_ascii=False, separators=(",", ":"))
    assert len(compact.encode("utf-8")) <= 4096
    assert len(saved["constraints"]) <= 8
    assert len(saved["user_facts"]) <= 8
    assert len(saved["aliases"]) <= 8
    assert len(saved["corrections"]) <= 8
    assert len(saved["summary"]) <= 300

    store.save("k2", _state(summary="二"))
    assert store.get("k1") is not None  # 读取刷新最近使用
    store.save("k3", _state(summary="三"))
    assert store.get("k2") is None  # 超 2 个会话淘汰最久未用
    assert store.get("k1") is not None and store.get("k3") is not None

    now["value"] += 1801
    assert store.get("k1") is None
    assert store.get("k3") is None


def test_update_state_preserves_previous_items_when_extraction_omits_or_empties() -> None:
    stm = _stm_mod()
    previous = _state()
    emptied = {
        "constraints": [],
        "user_facts": [],
        "aliases": [],
        "corrections": [],
        "summary": "",
    }
    assert stm.update_state(previous, emptied) == stm.normalize_state(previous)

    partial = {"constraints": ["回答不超过三条"], "summary": "新摘要"}
    updated = stm.update_state(previous, partial)
    assert updated["constraints"] == ["回答不超过三条"]
    assert updated["user_facts"] == previous["user_facts"]
    assert updated["aliases"] == previous["aliases"]
    assert updated["corrections"] == previous["corrections"]
    assert updated["summary"] == "新摘要"


def test_update_state_clear_previous_still_replaces_all() -> None:
    stm = _stm_mod()
    updated = stm.update_state(
        _state(),
        {"clear_previous": True, "constraints": ["只答一句"], "summary": "重开"},
    )
    assert updated["constraints"] == ["只答一句"]
    assert updated["user_facts"] == []
    assert updated["aliases"] == []
    assert updated["corrections"] == []
    assert updated["summary"] == "重开"


def test_parse_extraction_and_clear_previous() -> None:
    stm = _stm_mod()
    parsed = stm.parse_extraction_response(
        '```json\n{"clear_previous": true, "constraints": ["只答一句"], "user_facts": [], '
        '"aliases": [], "corrections": [], "summary": "用户重新开始"}\n```'
    )
    assert isinstance(parsed, dict)
    updated = stm.update_state(_state(), parsed)
    assert updated["constraints"] == ["只答一句"]
    assert updated["user_facts"] == []
    assert updated["aliases"] == []
    assert updated["corrections"] == []
    assert updated["summary"] == "用户重新开始"
    assert stm.parse_extraction_response("不是 JSON 对象") is None


def test_extract_state_uses_one_bounded_call_and_keeps_old_on_error(monkeypatch) -> None:
    stm = _stm_mod()
    calls = []

    async def _fake(**kwargs):
        calls.append(kwargs)
        return '{"constraints":["新约束"],"user_facts":[],"aliases":[],"corrections":[],"summary":"摘要"}'

    _install_gateway(monkeypatch, stm, _fake)
    out = asyncio.run(
        stm.extract_short_term_state(
            _state(),
            "很长" * 5000,
            model="fake-model",
            provider="openai",
            llm_kwargs={},
            token_limit=65536,
            timeout=5,
        )
    )
    assert len(calls) == 1
    assert calls[0]["max_tokens"] == 65536
    assert out is not None and out["constraints"] == ["新约束"]
    joined = "\n".join(str(m.get("content") or "") for m in calls[0]["messages"])
    assert len(joined) < 6000

    calls.clear()

    async def _boom(**kwargs):
        calls.append(kwargs)
        raise RuntimeError("extractor unavailable")

    _install_gateway(monkeypatch, stm, _boom)
    assert (
        asyncio.run(
            stm.extract_short_term_state(
                _state(),
                "最新消息",
                model="fake-model",
                provider="openai",
                llm_kwargs={},
                token_limit=65536,
                timeout=5,
            )
        )
        is None
    )
    assert len(calls) == 1


def test_extract_first_turn_retries_once_when_constraints_missing(monkeypatch) -> None:
    stm = _stm_mod()
    calls = []
    responses = [
        '{"constraints":[],"user_facts":[],"aliases":[],"corrections":[],"summary":"首轮摘要","clear_previous":false}',
        '{"constraints":["每条事实写（依据）"],"user_facts":[],"aliases":[],"corrections":[],"summary":"首轮摘要","clear_previous":false}',
    ]

    async def _fake(**kwargs):
        calls.append(kwargs)
        return responses[len(calls) - 1]

    _install_gateway(monkeypatch, stm, _fake)
    out = asyncio.run(
        stm.extract_short_term_state(
            None,
            "首轮固定要求",
            model="fake-model",
            provider="openai",
            llm_kwargs={},
            token_limit=65536,
            timeout=5,
        )
    )
    assert len(calls) == 2
    assert out is not None and out["constraints"] == ["每条事实写（依据）"]


def test_prompt_is_identical_without_state_and_appends_block_with_state() -> None:
    chat = _chat_mod()
    now = datetime(1800, 1, 2, 3, 4, 5)
    base = chat.build_chat_system_prompt("报告正文", question="问题", task_memory=None, now=now)
    assert (
        chat.build_chat_system_prompt(
            "报告正文", question="问题", task_memory=None, now=now, short_term_state=None
        )
        == base
    )
    with_state = chat.build_chat_system_prompt(
        "报告正文", question="问题", task_memory=None, now=now, short_term_state=_state()
    )
    assert with_state.startswith(base)
    assert with_state != base
    assert "【本会话短期记忆】" in with_state
    assert "回答不超过三条" in with_state


def test_chat_agent_injects_extracted_state_on_first_turn_and_updates_later(monkeypatch) -> None:
    chat = _chat_mod()
    stm = _stm_mod()
    stm.reset_short_term_store()
    monkeypatch.setenv("WORKING_MEMORY_SHORT_TERM", "true")
    captured_prompts = []
    seen_questions = []

    async def _fake_extract(previous_state, latest_message, **kwargs):
        seen_questions.append(latest_message)
        constraints = ["回答不超过三条"]
        if "新约束" in latest_message:
            constraints.append("新约束")
        return {
            "constraints": constraints,
            "user_facts": ["用户说预算是五万元"] if previous_state is None or "预算" in latest_message else [],
            "aliases": [{"alias": "小甲", "target": "项目甲"}] if previous_state is None else [],
            "corrections": [],
            "summary": f"第 {len(seen_questions)} 轮",
        }

    monkeypatch.setattr(stm, "extract_short_term_state", _fake_extract)

    class _Config:
        smart_llm_model = "fake-model"
        smart_llm_provider = "openai"
        llm_kwargs = {}
        smart_token_limit = 65536

    agent = chat.ChatAgentWithMemory.__new__(chat.ChatAgentWithMemory)
    agent.report = "报告正文"
    agent.config = _Config()
    agent.task_memory = None
    agent.tavily_client = None
    agent.search_metadata = None
    agent.conversation_id = "conv-flow"

    async def _fake_process(messages):
        captured_prompts.append(messages[0]["content"])
        return "回答", []

    agent.process_chat_completion = _fake_process

    async def run() -> None:
        await agent.chat([{"role": "user", "content": "首轮要求：回答不超过三条"}])
        await agent.chat(
            [
                {"role": "user", "content": "首轮要求：回答不超过三条"},
                {"role": "assistant", "content": "回答"},
                {"role": "user", "content": "再加一条新约束"},
            ]
        )

    asyncio.run(run())
    assert len(captured_prompts) == 2
    assert "【本会话短期记忆】" in captured_prompts[0]
    assert "回答不超过三条" in captured_prompts[0]
    assert "用户口述，不是证据" in captured_prompts[0]
    assert "【本会话短期记忆】" in captured_prompts[1]
    assert "回答不超过三条" in captured_prompts[1]
    assert "新约束" in captured_prompts[1]
    assert seen_questions == ["首轮要求：回答不超过三条", "再加一条新约束"]
    stm.reset_short_term_store()


def test_chat_agent_first_turn_extraction_failure_falls_back_to_history(monkeypatch) -> None:
    chat = _chat_mod()
    stm = _stm_mod()
    stm.reset_short_term_store()
    monkeypatch.setenv("WORKING_MEMORY_SHORT_TERM", "true")
    captured = []

    async def _none(previous_state, latest_message, **kwargs):
        return None

    monkeypatch.setattr(stm, "extract_short_term_state", _none)

    class _Config:
        smart_llm_model = "fake-model"
        smart_llm_provider = "openai"
        llm_kwargs = {}
        smart_token_limit = 65536

    agent = chat.ChatAgentWithMemory.__new__(chat.ChatAgentWithMemory)
    agent.report = "报告正文"
    agent.config = _Config()
    agent.task_memory = None
    agent.tavily_client = None
    agent.search_metadata = None
    agent.conversation_id = "conv-first-fail"

    async def _fake_process(messages):
        captured.append(messages[0]["content"])
        return "回答", []

    agent.process_chat_completion = _fake_process
    answer, _ = asyncio.run(agent.chat([{"role": "user", "content": "首轮"}]))
    assert answer == "回答"
    assert "【本会话短期记忆】" not in captured[0]
    assert stm.get_short_term_store().get("conv-first-fail") is None
    stm.reset_short_term_store()


def test_chat_agent_extraction_failure_keeps_old_state_and_still_answers(monkeypatch) -> None:
    chat = _chat_mod()
    stm = _stm_mod()
    stm.reset_short_term_store()
    monkeypatch.setenv("WORKING_MEMORY_SHORT_TERM", "true")
    store = stm.get_short_term_store()
    store.save("conv-fail", _state(constraints=["旧约束仍生效"]))
    captured = []

    async def _boom(previous_state, latest_message, **kwargs):
        return None

    monkeypatch.setattr(stm, "extract_short_term_state", _boom)

    class _Config:
        smart_llm_model = "fake-model"
        smart_llm_provider = "openai"
        llm_kwargs = {}
        smart_token_limit = 65536

    agent = chat.ChatAgentWithMemory.__new__(chat.ChatAgentWithMemory)
    agent.report = "报告正文"
    agent.config = _Config()
    agent.task_memory = None
    agent.tavily_client = None
    agent.search_metadata = None
    agent.conversation_id = "conv-fail"

    async def _fake_process(messages):
        captured.append(messages[0]["content"])
        return "仍然回答", []

    agent.process_chat_completion = _fake_process
    answer, _ = asyncio.run(agent.chat([{"role": "user", "content": "继续"}]))
    assert answer == "仍然回答"
    assert "旧约束仍生效" in captured[0]
    assert store.get("conv-fail")["constraints"] == ["旧约束仍生效"]
    stm.reset_short_term_store()


def test_chat_agent_without_conversation_id_or_disabled_never_reads_or_writes(monkeypatch) -> None:
    chat = _chat_mod()
    stm = _stm_mod()
    stm.reset_short_term_store()
    called = {"extract": 0}

    async def _fake_extract(*args, **kwargs):
        called["extract"] += 1
        return {"constraints": ["不应出现"]}

    monkeypatch.setattr(stm, "extract_short_term_state", _fake_extract)

    class _Config:
        smart_llm_model = "fake-model"
        smart_llm_provider = "openai"
        llm_kwargs = {}
        smart_token_limit = 65536

    def _agent(conversation_id=None):
        agent = chat.ChatAgentWithMemory.__new__(chat.ChatAgentWithMemory)
        agent.report = "报告正文"
        agent.config = _Config()
        agent.task_memory = None
        agent.tavily_client = None
        agent.search_metadata = None
        agent.conversation_id = conversation_id
        return agent

    async def _fake_process(messages):
        assert "【本会话短期记忆】" not in messages[0]["content"]
        return "回答", []

    agent = _agent(None)
    agent.process_chat_completion = _fake_process
    asyncio.run(agent.chat([{"role": "user", "content": "你好"}]))

    monkeypatch.setenv("WORKING_MEMORY_SHORT_TERM", "false")
    stm.reset_short_term_store()
    agent2 = _agent("conv-disabled")
    agent2.process_chat_completion = _fake_process
    asyncio.run(agent2.chat([{"role": "user", "content": "你好"}]))
    assert called["extract"] == 0
    assert stm.get_short_term_store().get("conv-disabled") is None


def test_api_chat_and_websocket_pass_optional_conversation_id(monkeypatch) -> None:
    app_mod = _backend_module("server.app")
    server_utils = _backend_module("server.server_utils")
    chat_mod = _chat_mod()
    captured = []

    class _FakeAgent:
        def __init__(self, report, config_path="default", headers=None, vector_store=None, task_memory=None):
            self.conversation_id = None
            self.short_term_memory_status = None

        async def chat(self, messages, websocket=None):
            captured.append((getattr(self, "conversation_id", None), self.short_term_memory_status))
            return "answer", []

    async def _fake_load(research_id):
        return None

    async def _fake_status(research_id, session_id=None):
        return "not_found"

    class _FakeWebSocket:
        def __init__(self):
            self.sent = []

        async def send_json(self, data):
            self.sent.append(data)

    monkeypatch.setattr(chat_mod, "ChatAgentWithMemory", _FakeAgent)
    monkeypatch.setattr(app_mod, "ChatAgentWithMemory", _FakeAgent)
    monkeypatch.setattr(server_utils, "ChatAgentWithMemory", _FakeAgent)
    monkeypatch.setattr(app_mod, "load_task_memory", _fake_load)
    monkeypatch.setattr(app_mod, "load_task_memory_status", _fake_status)
    monkeypatch.setattr(server_utils, "load_task_memory", _fake_load)
    monkeypatch.setattr(server_utils, "load_task_memory_status", _fake_status)

    async def run() -> None:
        req = app_mod.ChatRequest(
            report="r",
            messages=[{"role": "user", "content": "hello"}],
            conversation_id="conv-api",
        )
        await app_mod.chat(req)
        ws = _FakeWebSocket()
        payload = json.dumps(
            {
                "report": "r",
                "messages": [{"role": "user", "content": "q"}],
                "conversation_id": "conv-ws",
            }
        )
        await server_utils.handle_chat_command(ws, "chat " + payload)

    asyncio.run(run())
    assert captured[0][0] == "conv-api"
    assert captured[1][0] == "conv-ws"
