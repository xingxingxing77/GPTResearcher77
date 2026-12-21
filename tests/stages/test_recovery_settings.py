"""计划 109 任务 1：工作记忆开关对象与账本按下标取状态的方法。"""

from __future__ import annotations

from types import SimpleNamespace

from gpt_researcher.context.research_context import ResearchContext
from gpt_researcher.stages.recovery import WorkingMemorySettings


def test_settings_defaults_match_legacy_getattr():
    s = WorkingMemorySettings.from_cfg(SimpleNamespace())
    assert (s.ledger, s.retry, s.answer_coverage, s.declaration_gate) == (
        False,
        False,
        False,
        False,
    )
    assert (s.query_variants, s.plan_coverage, s.semantic, s.weak_evidence, s.llm_rewrite) == (
        True,
    ) * 5


def test_settings_read_every_key():
    cfg = SimpleNamespace(
        working_memory_ledger=True,
        working_memory_retry=True,
        working_memory_declaration_gate=True,
    )
    s = WorkingMemorySettings.from_cfg(cfg)
    assert s.ledger and s.retry and s.declaration_gate


def test_sub_query_by_text_keeps_latest_status():
    rc = ResearchContext()
    rc.begin_sub_query("甲")
    rc.finish_sub_query("甲", "done", retriever_error_signal=True)
    assert rc.sub_query_by_text()["甲"].status == "done"
