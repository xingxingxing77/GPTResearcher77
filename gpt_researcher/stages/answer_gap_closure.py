"""计划 117：答案缺口闭环（分类、补查、补写与交付规则）。"""

from __future__ import annotations

import asyncio
import time
from dataclasses import dataclass, field
from typing import Any, Callable

from ..events import get_event_bus_for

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

    from .report_writer import _is_generation_failure_notice, _no_source_refusal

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
    reason = "too_many" if capped else "ok"
    return ClosureDecision(bool(actionable), reason, kinds, capped)


@dataclass
class ClosureOutcome:
    decision: ClosureDecision
    report: str
    delivered: str
    rewrite_targets: list[int] = field(default_factory=list)
    answered_before: int = 0
    answered_after: int = 0
    regressed_facet_ids: list[int] = field(default_factory=list)
    new_evidence_refs: list[int] = field(default_factory=list)
    searched: list[str] = field(default_factory=list)
    seconds: float = 0.0
    error: str = ""


async def close_answer_gaps(
    reporter: Any,
    report: str,
    *,
    regenerate: Callable[[str], Any],
    recheck: Callable[[str], Any],
    query_domains: list | None = None,
) -> ClosureOutcome:
    """plan/117：按分类补查、补写一稿并按已答方面数决定交付哪一稿。"""
    started = time.monotonic()
    researcher = getattr(reporter, "researcher", None)
    ctx = researcher.research_context
    cfg = getattr(researcher, "cfg", None)
    enabled = bool(getattr(cfg, "answer_gap_closure", False)) and getattr(
        researcher, "report_type", ""
    ) != "subtopic_report"
    decision = plan_closure(ctx, report=report, enabled=enabled)
    facets = list(getattr(ctx.state, "facets", []) or [])
    by_id = {facet.facet_id: facet for facet in facets}
    order = {facet.facet_id: index for index, facet in enumerate(facets)}
    answered_before = sum(1 for facet in facets if facet.answer_status == "answered")
    if not decision.triggered:
        return ClosureOutcome(
            decision=decision,
            report=report,
            delivered="first",
            rewrite_targets=[],
            answered_before=answered_before,
            answered_after=answered_before,
            seconds=round(time.monotonic() - started, 2),
        )

    snapshot = ctx.snapshot_answers()
    missing_count = sum(len(ids) for ids in decision.kinds.values())
    events = get_event_bus_for(researcher)
    parent = getattr(researcher, "parent_query", "") or ""
    events.progress(
        "closure",
        f"有 {missing_count} 个必需方面没答，正在补查并重写报告……",
    )
    rewrite_targets = list(decision.kinds.get(KIND_REWRITE_ONLY, []))
    searched: list[str] = []
    new_evidence_refs: set[int] = set()
    error = ""

    research_ids = list(decision.kinds.get(KIND_RESEARCH_THEN_REWRITE, []))
    if research_ids:
        texts = [by_id[fid].text for fid in research_ids if fid in by_id]
        searched = list(texts)
        before_ids = {
            getattr(ref, "citation_id", None) for ref in ctx.state.evidence
        }
        fragments: dict[str, str] = {}
        try:
            async with events.span("closure.research", parent=parent):
                conductor = getattr(researcher, "research_conductor", None)
                if conductor is None or not hasattr(conductor, "research_facet_texts"):
                    raise RuntimeError("research_conductor unavailable")
                fragments = await asyncio.wait_for(
                    conductor.research_facet_texts(texts, query_domains or []),
                    timeout=_CLOSURE_RESEARCH_TIMEOUT_S,
                )
        except Exception as exc:  # noqa: BLE001 —— 补查失败按没拿到证据处理
            error = type(exc).__name__
            fragments = {}
        for fid in research_ids:
            facet = by_id.get(fid)
            if facet is None:
                continue
            if facet.text not in facet.supplement_queries:
                facet.supplement_queries.append(facet.text)
        pieces = [str(value or "").strip() for value in fragments.values() if str(value or "").strip()]
        if pieces:
            current = researcher.context
            base = " ".join(current) if isinstance(current, list) else str(current or "")
            ctx.set_result((base + " " + " ".join(pieces)).strip())
        ctx.derive_facet_evidence()
        after_ids = {
            getattr(ref, "citation_id", None) for ref in ctx.state.evidence
        }
        new_evidence_refs = {
            int(cid) for cid in (after_ids - before_ids) if cid is not None
        }
        for fid in research_ids:
            facet = by_id.get(fid)
            if facet is None:
                continue
            if facet.evidence_status == "covered" or facet.evidence_refs:
                rewrite_targets.append(fid)
    rewrite_targets = sorted(set(rewrite_targets), key=lambda fid: order.get(fid, 9999))

    delivered = "first"
    final_report = report
    answered_after = answered_before
    regressed: list[int] = []
    if rewrite_targets:
        numbered = "\n".join(
            f"{index + 1}. {by_id[fid].text}"
            for index, fid in enumerate(rewrite_targets)
            if fid in by_id
        )
        instruction = _CLOSURE_INSTRUCTION.format(facets=numbered)
        second_report = ""
        try:
            async with events.span("closure.rewrite", parent=parent):
                second_report = await regenerate(instruction)
        except Exception as exc:  # noqa: BLE001 —— 不补写不阻断
            error = error or type(exc).__name__
            second_report = ""
        if isinstance(second_report, str) and second_report.strip():
            recheck_ok = False
            try:
                async with events.span("closure.recheck", parent=parent):
                    await recheck(second_report)
                recheck_ok = (
                    ctx.state.answer_coverage_source == "llm"
                    and bool(ctx.state.answer_coverage_measured)
                )
            except Exception as exc:  # noqa: BLE001
                error = error or type(exc).__name__
                recheck_ok = False
            if recheck_ok:
                answered_second = sum(
                    1 for facet in ctx.state.facets if facet.answer_status == "answered"
                )
                for item in snapshot.get("facets", []):
                    if item.get("answer_status") != "answered":
                        continue
                    fid = item.get("facet_id")
                    current = by_id.get(fid)
                    if current is not None and current.answer_status != "answered":
                        regressed.append(int(fid))
                if answered_second > answered_before:
                    delivered = "second"
                    final_report = second_report
                    answered_after = answered_second
                else:
                    ctx.restore_answers(snapshot)
            else:
                ctx.restore_answers(snapshot)
        else:
            ctx.restore_answers(snapshot)
    else:
        ctx.restore_answers(snapshot)

    seconds = round(time.monotonic() - started, 2)
    closure_meta = {
        "triggered": True,
        "reason": decision.reason,
        "kinds": {key: list(value) for key, value in decision.kinds.items()},
        "capped_facet_ids": list(decision.capped_facet_ids),
        "delivered": delivered,
        "rewrite_targets": list(rewrite_targets),
        "answered_before": answered_before,
        "answered_after": answered_after,
        "regressed_facet_ids": list(regressed),
        "new_evidence_refs": sorted(new_evidence_refs),
        "searched": list(searched),
        "seconds": seconds,
        "error": error,
    }
    ctx.record_closure_meta(closure_meta)
    return ClosureOutcome(
        decision=decision,
        report=final_report,
        delivered=delivered,
        rewrite_targets=list(rewrite_targets),
        answered_before=answered_before,
        answered_after=answered_after,
        regressed_facet_ids=list(regressed),
        new_evidence_refs=sorted(new_evidence_refs),
        searched=list(searched),
        seconds=seconds,
        error=error,
    )
