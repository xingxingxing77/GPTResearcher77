"""plan/65 r2：计划覆盖解析、通用兜底与账本三态单测。

异形夹具（无年份/无指标/开放式/多实体）证明兜底只用方面原文，
不含年份/指标/实体拼接规则（AGENTS §0.5.7）。
"""

from __future__ import annotations

import json

from gpt_researcher.config.variables.default import DEFAULT_CONFIG
from gpt_researcher.context.model import FacetStatus, SubQueryStatus
from gpt_researcher.context.research_context import ResearchContext
from gpt_researcher.stages.researcher import (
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


def test_derive_facet_evidence_and_declaration() -> None:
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


def test_declaration_fallback_source() -> None:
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
