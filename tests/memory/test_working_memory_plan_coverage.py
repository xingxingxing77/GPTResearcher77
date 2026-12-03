"""plan/65：计划覆盖解析与补充规划单测。"""

from __future__ import annotations

import json

from gpt_researcher.config.variables.default import DEFAULT_CONFIG
from gpt_researcher.stages.researcher import (
    _fallback_facets,
    _parse_plan_coverage,
)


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
    parsed = _parse_plan_coverage(raw, ["远岭集团 2021 年营收", "总部地址"])
    assert parsed is not None
    facets, supplements = parsed
    assert len(facets) == 2
    assert facets[0].covered_by == [1]
    assert facets[1].status == "supplemented"
    assert supplements == ["远岭集团 员工人数"]


def test_parse_plan_coverage_invalid_returns_none() -> None:
    assert _parse_plan_coverage("not json", ["q"]) is None
    assert _parse_plan_coverage('{"facets": []}', ["q"]) is None


def test_supplements_cap_and_dedupe() -> None:
    raw = json.dumps(
        {
            "facets": [
                {"text": "f1"},
                {"text": "f2"},
                {"text": "f3"},
            ],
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
    parsed = _parse_plan_coverage(raw, ["原查询"])
    assert parsed is not None
    _, supplements = parsed
    assert supplements == ["补充一", "补充二"]


def test_fallback_facets_split_questions() -> None:
    facets = _fallback_facets("2021 年营收是多少？2025 年员工人数是多少？总部在哪？")
    assert len(facets) == 3
    assert facets[0].text.startswith("2021")


def test_plan_coverage_default_on() -> None:
    assert DEFAULT_CONFIG["WORKING_MEMORY_PLAN_COVERAGE"] is True
