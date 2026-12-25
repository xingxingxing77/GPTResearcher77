"""plan/64：no_evidence 规则型查询变体单测。"""

from __future__ import annotations

from types import SimpleNamespace

from gpt_researcher.config.variables.default import DEFAULT_CONFIG
from gpt_researcher.stages.research_conductor import (
    _build_query_variants,
    _plan_variant_retries,
)


def state(zero_reason: str, attempts: int = 1) -> SimpleNamespace:
    return SimpleNamespace(zero_reason=zero_reason, attempts=attempts)


def test_variant_strips_year_and_question_words() -> None:
    variants = _build_query_variants(
        "远岭集团 2021 年的营业收入是多少", "远岭集团 2021 年的营业收入是多少"
    )
    assert variants
    assert all("2021" not in v for v in variants)
    assert all("是多少" not in v for v in variants)


def test_variant_adds_entity_when_missing() -> None:
    variants = _build_query_variants(
        "2025 年员工人数是多少", "远岭集团 2021、2023、2025 三个年度的经营数据"
    )
    assert variants
    assert variants[0].startswith("远岭集团")
    assert "2025" not in variants[0]


def test_variants_dedup_and_cap() -> None:
    variants = _build_query_variants("远岭集团 2025 年营收", "远岭集团 2025 年营收")
    assert len(variants) <= 2
    assert len(set(variants)) == len(variants)

def test_plan_variants_only_no_evidence() -> None:
    sub_queries = ["a 2025 年数据", "b 2025 年数据", "c 2025 年数据", "d 2025 年数据"]
    states = {
        "a 2025 年数据": state("no_evidence"),
        "b 2025 年数据": state("retrieval_error"),
        "c 2025 年数据": state("no_evidence", attempts=3),
        "d 2025 年数据": state("unknown"),
    }
    selected = _plan_variant_retries(
        sub_queries, states, "远岭集团 2025 年经营数据", max_gaps=3
    )
    assert [x[1] for x in selected] == ["a 2025 年数据"]


def test_plan_variants_cap_gaps() -> None:
    subs = [f"q{i} 2025 年数据" for i in range(5)]
    states = {q: state("no_evidence") for q in subs}
    selected = _plan_variant_retries(subs, states, "远岭集团 2025 年数据", max_gaps=3)
    assert len(selected) == 3


def test_query_variants_default_on() -> None:
    assert DEFAULT_CONFIG["WORKING_MEMORY_QUERY_VARIANTS"] is True
