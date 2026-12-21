"""计划 109 任务 2：补查循环骨架与固定工序顺序。"""

from __future__ import annotations

import pytest

from gpt_researcher.stages.recovery import (
    RecoveryLoop,
    default_stages,
    describe_budgets,
)


@pytest.mark.asyncio
async def test_loop_runs_enabled_stages_in_order(fake_conductor, make_rcx):
    ran = []

    class S:
        def __init__(self, name, on):
            self.name, self.on = name, on

        def enabled(self, s):
            return self.on

        async def run(self, rcx):
            ran.append(self.name)

    loop = RecoveryLoop(
        fake_conductor(), [S("a", True), S("b", False), S("c", True)]
    )
    await loop.run(make_rcx())
    assert ran == ["a", "c"]


def test_default_stage_order_is_fixed(fake_conductor):
    assert [s.name for s in default_stages(fake_conductor())] == [
        "recovery.retry",
        "recovery.variants",
        "recovery.weak_evidence",
        "recovery.semantic_reuse",
        "recovery.llm_rewrite",
    ]


def test_describe_budgets_reads_constants():
    rows = {r["stage"]: r for r in describe_budgets()}
    assert rows["recovery.retry"]["max_items"] == 3
    assert (
        rows["recovery.variants"]["max_gaps"] == 3
        and rows["recovery.variants"]["max_variants"] == 2
    )
    assert rows["recovery.weak_evidence"]["max_similarity"] == 0.65
    assert rows["recovery.semantic_reuse"]["max_gaps"] == 5
    assert rows["recovery.llm_rewrite"]["total_timeout_s"] == 10.0


def test_gaps_filters_by_reason_and_dedups_text(
    fake_conductor_with_gaps, make_rcx
):
    loop = RecoveryLoop(
        fake_conductor_with_gaps(
            [("甲", "no_evidence"), ("乙", "retrieval_error"), ("甲", "no_evidence")]
        ),
        [],
    )
    assert [g.sub_query for g in loop.gaps("no_evidence")] == ["甲"]
    assert [
        g.reason for g in loop.gaps(("no_evidence", "weak_evidence"))
    ] == ["no_evidence"]
