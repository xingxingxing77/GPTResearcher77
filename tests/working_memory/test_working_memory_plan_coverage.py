"""plan/65 r2：计划覆盖解析、通用兜底与账本三态单测。

异形夹具（无年份/无指标/开放式/多实体）证明兜底只用方面原文，
不含年份/指标/实体拼接规则（AGENTS §0.5.7）。
"""

from __future__ import annotations

import asyncio
import json
import logging

import pytest

import gpt_researcher.context.research_context as research_context_mod
from gpt_researcher.config.variables.default import DEFAULT_CONFIG
from gpt_researcher.context.context_model import FacetStatus, SubQueryStatus
from gpt_researcher.context.research_context import ResearchContext
from gpt_researcher.stages import research_conductor as researcher_mod
from gpt_researcher.stages.research_conductor import (
    _backfill_supplements,
    _fallback_facets,
    _parse_plan_coverage,
    _sanitize_facet_text,
    _strip_variant_query,
)


def _parse(raw: str, planned: list[str]):
    parsed = _parse_plan_coverage(raw, planned)
    if parsed is None:
        return None
    facets, supplements, reasons, dropped = parsed
    return facets, supplements, reasons, dropped


def test_parse_plan_coverage_valid() -> None:
    raw = json.dumps(
        {
            "facets": [
                {"text": "2021 年营业收入", "keywords": ["2021", "营收"]},
                {"text": "2025 年员工人数", "keywords": ["2025", "员工"]},
            ],
            "coverage": [
                {"facet_index": 0, "covered_by": [1]},
                {"facet_index": 1, "covered_by": []},
            ],
            "supplements": [{"facet_indexes": [1], "query": "远岭集团 员工人数"}],
        },
        ensure_ascii=False,
    )
    parsed = _parse(raw, ["远岭集团 2021 年营收", "总部地址"])
    assert parsed is not None
    facets, supplements, reasons, dropped = parsed
    assert len(facets) == 2
    assert facets[0].covered_by == [1]
    assert facets[1].status == "supplemented"
    assert facets[1].supplement_queries == ["远岭集团 员工人数"]
    assert supplements == ["远岭集团 员工人数"]
    assert dropped == 0


def test_parse_plan_coverage_invalid_returns_none() -> None:
    assert _parse("not json", ["q"]) is None
    assert _parse('{"facets": []}', ["q"]) is None


def test_supplements_cap_and_dedupe() -> None:
    raw = json.dumps(
        {
            "facets": [{"text": "f1"}, {"text": "f2"}, {"text": "f3"}],
            "coverage": [
                {"facet_index": 0, "covered_by": []},
                {"facet_index": 1, "covered_by": []},
                {"facet_index": 2, "covered_by": []},
            ],
            "supplements": [
                {"facet_indexes": [0], "query": "补充一"},
                {"facet_indexes": [1], "query": "补充一"},
                {"facet_indexes": [2], "query": "补充二"},
                {"facet_indexes": [2], "query": "补充三"},
            ],
        },
        ensure_ascii=False,
    )
    parsed = _parse(raw, ["原查询"])
    assert parsed is not None
    _, supplements, reasons, _ = parsed
    assert supplements == ["补充一", "补充二"]
    assert "cap" in reasons  # f2 未覆盖但补充已满


# ---------------------------------------------------------------- 通用兜底（异形夹具）


def test_backfill_uses_facet_text_verbatim_no_year_grouping() -> None:
    """无年份/无指标/开放式/多实体方面：兜底查询必须逐字等于方面原文。"""
    raw = json.dumps(
        {
            "facets": [
                {"text": "卓衡智造的主要竞争对手是谁", "keywords": ["卓衡智造", "竞争对手"]},
                {"text": "该行业的政策趋势如何", "keywords": ["政策"]},
                {"text": "对比 A 与 B 的净利率", "keywords": ["净利率"]},
                {"text": "沐川新材未来增长靠什么产品线", "keywords": ["产品线"]},
            ],
            "coverage": [{"facet_index": i, "covered_by": []} for i in range(4)],
            "supplements": [],
        },
        ensure_ascii=False,
    )
    parsed = _parse(raw, ["沐川新材公司概况"])
    assert parsed is not None
    facets, supplements, reasons, _ = parsed
    # 只补前 2 条，且逐字等于方面原文（无拼接、无词表）
    assert supplements == [
        "卓衡智造的主要竞争对手是谁",
        "该行业的政策趋势如何",
    ]
    assert reasons.count("backfilled") == 2
    assert reasons.count("cap") == 2
    assert facets[2].reason == "cap"
    assert facets[3].reason == "cap"


def test_backfill_links_identical_facet_to_planned_query() -> None:
    facets = [
        FacetStatus(facet_id=1, text="青禾医疗2023年研发投入？"),
        FacetStatus(facet_id=2, text="青禾医疗 2025 年销售收入是多少"),
    ]
    supplements: list[str] = []
    reasons = _backfill_supplements(
        facets, ["青禾医疗2023年研发投入是多少".replace("是多少", "")], supplements
    )
    # 第一条归一化后与计划查询等价 → 链接，不新增
    assert facets[0].status == "covered"
    assert facets[0].covered_by == [1]
    assert "linked_existing" in reasons
    # 第二条正常兜底
    assert supplements == ["青禾医疗 2025 年销售收入是多少"]
    assert facets[1].status == "supplemented"


def test_backfill_no_candidate_for_punctuation_only() -> None:
    facets = [FacetStatus(facet_id=1, text="？？？"), FacetStatus(facet_id=2, text="真实问题")]
    supplements: list[str] = []
    reasons = _backfill_supplements(facets, ["q0"], supplements)
    assert facets[0].reason == "no_candidate"
    assert "no_candidate" in reasons
    assert supplements == ["真实问题"]


def test_fallback_facets_then_backfill_generates_supplements() -> None:
    """覆盖检查失败路径：规则方面也必须走同一兜底层，不再返回空补充。"""
    facets = _fallback_facets("配额是多少？并网时间是什么？总部在哪？")
    assert len(facets) == 3
    supplements: list[str] = []
    reasons = _backfill_supplements(facets, ["既有查询"], supplements)
    assert supplements == ["配额是多少", "并网时间是什么"]
    assert reasons.count("backfilled") == 2


# ---------------------------------------------------------------- 源头把关


def test_sanitize_facet_truncates_long_text() -> None:
    long_text = "请分析该公司在" + "各" * 130 + "方面的表现如何？后续还有问题"
    clean, reason = _sanitize_facet_text(long_text)
    assert reason == "truncated"
    assert len(clean) <= 120


def test_facets_and_keywords_caps() -> None:
    raw = json.dumps(
        {
            "facets": [
                {"text": f"方面{i}", "keywords": [f"k{j}" for j in range(10)]}
                for i in range(15)
            ],
            "coverage": [],
            "supplements": [],
        },
        ensure_ascii=False,
    )
    parsed = _parse(raw, ["既有"])
    assert parsed is not None
    facets, _, reasons, dropped = parsed
    assert len(facets) == 12
    assert dropped == 3
    assert "facets_cap" in reasons
    assert all(len(f.keywords) <= 8 for f in facets)
    assert any(f.reason == "keywords_cap" for f in facets)


# ---------------------------------------------------------------- 账本三态与声明


def test_plan_coverage_none_when_unmeasured() -> None:
    ctx = ResearchContext(core_query="q")
    ctx.set_facets([FacetStatus(facet_id=1, text="a")])
    assert ctx.plan_coverage is None  # 未测量不得报 0%


def test_plan_coverage_counts_supplemented() -> None:
    ctx = ResearchContext(core_query="q")
    ctx.set_facets(
        [
            FacetStatus(facet_id=1, text="a", covered_by=[1], status="covered"),
            FacetStatus(facet_id=2, text="b", status="supplemented"),
        ]
    )
    ctx.record_plan_coverage_meta(
        source="llm",
        measured=True,
        seconds=1.0,
        error="",
        backfill_reasons=[],
        dropped_facets=0,
        supplement_count=1,
    )
    assert ctx.plan_coverage == 1.0


@pytest.fixture
def list_facets(monkeypatch):
    """逐条列出形态：断言逐行内容的测试用它；产品默认是只印数量。"""
    monkeypatch.setattr(research_context_mod, "_DECLARATION_LIST_FACETS", True)


def test_derive_facet_evidence_and_declaration(list_facets) -> None:
    ctx = ResearchContext(core_query="q")
    ctx.set_facets(
        [
            FacetStatus(facet_id=1, text="已覆盖有证据", covered_by=[1], status="covered"),
            FacetStatus(facet_id=2, text="补了但没搜到", status="supplemented",
                        supplement_queries=["补了但没搜到"]),
            FacetStatus(facet_id=3, text="没补上"),
        ]
    )
    ctx._state.sub_queries = [
        SubQueryStatus(query_id=1, text="计划一", status="done", evidence_refs=[7]),
        SubQueryStatus(query_id=2, text="补了但没搜到", status="done",
                       evidence_refs=[], attempts=2, zero_reason="no_evidence"),
    ]
    ctx.record_plan_coverage_meta(
        source="llm", measured=True, seconds=1.0, error="",
        backfill_reasons=["backfilled"], dropped_facets=0, supplement_count=1,
    )
    ctx.derive_facet_evidence()
    facets = ctx._state.facets
    assert facets[0].evidence_status == "covered"
    assert facets[1].evidence_status == "missing"
    assert facets[1].variant_attempted is True
    assert facets[2].evidence_status == "unknown"
    assert ctx._state.supplement_recovered_facets == 0
    assert ctx._state.supplement_variant_attempted == 1
    declaration = ctx.coverage_declaration()
    assert "## 未覆盖/未完成方面" in declaration
    assert "没补上：计划未覆盖" in declaration
    assert "补了但没搜到：已规划但未检索到证据" in declaration
    assert "已覆盖有证据" not in declaration


def test_declaration_fallback_source(list_facets) -> None:
    ctx = ResearchContext(core_query="q")
    ctx.set_facets([FacetStatus(facet_id=1, text="某方面", reason="cap")])
    ctx.record_plan_coverage_meta(
        source="fallback", measured=False, seconds=60.0, error="TimeoutError",
        backfill_reasons=["check_failed", "backfilled"], dropped_facets=0,
        supplement_count=1,
    )
    declaration = ctx.coverage_declaration()
    assert "覆盖检查未完成" in declaration
    assert "超出补充上限" in declaration


def test_declaration_count_only_keeps_fixed_lines(monkeypatch) -> None:
    """回滚形态（常量 False）：四类方面行合并成一行数量；不带方面文字的固定行照印。"""
    monkeypatch.setattr(research_context_mod, "_DECLARATION_LIST_FACETS", False)
    ctx = ResearchContext(core_query="q")
    ctx.set_facets(
        [
            FacetStatus(facet_id=1, text="没补上", reason="cap"),
            FacetStatus(facet_id=2, text="补了但没搜到", status="supplemented",
                        supplement_queries=["补了但没搜到"]),
            FacetStatus(facet_id=3, text="覆盖了", covered_by=[1], status="covered"),
        ]
    )
    ctx._state.sub_queries = [
        SubQueryStatus(query_id=1, text="计划一", status="done", evidence_refs=[7]),
        SubQueryStatus(query_id=2, text="补了但没搜到", status="done",
                       evidence_refs=[], attempts=2, zero_reason="no_evidence"),
    ]
    ctx.record_plan_coverage_meta(
        source="llm", measured=True, seconds=1.0, error="",
        backfill_reasons=["backfilled"], dropped_facets=2, supplement_count=1,
    )
    ctx.derive_facet_evidence()
    declaration = ctx.coverage_declaration()
    assert declaration == (
        "## 未覆盖/未完成方面\n\n"
        "- 有 2 个方面未能覆盖或未能确认是否已回答（为避免列出您没有问到的内容，此处不逐条列出）\n"
        "- 另有 2 个方面未展开"
    )


def test_declaration_count_only_with_plan_fallback(monkeypatch) -> None:
    monkeypatch.setattr(research_context_mod, "_DECLARATION_LIST_FACETS", False)
    ctx = ResearchContext(core_query="q")
    ctx.set_facets([FacetStatus(facet_id=1, text="某方面", reason="cap")])
    ctx.record_plan_coverage_meta(
        source="fallback", measured=False, seconds=60.0, error="TimeoutError",
        backfill_reasons=["check_failed"], dropped_facets=0, supplement_count=0,
    )
    declaration = ctx.coverage_declaration()
    assert declaration == (
        "## 未覆盖/未完成方面\n\n"
        "- 覆盖检查未完成（超时或解析失败），以下方面未经逐项核对\n"
        "- 有 1 个方面未能覆盖或未能确认是否已回答（为避免列出您没有问到的内容，此处不逐条列出）"
    )


# ---------------------------------------------------------------- P1.5 词表安全


def test_strip_variant_keeps_single_char_connectors() -> None:
    """r2 收窄后：的/和/及/与 不再被删（防"以及→以、参与→参"式误删）。"""
    assert _strip_variant_query("参与以及共和的产能是多少") == "参与以及共和的产能"


def test_strip_variant_still_removes_question_words() -> None:
    assert _strip_variant_query("2023 年研发投入是多少") == "研发投入"


def test_fallback_facets_split_questions() -> None:
    facets = _fallback_facets("2021 年营收是多少？2025 年员工人数是多少？总部在哪？")
    assert len(facets) == 3
    assert facets[0].text.startswith("2021")


def test_plan_coverage_default_on() -> None:
    assert DEFAULT_CONFIG["WORKING_MEMORY_PLAN_COVERAGE"] is True


# ---------------------------------------------------------------- plan/68 超时形状无关

_SHAPE_FIXTURES = {
    "无年份": "这家营养补充剂厂商的核心原料来源是什么？质检流程如何？",
    "无指标": "公司创始人的从业背景是什么？研发团队的规模有多大？",
    "开放式": "综合来看，这个开源项目的长期价值体现在哪些方面？",
    "多实体对比": "方案 A 和方案 B 在部署成本、维护难度上有什么差异？",
    # plan/81 加四组中性问法：这次要管的两种情形，各配“只有它”和“它加一条具体事实”。
    # 四句都和 15 份考卷的题面没有 4 个字以上连续相同（outputs/验收证据/plan81/evidence_125 的审计）。
    "只有问资料状态的问法": "这本书的后记有没有交代写作时间？",
    "只有比较要求": "两种通勤方式在花销和耗时上差多少？",
    "问资料状态的问法加具体事实": "招生简章说清了住宿安排没有？学费一年多少？",
    "普通的是否问法": "周末的市集照常开放吗？",
}

# plan/81：三条规则的原文（提示词里把小问叫“方面”），单测只锁文字。
_RULE_A = (
    "原始任务里的每个具体信息需求（数量、时间、名称、来源、名单、条件）必须各自成为一条方面；"
    "原始任务同时要求比较、评估、建议或流程时，另加一条专门问这项比较或评估的方面，"
    "不得把具体信息合并进去或替换掉。"
)
_RULE_B = (
    "原始任务问的是某项信息有没有被资料说清楚或公开（问的是资料的状态，不是事实本身）时，"
    "保留这条问法，另拆一条问它指向的具体信息是什么、有哪些；"
    "原始任务问的是某件事本身是否成立时，不额外拆。"
)
_RULE_C = (
    "按规则 B 另拆的那条，只能沿用原始任务里已经出现的说法，不得引入新事物；"
    "原始任务已经直接写明某项具体信息时，不再为它另拆“具体是什么”。"
)


class _FakeCfg:
    fast_llm_model = "fake-model"
    fast_llm_provider = "fake"
    llm_kwargs = {}


class _FakeResearcher:
    cfg = _FakeCfg()

    def add_costs(self, *args, **kwargs) -> None:
        return None


class _FakeConductor:
    """只带 _check_plan_coverage 用到的两个属性，绕开 __init__ 的日志副作用。"""

    researcher = _FakeResearcher()
    logger = logging.getLogger("test-plan68")


def test_plan_coverage_prompt_source_and_atomicity() -> None:
    """plan/71：方面只从原始任务展开、一条只问一件事；子查询只作覆盖映射；无示例。"""
    prompt = researcher_mod._PLAN_COVERAGE_PROMPT
    assert "方面只能来自原始任务的文字和它的直接展开" in prompt
    assert "子查询只用于第 2 步的覆盖判断" in prompt
    assert "每个方面只问一件事" in prompt
    assert "示例" not in prompt
    assert researcher_mod._PLAN_COVERAGE_MAX_TOKENS == 65536


def test_plan81_rules_are_in_prompt_verbatim() -> None:
    """plan/81：规则 A、规则 B 和规则 C 新增两句的原文都在提示词里；C 标明高于 B；仍无示例。"""
    prompt = researcher_mod._PLAN_COVERAGE_PROMPT
    assert _RULE_A in prompt
    assert _RULE_B in prompt
    assert _RULE_C in prompt
    assert "它高于规则 B" in prompt
    assert "示例" not in prompt
    # 规则 B 末尾那句“不列任何具体说法，不举例”是写给改提示词的人的，不进提示词。
    assert "不举例" not in prompt


def test_plan68_timeout_is_shape_independent(monkeypatch) -> None:
    """八组异形查询（无年份/无指标/开放式/多实体，加 plan/81 的四组）：

    wait_for 收到的超时值都是同一常量（与查询内容零关联）；模拟超时后
    八组都走同一备用做法，补充查询只由方面原文生成（AGENTS §0.5.7）。
    """
    captured: dict = {}

    async def _capture_wait_for(coro, timeout=None):
        captured["timeout"] = timeout
        coro.close()
        raise asyncio.TimeoutError()

    class _FakeGateway:
        def __init__(self, *args, **kwargs):
            pass

        def text(self, tier, messages, **kwargs):
            captured["max_tokens"] = kwargs.get("max_tokens")
            captured["prompt"] = messages[0]["content"]

            async def _coro():
                return None

            return _coro()

    monkeypatch.setattr(asyncio, "wait_for", _capture_wait_for)
    monkeypatch.setattr(researcher_mod, "ModelGateway", _FakeGateway)

    for shape, query in _SHAPE_FIXTURES.items():
        captured.clear()
        facets, supplements, meta = asyncio.run(
            researcher_mod.ResearchConductor._check_plan_coverage(
                _FakeConductor(), query, ["已有子查询"]
            )
        )
        assert captured["timeout"] == researcher_mod._PLAN_COVERAGE_TIMEOUT_S
        assert researcher_mod._PLAN_COVERAGE_TIMEOUT_S == 120
        assert captured["max_tokens"] == researcher_mod._PLAN_COVERAGE_MAX_TOKENS == 65536
        assert "已生成子查询（编号从 1 开始）：" in captured["prompt"]
        assert "1. 已有子查询" in captured["prompt"]
        assert "每个方面只问一件事" in captured["prompt"]
        assert meta["source"] == "fallback", shape
        assert meta["measured"] is False, shape
        assert meta["error"] == "TimeoutError", shape
        assert facets, shape
        facet_texts = {f.text for f in facets}
        assert set(supplements) <= facet_texts, shape
        assert meta["backfill_reasons"][:1] == ["check_failed"], shape


def test_plan81_prompt_is_shape_independent(monkeypatch) -> None:
    """八组异形查询发给模型的提示词，除“原始任务”一行外逐字相同（AGENTS §0.5.7）。"""
    prompts: dict = {}

    async def _raise_timeout(coro, timeout=None):
        coro.close()
        raise asyncio.TimeoutError()

    class _FakeGateway:
        def __init__(self, *args, **kwargs):
            pass

        def text(self, tier, messages, **kwargs):
            prompt = messages[0]["content"]
            prompts[prompt.split("原始任务：", 1)[1].split("\n", 1)[0]] = prompt

            async def _coro():
                return None

            return _coro()

    monkeypatch.setattr(asyncio, "wait_for", _raise_timeout)
    monkeypatch.setattr(researcher_mod, "ModelGateway", _FakeGateway)

    for query in _SHAPE_FIXTURES.values():
        asyncio.run(
            researcher_mod.ResearchConductor._check_plan_coverage(
                _FakeConductor(), query, ["已有子查询"]
            )
        )
    assert set(prompts) == set(_SHAPE_FIXTURES.values())

    def without_task_line(prompt: str) -> str:
        return "\n".join(line for line in prompt.split("\n") if not line.startswith("原始任务："))

    reference = without_task_line(next(iter(prompts.values())))
    assert all(without_task_line(prompt) == reference for prompt in prompts.values())
    assert _RULE_A in reference and _RULE_B in reference and _RULE_C in reference
