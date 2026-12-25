"""计划 108 任务 7：用途标签单测（每个迁移后的标签都会在 model.call 事件里发出）。"""

from __future__ import annotations

import json
import logging
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest

from gpt_researcher.actions.agent_creator import choose_agent
from gpt_researcher.actions.query_processing import generate_sub_queries
from gpt_researcher.actions.report_generation import (
    generate_draft_section_titles,
    generate_report,
    summarize_url,
    write_conclusion,
    write_report_introduction,
)
from gpt_researcher.context.context_model import FacetStatus
from gpt_researcher.context.research_context import ResearchContext
from gpt_researcher.events import EventBus, EventKind, bind_event_bus, reset_event_bus
from gpt_researcher.mcp.tool_selector import MCPToolSelector
from gpt_researcher.stages import report_writer as writer_mod
from gpt_researcher.stages.deep_research import DeepResearchSkill
from gpt_researcher.stages.image_generator import ImageGenerator
from gpt_researcher.stages.research_conductor import ResearchConductor
from gpt_researcher.tools import model_gateway
from gpt_researcher.tools.model_gateway import ModelGateway, ModelOutcome, ModelTier
from gpt_researcher.utils.enum import Tone
from gpt_researcher.utils.llm import construct_subtopics


class _Sink:
    name = "list"

    def __init__(self, events):
        self.events = events

    def emit(self, event):
        self.events.append(event)

    def flush(self):
        pass


class _Provider:
    last_response_metadata = {}
    last_usage_metadata = {}

    def __init__(self):
        self.reply = ""
        self.responder = None
        self.calls = 0

    async def get_chat_response(self, messages, stream, websocket=None, **kwargs):
        self.calls += 1
        if self.responder is not None:
            return self.responder(messages)
        return self.reply


async def _no_sleep(*args, **kwargs):
    return None


@pytest.fixture
def bus():
    events = []
    bus = EventBus()
    bus.attach(_Sink(events))
    token = bind_event_bus(bus)
    yield events
    reset_event_bus(token)


@pytest.fixture
def provider(monkeypatch):
    p = _Provider()
    monkeypatch.setattr(model_gateway, "get_llm", lambda name, **kwargs: p)
    monkeypatch.setattr(model_gateway, "_sleep", _no_sleep)
    return p


def _steps(events):
    return [e.step for e in events if e.kind == EventKind.MODEL_CALL]


def _make_cfg(**overrides):
    cfg = SimpleNamespace(
        fast_llm_model="fast-model",
        fast_llm_provider="openai",
        fast_token_limit=65536,
        smart_llm_model="smart-model",
        smart_llm_provider="openai",
        smart_token_limit=65536,
        strategic_llm_model="strategic-model",
        strategic_llm_provider="openai",
        strategic_token_limit=65536,
        llm_kwargs={},
        temperature=0.4,
        agent_role="",
        language="chinese",
        report_format="APA",
        total_words=800,
        max_context_tokens=0,
        max_iterations=3,
        max_subtopics=3,
        reasoning_effort="medium",
        deep_research_breadth=2,
        deep_research_depth=2,
        deep_research_concurrency=2,
        config_path=None,
        working_memory_ledger=True,
        working_memory_plan_coverage=True,
        working_memory_answer_coverage=True,
        working_memory_declaration_gate=False,
        working_memory_llm_rewrite=True,
    )
    for key, value in overrides.items():
        setattr(cfg, key, value)
    return cfg


@pytest.mark.asyncio
async def test_agent_select_role_label(bus, provider):
    provider.reply = json.dumps({"server": "研究员", "agent_role_prompt": "角色"}, ensure_ascii=False)
    await choose_agent("测试查询", _make_cfg())
    assert "agent.select_role" in _steps(bus)


@pytest.mark.asyncio
async def test_plan_sub_queries_label_with_attempt(bus, provider):
    provider.reply = json.dumps(["子查询一"], ensure_ascii=False)
    cfg = _make_cfg()
    result = await generate_sub_queries("查询", "", "research_report", [], cfg)
    assert result == ["子查询一"]
    calls = [e for e in bus if e.kind == EventKind.MODEL_CALL]
    assert calls[0].step == "plan.sub_queries" and calls[0].data["attempt"] == 1


@pytest.mark.asyncio
async def test_plan_coverage_label(bus, provider):
    provider.reply = json.dumps(
        {
            "facets": [{"text": "方面甲", "keywords": ["甲"]}],
            "coverage": [{"facet_index": 0, "covered_by": [1]}],
            "supplements": [],
        },
        ensure_ascii=False,
    )
    cfg = _make_cfg()
    researcher = SimpleNamespace(cfg=cfg, add_costs=lambda *a, **k: None)
    conductor = SimpleNamespace(researcher=researcher, logger=logging.getLogger("p108"))
    facets, supplements, meta = await ResearchConductor._check_plan_coverage(
        conductor, "问题", ["子查询一"]
    )
    assert meta["source"] == "llm" and facets
    assert "plan.coverage" in _steps(bus)


@pytest.mark.asyncio
async def test_recovery_llm_rewrite_label(bus, provider):
    provider.reply = "[]"
    rc = ResearchContext(core_query="query")
    entry = rc.begin_sub_query("缺口查询")
    rc.finish_sub_query("缺口查询", "done", retriever_error_signal=True)
    assert entry.zero_reason == "no_evidence"
    cfg = _make_cfg()
    researcher = SimpleNamespace(research_context=rc, cfg=cfg, costs=0.0)
    researcher.get_costs = lambda: researcher.costs
    researcher.add_costs = lambda cost: setattr(
        researcher, "costs", researcher.costs + float(cost)
    )
    conductor = ResearchConductor(researcher)
    await conductor._apply_bounded_llm_rewrite(["缺口查询"], [""], None, [])
    assert "recovery.llm_rewrite" in _steps(bus)


@pytest.mark.asyncio
async def test_report_write_and_auxiliary_labels(bus, provider):
    cfg = _make_cfg()
    provider.reply = "# 报告正文 [1]"
    await write_report_introduction("查询", "来源：https://u\n标题：t\n内容：c\n", "角色", cfg)
    await write_conclusion("查询", "正文", "角色", cfg)
    await summarize_url("https://u", "内容", "角色", cfg)
    provider.reply = "标题一\n标题二"
    await generate_draft_section_titles("查询", "子题", "上下文", "角色", cfg)
    provider.reply = "# 报告 [1]"
    await generate_report(
        query="查询",
        context="来源：https://u\n标题：t\n内容：c\n",
        agent_role_prompt="角色",
        report_type="research_report",
        tone=Tone.Objective,
        report_source="web",
        websocket=None,
        cfg=cfg,
        main_topic="",
        existing_headers=[],
        relevant_written_contents=[],
        cost_callback=None,
        custom_prompt="",
        headers=None,
    )
    steps = _steps(bus)
    for label in (
        "report.introduction",
        "report.conclusion",
        "report.section_titles",
        "report.summarize_url",
        "report.write",
    ):
        assert label in steps


def _report_researcher(cfg):
    rc = ResearchContext(core_query="问题")
    rc.set_facets(
        [
            FacetStatus(
                facet_id=1,
                text="原料来源以及质检流程是否完整",
                covered_by=[1],
                status="covered",
            )
        ]
    )
    return SimpleNamespace(
        query="问题",
        role="分析员",
        report_type="research_report",
        report_source="web",
        tone=Tone.Objective,
        websocket=None,
        headers={},
        verbose=False,
        kwargs={},
        subtopics=[],
        parent_query="",
        cfg=cfg,
        research_context=rc,
        context=["来源：https://u\n标题：t\n内容：已披露原料来源。\n"],
        get_research_images=lambda: [],
        add_costs=lambda *a, **k: None,
    )


@pytest.mark.asyncio
async def test_answer_coverage_and_declaration_gate_labels(bus, provider):
    cfg = _make_cfg()
    researcher = _report_researcher(cfg)
    main_reply = json.dumps(
        {
            "answers": [
                {
                    "facet_index": 0,
                    "slots": [
                        {
                            "slot": "原料来源",
                            "state": "met",
                            "quote": "已披露原料来源。",
                            "kind": "direct",
                            "confirmation_required": False,
                            "confirmation_quote": "",
                        }
                    ],
                }
            ]
        },
        ensure_ascii=False,
    )
    absence_reply = json.dumps(
        {"items": [{"facet_index": 0, "report_absences": []}]}, ensure_ascii=False
    )

    def responder(messages):
        prompt = str(messages[0].get("content") or "")
        if prompt.startswith(writer_mod._ANSWER_COVERAGE_PROMPT):
            return main_reply
        if prompt.startswith(writer_mod._ANSWER_SLOT_RETRY_PROMPT):
            return main_reply
        if prompt.startswith(writer_mod._REPORT_ABSENCE_PROMPT):
            return absence_reply
        if prompt.startswith(writer_mod._DECLARATION_GATE_PROMPT):
            return json.dumps(
                {"items": [{"item_index": 0, "asked_by_user": True}]},
                ensure_ascii=False,
            )
        return "[]"

    provider.responder = responder
    generator = writer_mod.ReportGenerator(researcher)
    await generator._check_answer_coverage("已披露原料来源。")
    assert researcher.research_context.state.answer_coverage_source == "llm"
    steps = _steps(bus)
    assert "report.answer_coverage" in steps
    assert "report.answer_slots_retry" in steps
    assert "report.report_absences" in steps

    cfg.working_memory_declaration_gate = True
    await generator._build_coverage_declaration()
    assert "report.declaration_gate" in _steps(bus)


@pytest.mark.asyncio
async def test_report_subtopics_label(bus, provider):
    provider.reply = json.dumps({"subtopics": [{"task": "子主题"}]}, ensure_ascii=False)
    cfg = _make_cfg()
    result = await construct_subtopics(task="主题", data="资料", config=cfg)
    assert result.subtopics and result.subtopics[0].task == "子主题"
    assert "report.subtopics" in _steps(bus)


@pytest.mark.asyncio
async def test_context_trust_curate_label(bus, provider):
    provider.reply = "[]"
    cfg = _make_cfg()
    ctx = ResearchContext(core_query="q")
    ctx._deps = SimpleNamespace(cfg=cfg)
    result = await ctx._llm_call(
        messages=[{"role": "user", "content": "筛选来源"}],
        model=cfg.smart_llm_model,
        temperature=0.2,
        max_tokens=8000,
        llm_provider=cfg.smart_llm_provider,
        llm_kwargs=cfg.llm_kwargs,
        cost_callback=None,
    )
    assert result == "[]"
    assert "context.trust_curate" in _steps(bus)


@pytest.mark.asyncio
async def test_search_quick_summary_label(bus, provider, monkeypatch):
    provider.reply = "摘要"
    monkeypatch.setattr(
        "gpt_researcher.agent.get_search_results",
        AsyncMock(return_value=[{"href": "https://u", "body": "b"}]),
    )
    monkeypatch.setattr("langchain_openai.OpenAIEmbeddings", lambda *a, **k: object())
    from gpt_researcher.agent import GPTResearcher

    researcher = GPTResearcher(query="查询")
    summary = await researcher.quick_search("查询", aggregated_summary=True)
    assert summary == "摘要"
    assert "search.quick_summary" in _steps(bus)


@pytest.mark.asyncio
async def test_deep_research_labels(bus, provider):
    cfg = _make_cfg()
    researcher = SimpleNamespace(
        cfg=cfg, websocket=None, tone=None, headers={}, visited_urls=set(), retrievers=[]
    )
    skill = DeepResearchSkill(researcher)
    provider.reply = json.dumps([{"query": "q", "researchGoal": "g"}], ensure_ascii=False)
    await skill.generate_search_queries("主题")
    provider.reply = json.dumps({"questions": ["问题？"]}, ensure_ascii=False)
    await skill.generate_research_plan("主题")
    provider.reply = json.dumps(
        {"learnings": [], "followUpQuestions": []}, ensure_ascii=False
    )
    await skill.process_research_results("主题", "资料")
    steps = _steps(bus)
    for label in (
        "deep_research.queries",
        "deep_research.plan",
        "deep_research.results",
    ):
        assert label in steps


@pytest.mark.asyncio
async def test_image_labels(bus, provider):
    cfg = _make_cfg()
    researcher = SimpleNamespace(cfg=cfg, add_costs=lambda *a, **k: None)
    generator = ImageGenerator(researcher)
    provider.reply = json.dumps(
        [{"title": "图", "prompt": "描述", "section_hint": "节"}], ensure_ascii=False
    )
    await generator._plan_image_concepts("上下文", "查询")
    generator.image_provider = SimpleNamespace(is_available=lambda: True)
    provider.reply = json.dumps(
        {"suggestions": [{"section_number": 1, "image_prompt": "画", "reason": "因"}]},
        ensure_ascii=False,
    )
    await generator.analyze_report_for_images("## 标题\n正文\n", "查询")
    steps = _steps(bus)
    assert "images.plan" in steps and "images.generate" in steps


@pytest.mark.asyncio
async def test_mcp_tool_selection_label(bus, provider):
    provider.reply = "工具选择结果"
    selector = MCPToolSelector(_make_cfg(), researcher=None)
    result = await selector._call_llm_for_tool_selection("提示")
    assert result == "工具选择结果"
    assert "mcp.tool_selection" in _steps(bus)


@pytest.mark.asyncio
async def test_chat_answer_no_tools_label(bus, provider):
    from backend.chat import chat as chat_mod

    provider.reply = "回答"
    agent = chat_mod.ChatAgentWithMemory.__new__(chat_mod.ChatAgentWithMemory)
    agent.config = SimpleNamespace(
        smart_llm_model="smart-model",
        smart_llm_provider="test",
        llm_kwargs={},
        smart_token_limit=1000,
    )
    agent.search_metadata = None
    agent.tavily_client = None
    response, metadata = await agent.process_chat_completion(
        [{"role": "user", "content": "问题"}]
    )
    assert response == "回答" and metadata == []
    assert "chat.answer_no_tools" in _steps(bus)


@pytest.mark.asyncio
async def test_chat_answer_after_tools_label(bus, provider, monkeypatch):
    from backend.chat import chat as chat_mod

    provider.reply = "回退回答"

    async def _empty_tools(**kwargs):
        return "", []

    monkeypatch.setattr(chat_mod, "create_chat_completion_with_tools", _empty_tools)
    agent = chat_mod.ChatAgentWithMemory.__new__(chat_mod.ChatAgentWithMemory)
    agent.config = SimpleNamespace(
        smart_llm_model="smart-model",
        smart_llm_provider="test",
        llm_kwargs={},
        smart_token_limit=1000,
    )
    agent.search_metadata = None
    agent.tavily_client = object()
    response, metadata = await agent.process_chat_completion(
        [{"role": "user", "content": "问题"}]
    )
    assert response == "回退回答" and metadata == []
    assert "chat.answer_after_tools" in _steps(bus)


@pytest.mark.asyncio
async def test_chat_answer_retry_label(bus, monkeypatch):
    from backend.chat import chat as chat_mod
    from gpt_researcher.events import EventKind, get_event_bus

    purposes = []

    class _EmptyThenTextGateway:
        def __init__(self, *args, **kwargs):
            pass

        async def text(self, tier, messages, **kwargs):
            purpose = kwargs.get("purpose")
            purposes.append(purpose)
            get_event_bus().emit(EventKind.MODEL_CALL, purpose, data={"purpose": purpose})
            return ModelOutcome(ok=True, text="" if len(purposes) == 1 else "重试回答")

    monkeypatch.setattr(chat_mod, "ModelGateway", _EmptyThenTextGateway)
    agent = chat_mod.ChatAgentWithMemory.__new__(chat_mod.ChatAgentWithMemory)
    agent.config = SimpleNamespace(
        smart_llm_model="smart-model",
        smart_llm_provider="test",
        llm_kwargs={},
        smart_token_limit=1000,
    )
    agent.search_metadata = None
    agent.tavily_client = None
    response, metadata = await agent.process_chat_completion(
        [{"role": "user", "content": "问题"}]
    )
    assert response == "重试回答" and metadata == []
    assert purposes == ["chat.answer_no_tools", "chat.answer"]
    assert "chat.answer" in _steps(bus)


@pytest.mark.asyncio
async def test_chat_short_term_state_label(bus, provider):
    from backend.chat.short_term_memory import extract_short_term_state

    provider.reply = json.dumps(
        {"constraints": ["只答一句"], "user_facts": [], "aliases": [], "corrections": [], "summary": ""},
        ensure_ascii=False,
    )
    parsed = await extract_short_term_state(
        None,
        "只答一句",
        model="smart-model",
        provider="test",
        llm_kwargs={},
        token_limit=1000,
        timeout=5,
    )
    assert parsed and parsed["constraints"] == ["只答一句"]
    assert "chat.short_term_state" in _steps(bus)
