"""计划 108 任务 5：五处输出额度补齐与规划档默认额度。"""

from __future__ import annotations

import json
from types import SimpleNamespace

import pytest

from gpt_researcher.actions.agent_creator import choose_agent
from gpt_researcher.config.config import Config
from gpt_researcher.mcp.tool_selector import MCPToolSelector
from gpt_researcher.stages.deep_research import DeepResearchSkill
from gpt_researcher.stages.image_generator import ImageGenerator
from gpt_researcher.tools import model_gateway


async def _no_sleep(*args, **kwargs):
    return None


class _QuotaProvider:
    """额度小于 65536 就返回空正文，否则返回固定正文（模拟思考模型吃光额度）。"""

    def __init__(self, max_tokens, reply):
        self.max_tokens = max_tokens
        self.reply = reply
        self.calls = 0
        self.last_response_metadata = {}
        self.last_usage_metadata = {}

    async def get_chat_response(self, messages, stream, websocket=None, **kwargs):
        self.calls += 1
        if self.max_tokens is not None and self.max_tokens < 65536:
            return ""
        return self.reply


def _install_provider(monkeypatch, reply):
    providers = []

    def fake_get_llm(provider, **kwargs):
        provider_obj = _QuotaProvider(kwargs.get("max_tokens"), reply)
        providers.append(provider_obj)
        return provider_obj

    monkeypatch.setattr(model_gateway, "get_llm", fake_get_llm)
    monkeypatch.setattr(model_gateway, "_sleep", _no_sleep)
    return providers


def _make_cfg(**overrides):
    cfg = SimpleNamespace(
        fast_llm_model="fast-model",
        fast_llm_provider="test",
        fast_token_limit=65536,
        smart_llm_model="smart-model",
        smart_llm_provider="test",
        smart_token_limit=65536,
        strategic_llm_model="strategic-model",
        strategic_llm_provider="test",
        strategic_token_limit=65536,
        llm_kwargs={},
        temperature=0.4,
        deep_research_breadth=2,
        deep_research_depth=2,
        deep_research_concurrency=2,
        reasoning_effort="medium",
        config_path=None,
    )
    for key, value in overrides.items():
        setattr(cfg, key, value)
    return cfg


@pytest.mark.asyncio
async def test_choose_agent_uses_smart_tier_quota(monkeypatch):
    reply = json.dumps({"server": "研究员", "agent_role_prompt": "角色"}, ensure_ascii=False)
    providers = _install_provider(monkeypatch, reply)
    cfg = _make_cfg()

    agent, role = await choose_agent("测试查询", cfg)

    assert agent == "研究员" and role == "角色"
    assert providers[0].calls == 1
    assert providers[0].max_tokens == cfg.smart_token_limit == 65536


@pytest.mark.asyncio
async def test_deep_research_results_uses_strategic_tier_quota(monkeypatch):
    reply = json.dumps(
        {"learnings": [{"insight": "要点", "sourceUrl": ""}], "followUpQuestions": []},
        ensure_ascii=False,
    )
    providers = _install_provider(monkeypatch, reply)
    cfg = _make_cfg()
    researcher = SimpleNamespace(
        cfg=cfg,
        websocket=None,
        tone=None,
        headers={},
        visited_urls=set(),
    )
    skill = DeepResearchSkill(researcher)

    result = await skill.process_research_results("topic", "context")

    assert result["learnings"] == ["要点"]
    assert providers[0].calls == 1
    assert providers[0].max_tokens == cfg.strategic_token_limit == 65536


@pytest.mark.asyncio
async def test_image_plan_uses_fast_tier_quota(monkeypatch):
    reply = json.dumps(
        [{"title": "架构图", "prompt": "一张架构图描述", "section_hint": "架构"}],
        ensure_ascii=False,
    )
    providers = _install_provider(monkeypatch, reply)
    cfg = _make_cfg()
    researcher = SimpleNamespace(cfg=cfg, add_costs=lambda *a, **k: None)
    generator = ImageGenerator(researcher)

    concepts = await generator._plan_image_concepts("研究上下文", "测试查询")

    assert concepts and concepts[0]["title"] == "架构图"
    assert providers[0].calls == 1
    assert providers[0].max_tokens == cfg.fast_token_limit == 65536


@pytest.mark.asyncio
async def test_image_analysis_uses_fast_tier_quota(monkeypatch):
    reply = json.dumps(
        {"suggestions": [{"section_number": 1, "image_prompt": "画一张图", "reason": "说明"}]},
        ensure_ascii=False,
    )
    providers = _install_provider(monkeypatch, reply)
    cfg = _make_cfg()
    researcher = SimpleNamespace(cfg=cfg, add_costs=lambda *a, **k: None)
    generator = ImageGenerator(researcher)
    generator.image_provider = SimpleNamespace(is_available=lambda: True)

    suggestions = await generator.analyze_report_for_images("## 第一章\n正文段落\n", "测试查询")

    assert suggestions and suggestions[0]["image_prompt"] == "画一张图"
    assert providers[0].calls == 1
    assert providers[0].max_tokens == cfg.fast_token_limit == 65536


@pytest.mark.asyncio
async def test_mcp_tool_selection_uses_strategic_tier_quota(monkeypatch):
    providers = _install_provider(monkeypatch, "工具选择结果")
    cfg = _make_cfg()
    selector = MCPToolSelector(cfg, researcher=None)

    result = await selector._call_llm_for_tool_selection("选择工具")

    assert result == "工具选择结果"
    assert providers[0].calls == 1
    assert providers[0].max_tokens == cfg.strategic_token_limit == 65536


def test_default_strategic_token_limit_is_65536(monkeypatch):
    monkeypatch.delenv("STRATEGIC_TOKEN_LIMIT", raising=False)
    monkeypatch.delenv("CONFIG_PATH", raising=False)
    cfg = Config()
    assert cfg.strategic_token_limit == 65536
