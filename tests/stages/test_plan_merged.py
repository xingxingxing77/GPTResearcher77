"""计划 115 任务 2：合并规划函数与回退。"""

from __future__ import annotations

from types import SimpleNamespace

import pytest

from gpt_researcher.context.context_model import FacetStatus
from gpt_researcher.context.research_context import ResearchContext
from gpt_researcher.events import EventBus
from gpt_researcher.stages import research_conductor as researcher_mod
from gpt_researcher.stages.research_conductor import ResearchConductor
from gpt_researcher.tools.model_gateway import ModelGateway, ModelOutcome


class _DummyRetriever:
    pass


class _FakeGateway(ModelGateway):
    def __init__(self, outcome):
        super().__init__(None)
        self.outcome = outcome
        self.calls = []

    async def json(self, *args, **kwargs):
        self.calls.append((args, kwargs))
        return self.outcome


def _cfg(**overrides):
    cfg = SimpleNamespace(
        max_iterations=3,
        strategic_token_limit=65536,
        llm_kwargs={},
        plan_merged_call=True,
        max_search_results_per_query=5,
        research_parallel="on",
        working_memory_ledger=True,
        working_memory_plan_coverage=True,
        working_memory_retry=True,
        working_memory_query_variants=True,
        working_memory_answer_coverage=False,
        working_memory_declaration_gate=False,
        working_memory_ledger_semantic=True,
        working_memory_weak_evidence=True,
        working_memory_llm_rewrite=True,
    )
    for key, value in overrides.items():
        setattr(cfg, key, value)
    return cfg


async def _noop_ensure_cache(query):
    return None


def _make_conductor(gateway=None, **cfg_overrides):
    cfg = _cfg(**cfg_overrides)
    researcher = SimpleNamespace(
        cfg=cfg,
        events=EventBus(),
        gateway=gateway,
        research_context=ResearchContext(),
        parent_query="",
        report_type="research_report",
        episodic_memory=None,
        retrievers=[_DummyRetriever],
        query="测试任务",
        multi_source=SimpleNamespace(ensure_cache=_noop_ensure_cache),
    )
    return ResearchConductor(researcher)


def _merged_json():
    return {
        "facets": [
            {"text": "方面一是什么？", "keywords": ["方面一"]},
            {"text": "方面二是什么？", "keywords": ["方面二"]},
        ],
        "sub_queries": ["查询一", "查询二"],
        "coverage": [
            {"facet_index": 0, "covered_by": [1]},
            {"facet_index": 1, "covered_by": [2]},
        ],
    }


@pytest.mark.asyncio
async def test_plan_merged_success_returns_normalized_structure():
    gateway = _FakeGateway(ModelOutcome(ok=True, data=_merged_json()))
    conductor = _make_conductor(gateway=gateway)
    merged = await conductor._plan_merged("原始任务", [], 3)
    assert merged is not None
    assert merged["sub_queries"] == ["查询一", "查询二"]
    assert len(merged["facets"]) == 2
    assert merged["facets"][0].covered_by == [1]
    assert merged["supplements"] == []
    assert gateway.calls and gateway.calls[0][1]["purpose"] == "plan.merged"


@pytest.mark.asyncio
async def test_plan_merged_backfills_uncovered_facet_text():
    data = _merged_json()
    data["coverage"] = [{"facet_index": 0, "covered_by": [1]}, {"facet_index": 1, "covered_by": []}]
    gateway = _FakeGateway(ModelOutcome(ok=True, data=data))
    conductor = _make_conductor(gateway=gateway)
    merged = await conductor._plan_merged("原始任务", [], 3)
    assert merged is not None
    assert merged["supplements"] == ["方面二是什么？"]


@pytest.mark.asyncio
async def test_plan_merged_no_queries_returns_none_with_reason():
    data = _merged_json()
    data.pop("sub_queries")
    conductor = _make_conductor(gateway=_FakeGateway(ModelOutcome(ok=True, data=data)))
    assert await conductor._plan_merged("原始任务", [], 3) is None
    assert conductor._last_plan_merged_reason == "no_queries"


@pytest.mark.asyncio
async def test_plan_merged_empty_facets_returns_none_with_reason():
    data = _merged_json()
    data["facets"] = []
    conductor = _make_conductor(gateway=_FakeGateway(ModelOutcome(ok=True, data=data)))
    assert await conductor._plan_merged("原始任务", [], 3) is None
    assert conductor._last_plan_merged_reason == "no_facets"


@pytest.mark.asyncio
async def test_plan_merged_parse_failed_returns_none_with_reason():
    conductor = _make_conductor(
        gateway=_FakeGateway(ModelOutcome(ok=False, reason="invalid", data=None))
    )
    assert await conductor._plan_merged("原始任务", [], 3) is None
    assert conductor._last_plan_merged_reason == "parse_failed"


@pytest.mark.asyncio
async def test_plan_merged_timeout_returns_none_with_reason():
    conductor = _make_conductor(
        gateway=_FakeGateway(ModelOutcome(ok=False, reason="timeout", data=None))
    )
    assert await conductor._plan_merged("原始任务", [], 3) is None
    assert conductor._last_plan_merged_reason == "timeout"


@pytest.mark.asyncio
async def test_plan_merged_model_failed_returns_none_with_reason():
    conductor = _make_conductor(
        gateway=_FakeGateway(ModelOutcome(ok=False, reason="error", data=None))
    )
    assert await conductor._plan_merged("原始任务", [], 3) is None
    assert conductor._last_plan_merged_reason == "model_failed"


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "query",
    [
        "哪个方案更省电？",
        "请谈谈这个领域未来的发展方向。",
        "How do these two approaches compare in practice?",
        "甲公司和乙公司的交付周期与售后条款有什么区别？",
    ],
)
async def test_plan_merged_handles_shapes(query):
    conductor = _make_conductor(
        gateway=_FakeGateway(ModelOutcome(ok=True, data=_merged_json()))
    )
    merged = await conductor._plan_merged(query, [], 3)
    assert merged is not None
    assert 1 <= len(merged["facets"]) <= 12


@pytest.mark.asyncio
async def test_web_search_uses_merged_plan_and_skips_coverage_check(monkeypatch):
    conductor = _make_conductor()

    async def fake_warmup(query, query_domains=None):
        return [{"title": "参考"}]

    async def fake_merged(query, search_results, max_queries):
        return {
            "facets": [FacetStatus(facet_id=1, text="方面一是什么？")],
            "sub_queries": ["查询一"],
            "supplements": ["补充查询"],
            "backfill_reasons": ["backfilled"],
            "dropped_facets": 0,
            "seconds": 0.1,
        }

    async def forbid(*args, **kwargs):
        raise AssertionError("不应调用两步流程")

    async def fake_collect(sub_queries, scraped_data, query_domains, ledger_enabled):
        collected["sub_queries"] = list(sub_queries)
        return ["上下文"]

    collected = {}
    conductor._warmup_search = fake_warmup
    conductor._plan_merged = fake_merged
    conductor._plan_outline_from_results = forbid
    conductor._check_plan_coverage = forbid
    conductor._collect_sub_query_contexts = fake_collect
    monkeypatch.setattr(researcher_mod._recovery, "default_stages", lambda self: [])
    monkeypatch.setattr(researcher_mod._recovery, "RecoveryLoop", _FakeRecoveryLoop)
    context = await conductor._get_context_by_web_search("原始任务")
    assert context == "上下文"
    state = conductor.researcher.research_context.state
    assert state.plan_source == "merged"
    assert state.plan_coverage_source == "llm"
    assert state.plan_coverage_measured is True
    assert state.facets
    assert collected["sub_queries"] == ["查询一", "补充查询", "原始任务"]


class _FakeRecoveryLoop:
    def __init__(self, *args, **kwargs):
        pass

    async def run(self, rcx):
        return None


@pytest.mark.asyncio
async def test_web_search_falls_back_to_two_step_with_reason(monkeypatch):
    conductor = _make_conductor()
    calls = {"outline": 0, "coverage": 0}

    async def fake_warmup(query, query_domains=None):
        return [{"title": "参考"}]

    async def fake_merged(query, search_results, max_queries):
        conductor._last_plan_merged_reason = "no_queries"
        return None

    async def fake_outline(query, search_results, query_domains=None):
        calls["outline"] += 1
        calls["search_results"] = search_results
        return ["查询一"]

    async def fake_coverage(query, sub_queries):
        calls["coverage"] += 1
        return (
            [FacetStatus(facet_id=1, text="方面一是什么？")],
            ["补充查询"],
            {
                "source": "llm",
                "measured": True,
                "seconds": 0.1,
                "error": "",
                "backfill_reasons": ["backfilled"],
                "dropped_facets": 0,
            },
        )

    async def fake_collect(sub_queries, scraped_data, query_domains, ledger_enabled):
        calls["sub_queries"] = list(sub_queries)
        return ["上下文"]

    conductor._warmup_search = fake_warmup
    conductor._plan_merged = fake_merged
    conductor._plan_outline_from_results = fake_outline
    conductor._check_plan_coverage = fake_coverage
    conductor._collect_sub_query_contexts = fake_collect
    monkeypatch.setattr(researcher_mod._recovery, "default_stages", lambda self: [])
    monkeypatch.setattr(researcher_mod._recovery, "RecoveryLoop", _FakeRecoveryLoop)
    await conductor._get_context_by_web_search("原始任务")
    state = conductor.researcher.research_context.state
    assert state.plan_source == "two_step"
    assert state.plan_source_reason == "no_queries"
    assert calls["outline"] == 1 and calls["coverage"] == 1
    assert calls["search_results"] == [{"title": "参考"}]
    assert calls["sub_queries"] == ["查询一", "补充查询", "原始任务"]


@pytest.mark.asyncio
async def test_web_search_plan_merged_off_uses_two_step(monkeypatch):
    conductor = _make_conductor(plan_merged_call=False)

    async def fake_plan(query, query_domains=None):
        return ["查询一"]

    async def forbid(*args, **kwargs):
        raise AssertionError("开关关闭时不应调用合并规划")

    async def fake_coverage(query, sub_queries):
        return (
            [FacetStatus(facet_id=1, text="方面一是什么？")],
            [],
            {
                "source": "llm",
                "measured": True,
                "seconds": 0.1,
                "error": "",
                "backfill_reasons": [],
                "dropped_facets": 0,
            },
        )

    async def fake_collect(sub_queries, scraped_data, query_domains, ledger_enabled):
        return ["上下文"]

    conductor.plan_research = fake_plan
    conductor._plan_merged = forbid
    conductor._check_plan_coverage = fake_coverage
    conductor._collect_sub_query_contexts = fake_collect
    monkeypatch.setattr(researcher_mod._recovery, "default_stages", lambda self: [])
    monkeypatch.setattr(researcher_mod._recovery, "RecoveryLoop", _FakeRecoveryLoop)
    await conductor._get_context_by_web_search("原始任务")
    state = conductor.researcher.research_context.state
    assert state.plan_source == ""
    assert state.plan_coverage_source == "llm"


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "cfg_overrides",
    [
        {"working_memory_ledger": False},
        {"working_memory_plan_coverage": False},
    ],
)
async def test_web_search_gate_off_skips_both_planners(monkeypatch, cfg_overrides):
    conductor = _make_conductor(**cfg_overrides)

    async def fake_plan(query, query_domains=None):
        return ["查询一"]

    async def forbid(*args, **kwargs):
        raise AssertionError("门控关闭时不应调用规划检查")

    async def fake_collect(sub_queries, scraped_data, query_domains, ledger_enabled):
        return ["上下文"]

    conductor.plan_research = fake_plan
    conductor._plan_merged = forbid
    conductor._check_plan_coverage = forbid
    conductor._collect_sub_query_contexts = fake_collect
    await conductor._get_context_by_web_search("原始任务")
    state = conductor.researcher.research_context.state
    assert state.plan_source == ""
    assert state.plan_coverage_source == "off"
