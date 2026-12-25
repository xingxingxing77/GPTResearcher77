"""plan/63：P1 补查选择与开关单测。"""

from __future__ import annotations

from types import SimpleNamespace

from gpt_researcher.config.variables.default import DEFAULT_CONFIG
from gpt_researcher.stages.research_conductor import _plan_retry_sub_queries


def state(zero_reason: str, attempts: int = 1) -> SimpleNamespace:
    return SimpleNamespace(zero_reason=zero_reason, attempts=attempts)


def test_only_retrieval_error_is_retried() -> None:
    sub_queries = ["a", "b", "c"]
    states = {
        "a": state("retrieval_error"),
        "b": state("no_evidence"),
        "c": state("unknown"),
    }
    assert _plan_retry_sub_queries(sub_queries, states) == [(0, "a")]


def test_attempt_limit_and_task_cap() -> None:
    sub_queries = ["a", "b", "c", "d", "e"]
    states = {
        "a": state("retrieval_error", attempts=2),  # 已补过，不再补
        "b": state("retrieval_error"),
        "c": state("retrieval_error"),
        "d": state("retrieval_error"),
        "e": state("retrieval_error"),
    }
    assert _plan_retry_sub_queries(sub_queries, states, max_retries=3) == [
        (1, "b"),
        (2, "c"),
        (3, "d"),
    ]


def test_missing_state_is_skipped() -> None:
    assert _plan_retry_sub_queries(["a", "b"], {"a": state("retrieval_error")}) == [
        (0, "a")
    ]


def test_retry_default_on() -> None:
    """验收有效即默认开启；开关只作回滚。"""
    assert DEFAULT_CONFIG["WORKING_MEMORY_RETRY"] is True
