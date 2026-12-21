"""计划 117：答案缺口闭环（分类、补查、补写与交付规则）。"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

_CLOSURE_MAX_RESEARCH_FACETS = 3
_CLOSURE_RESEARCH_TIMEOUT_S = 60
_CLOSURE_INSTRUCTION = (
    "上一稿没有回答原问题里的以下必需方面：\n"
    "{facets}\n\n"
    "请写一份完整的新报告：补上这些方面，并保留上一稿已经回答的内容。"
    "每个方面只能依据资料作答；资料确实没有提到的，在该处直接写明“资料未提及”，"
    "不要推测，也不要用别的内容顶替。"
)

KIND_REWRITE_ONLY = "rewrite_only"
KIND_RESEARCH_THEN_REWRITE = "research_then_rewrite"
KIND_SKIP = "skip"

_RESEARCH_REASONS = {"retrieval_error", "processing_error", "unknown"}


@dataclass
class ClosureDecision:
    triggered: bool
    reason: str
    kinds: dict[str, list[int]] = field(default_factory=dict)
    capped_facet_ids: list[int] = field(default_factory=list)


def plan_closure(ctx: Any, *, report: str, enabled: bool) -> ClosureDecision:
    """按账本状态把漏答方面分成三类；纯函数，不调模型、不检索。"""
    if not enabled:
        return ClosureDecision(False, "off", {KIND_REWRITE_ONLY: [], KIND_RESEARCH_THEN_REWRITE: [], KIND_SKIP: []})

    state = ctx.state
    if getattr(state, "answer_coverage_source", "off") != "llm" or not getattr(
        state, "answer_coverage_measured", False
    ):
        return ClosureDecision(False, "not_measured", {KIND_REWRITE_ONLY: [], KIND_RESEARCH_THEN_REWRITE: [], KIND_SKIP: []})

    from .writer import _is_generation_failure_notice, _no_source_refusal

    query = str(getattr(state, "core_query", "") or "")
    body = str(report or "").strip()
    if (
        not body
        or body == _no_source_refusal(query).strip()
        or _is_generation_failure_notice(body)
    ):
        return ClosureDecision(False, "refusal", {KIND_REWRITE_ONLY: [], KIND_RESEARCH_THEN_REWRITE: [], KIND_SKIP: []})

    facets = list(getattr(state, "facets", []) or [])
    missing = [facet for facet in facets if getattr(facet, "answer_status", "") == "missing"]
    kinds: dict[str, list[int]] = {
        KIND_REWRITE_ONLY: [],
        KIND_RESEARCH_THEN_REWRITE: [],
        KIND_SKIP: [],
    }
    if not missing:
        return ClosureDecision(False, "no_missing", kinds)

    research_pending: list[int] = []
    for facet in missing:
        fid = int(facet.facet_id)
        if getattr(facet, "evidence_status", "") == "covered":
            kinds[KIND_REWRITE_ONLY].append(fid)
            continue
        reasons = ctx.facet_zero_reasons(fid)
        if reasons & _RESEARCH_REASONS:
            research_pending.append(fid)
        else:
            kinds[KIND_SKIP].append(fid)

    capped: list[int] = []
    if len(research_pending) > _CLOSURE_MAX_RESEARCH_FACETS:
        capped = research_pending[_CLOSURE_MAX_RESEARCH_FACETS:]
        research_pending = research_pending[:_CLOSURE_MAX_RESEARCH_FACETS]
    kinds[KIND_RESEARCH_THEN_REWRITE] = research_pending
    kinds[KIND_SKIP].extend(capped)

    actionable = kinds[KIND_REWRITE_ONLY] or kinds[KIND_RESEARCH_THEN_REWRITE]
    reason = "too_many" if capped else ("ok" if actionable else "ok")
    return ClosureDecision(bool(actionable), reason, kinds, capped)
