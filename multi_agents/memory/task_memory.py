"""plan/99：多智能体图的任务记忆快照汇总。

输入只有图内各 GPTResearcher 实例通过 ``export_task_memory`` 导出的快照字典；
本模块只做纯数据合并（去重、重排引用编号、沿用现有上限），不读取账本、
不调用模型、不修改入参。输出字段与 ``ResearchContext.export_task_memory``
保持一致，供后端 ``task_memory_store`` 保存以及报告后追问、跨轮复用读取。
"""

from __future__ import annotations

import hashlib
import json
import re
from datetime import datetime
from typing import Any, Iterable

from gpt_researcher.context.research_context import (
    TASK_MEMORY_VERSION,
    _TASK_MEMORY_EXCERPT_CHARS,
    _TASK_MEMORY_MAX_ABSENCES,
    _TASK_MEMORY_MAX_BYTES,
    _TASK_MEMORY_MAX_EVIDENCE,
    _TASK_MEMORY_MAX_FACETS,
    _TASK_MEMORY_MAX_LEARNINGS,
    _TASK_MEMORY_MAX_OPEN_QUESTIONS,
    _TASK_MEMORY_MAX_SLOTS_PER_FACET,
    _TASK_MEMORY_QUOTE_CHARS,
    _TASK_MEMORY_TEXT_CHARS,
    _TASK_MEMORY_TITLE_CHARS,
    _TASK_MEMORY_URL_CHARS,
    _snapshot_clip,
    _snapshot_excerpt,
)
from gpt_researcher.context.session_reuse import (
    SESSION_REUSE_MAX_EVIDENCE,
    SESSION_REUSE_TEXT_CHARS,
)


def _normalize_url(url: Any) -> str:
    return str(url or "").strip().rstrip("/").lower()


def _content_fingerprint(text: Any) -> str:
    normalized = re.sub(r"\s+", "", str(text or ""))
    return hashlib.md5(normalized.encode("utf-8")).hexdigest()


def _evidence_key(item: dict[str, Any]) -> tuple[str, str]:
    """证据去重键：链接 + 内容指纹（摘句为空时退回标题）。"""
    text = item.get("excerpt")
    if not str(text or "").strip():
        text = item.get("title")
    return (_normalize_url(item.get("url")), _content_fingerprint(text))


def _reuse_key(item: dict[str, Any]) -> tuple[str, str]:
    text = item.get("text")
    if not str(text or "").strip():
        text = item.get("excerpt")
    return (_normalize_url(item.get("url")), _content_fingerprint(text))


def _as_int(value: Any) -> int | None:
    return value if isinstance(value, int) and not isinstance(value, bool) else None


def _copy_evidence(
    item: dict[str, Any],
    new_id: int,
    query_id_map: dict[int, int],
) -> dict[str, Any]:
    first_query_id = item.get("first_query_id")
    mapped_first = (
        query_id_map.get(first_query_id, first_query_id)
        if _as_int(first_query_id) is not None
        else first_query_id
    )
    query_ids: list[Any] = []
    for raw in item.get("query_ids") or []:
        mapped = query_id_map.get(raw, raw) if _as_int(raw) is not None else raw
        if mapped not in query_ids:
            query_ids.append(mapped)
    return {
        "citation_id": new_id,
        "title": _snapshot_clip(item.get("title"), _TASK_MEMORY_TITLE_CHARS),
        "url": _snapshot_clip(item.get("url"), _TASK_MEMORY_URL_CHARS),
        "excerpt": _snapshot_excerpt(
            str(item.get("excerpt") or ""), _TASK_MEMORY_EXCERPT_CHARS
        ),
        "fetched_at": str(item.get("fetched_at") or ""),
        "first_query_id": mapped_first,
        "query_ids": query_ids,
    }


def _copy_facet(facet: dict[str, Any], facet_id: int) -> tuple[dict[str, Any], bool]:
    truncated = False
    raw_slots = facet.get("slots") or []
    if len(raw_slots) > _TASK_MEMORY_MAX_SLOTS_PER_FACET:
        truncated = True
    slots: list[dict[str, Any]] = []
    for slot in raw_slots[:_TASK_MEMORY_MAX_SLOTS_PER_FACET]:
        if not isinstance(slot, dict):
            continue
        slots.append(
            {
                "label": _snapshot_clip(slot.get("label"), _TASK_MEMORY_TEXT_CHARS),
                "state": str(slot.get("state") or ""),
                "kind": str(slot.get("kind") or ""),
                "quote": _snapshot_clip(slot.get("quote"), _TASK_MEMORY_QUOTE_CHARS),
            }
        )
    raw_absences = facet.get("report_absences") or []
    if len(raw_absences) > _TASK_MEMORY_MAX_ABSENCES:
        truncated = True
    absences: list[dict[str, Any]] = []
    for entry in raw_absences[:_TASK_MEMORY_MAX_ABSENCES]:
        if not isinstance(entry, dict):
            continue
        absences.append(
            {
                "item": _snapshot_clip(entry.get("item"), _TASK_MEMORY_TEXT_CHARS),
                "quote": _snapshot_clip(entry.get("quote"), _TASK_MEMORY_QUOTE_CHARS),
            }
        )
    copied = {
        "facet_id": facet_id,
        "text": _snapshot_clip(facet.get("text"), _TASK_MEMORY_TEXT_CHARS),
        "plan_status": str(facet.get("plan_status") or ""),
        "evidence_status": str(facet.get("evidence_status") or ""),
        "answer_status": str(facet.get("answer_status") or ""),
        "answer_quote": _snapshot_clip(
            facet.get("answer_quote"), _TASK_MEMORY_QUOTE_CHARS
        ),
        "slots": slots,
        "report_absences": absences,
        "uncovered_segments": [
            _snapshot_clip(segment, _TASK_MEMORY_TEXT_CHARS)
            for segment in (facet.get("uncovered_segments") or [])
        ],
    }
    return copied, truncated


def _merge_reuse_meta(
    metas: list[tuple[dict[str, Any], dict[int, int | None]]],
) -> dict[str, Any] | None:
    if not metas:
        return None
    enabled = any(bool(meta.get("enabled")) for meta, _ in metas)
    primary = next((meta for meta, _ in metas if meta.get("enabled")), metas[0][0])
    reused: list[dict[str, Any]] = []
    conflicts: list[dict[str, Any]] = []
    for meta, citation_map in metas:
        for record in meta.get("reused") or []:
            if not isinstance(record, dict):
                continue
            copied = dict(record)
            old_new = _as_int(copied.get("new_citation_id"))
            if old_new is not None:
                mapped = citation_map.get(old_new)
                if mapped is not None:
                    copied["new_citation_id"] = mapped
            reused.append(copied)
        for conflict in meta.get("conflicts") or []:
            if isinstance(conflict, dict):
                conflicts.append(dict(conflict))
    return {
        "enabled": enabled,
        "source_research_id": str(primary.get("source_research_id") or ""),
        "source_saved_at": str(primary.get("source_saved_at") or ""),
        "skipped_reason": "" if enabled else str(primary.get("skipped_reason") or ""),
        "reused": reused,
        "skipped_retrieval_count": sum(
            int(meta.get("skipped_retrieval_count") or 0) for meta, _ in metas
        ),
        "unmatched_subqueries": sum(
            int(meta.get("unmatched_subqueries") or 0) for meta, _ in metas
        ),
        "conflicts": conflicts,
    }


def merge_task_memory_snapshots(
    snapshots: Iterable[dict[str, Any]] | None,
    *,
    research_id: str = "",
    session_id: str | None = None,
    parent_research_id: str | None = None,
    query: str = "",
    role: str = "",
    saved_at: str | None = None,
) -> dict[str, Any]:
    """把初始研究与各章节研究的快照合并为一份现有格式快照。"""
    items = [snap for snap in (snapshots or []) if isinstance(snap, dict)]
    truncated = any(bool(snap.get("truncated")) for snap in items)

    merged_evidence: list[dict[str, Any]] = []
    merged_reuse_evidence: list[dict[str, Any]] = []
    merged_facets: list[dict[str, Any]] = []
    merged_sub_queries: list[dict[str, Any]] = []
    merged_learnings: list[dict[str, Any]] = []
    merged_open_questions: list[str] = []

    seen_evidence: dict[tuple[str, str], int] = {}
    seen_reuse: set[tuple[str, str]] = set()
    reuse_meta_inputs: list[tuple[dict[str, Any], dict[int, int | None]]] = []
    next_query_id = 1
    next_facet_id = 1

    for snap in items:
        query_id_map: dict[int, int] = {}
        for sub in snap.get("sub_queries") or []:
            if not isinstance(sub, dict):
                continue
            old_qid = _as_int(sub.get("query_id"))
            if old_qid is not None and old_qid not in query_id_map:
                query_id_map[old_qid] = next_query_id
                next_query_id += 1

        citation_map: dict[int, int | None] = {}
        for item in snap.get("evidence") or []:
            if not isinstance(item, dict):
                continue
            old_id = _as_int(item.get("citation_id"))
            raw_excerpt = str(item.get("excerpt") or "")
            if len(re.sub(r"\s+", " ", raw_excerpt).strip()) > _TASK_MEMORY_EXCERPT_CHARS:
                truncated = True
            key = _evidence_key(item)
            existing = seen_evidence.get(key)
            if existing is not None:
                new_id: int | None = existing
            elif len(merged_evidence) >= _TASK_MEMORY_MAX_EVIDENCE:
                truncated = True
                new_id = None
            else:
                new_id = len(merged_evidence) + 1
                seen_evidence[key] = new_id
                merged_evidence.append(_copy_evidence(item, new_id, query_id_map))
            if old_id is not None:
                citation_map[old_id] = new_id

        for item in snap.get("reuse_evidence") or []:
            if not isinstance(item, dict):
                continue
            old_id = _as_int(item.get("citation_id"))
            if old_id is not None:
                new_id = citation_map.get(old_id)
                if new_id is None:
                    continue
            else:
                new_id = old_id
            raw_text = str(item.get("text") or "")
            if len(re.sub(r"\s+", " ", raw_text).strip()) > SESSION_REUSE_TEXT_CHARS:
                truncated = True
            text = _snapshot_excerpt(raw_text, SESSION_REUSE_TEXT_CHARS)
            if not text:
                continue
            key = _reuse_key({**item, "text": text})
            if key in seen_reuse:
                continue
            if len(merged_reuse_evidence) >= SESSION_REUSE_MAX_EVIDENCE:
                truncated = True
                continue
            seen_reuse.add(key)
            copied_reuse: dict[str, Any] = {
                "citation_id": new_id if new_id is not None else old_id,
                "title": _snapshot_clip(item.get("title"), _TASK_MEMORY_TITLE_CHARS),
                "url": _snapshot_clip(item.get("url"), _TASK_MEMORY_URL_CHARS),
                "text": text,
                "fetched_at": str(item.get("fetched_at") or ""),
            }
            if item.get("source_research_id"):
                copied_reuse["source_research_id"] = str(item["source_research_id"])
            merged_reuse_evidence.append(copied_reuse)

        for sub in snap.get("sub_queries") or []:
            if not isinstance(sub, dict):
                continue
            old_qid = _as_int(sub.get("query_id"))
            refs: list[int] = []
            for raw_ref in sub.get("evidence_refs") or []:
                ref = _as_int(raw_ref)
                if ref is None:
                    continue
                mapped = citation_map.get(ref)
                if mapped is not None and mapped not in refs:
                    refs.append(mapped)
            merged_sub_queries.append(
                {
                    "query_id": query_id_map.get(old_qid, old_qid)
                    if old_qid is not None
                    else old_qid,
                    "text": _snapshot_clip(sub.get("text"), _TASK_MEMORY_TEXT_CHARS),
                    "status": str(sub.get("status") or ""),
                    "zero_reason": str(sub.get("zero_reason") or ""),
                    "recovered_by": str(sub.get("recovered_by") or ""),
                    "evidence_refs": refs,
                }
            )

        for facet in snap.get("facets") or []:
            if not isinstance(facet, dict):
                continue
            if len(merged_facets) >= _TASK_MEMORY_MAX_FACETS:
                truncated = True
                continue
            copied_facet, facet_truncated = _copy_facet(facet, next_facet_id)
            next_facet_id += 1
            if facet_truncated:
                truncated = True
            merged_facets.append(copied_facet)

        for learning in snap.get("learnings") or []:
            if not isinstance(learning, dict):
                continue
            if len(merged_learnings) >= _TASK_MEMORY_MAX_LEARNINGS:
                truncated = True
                continue
            merged_learnings.append(
                {
                    "text": _snapshot_clip(learning.get("text"), _TASK_MEMORY_TEXT_CHARS),
                    "citation_url": _snapshot_clip(
                        learning.get("citation_url"), _TASK_MEMORY_URL_CHARS
                    ),
                }
            )

        for question in snap.get("open_questions") or []:
            if len(merged_open_questions) >= _TASK_MEMORY_MAX_OPEN_QUESTIONS:
                truncated = True
                continue
            merged_open_questions.append(
                _snapshot_clip(question, _TASK_MEMORY_TEXT_CHARS)
            )

        meta = snap.get("reuse")
        if isinstance(meta, dict):
            reuse_meta_inputs.append((meta, citation_map))

    def _first_meta(key: str) -> dict[str, Any] | None:
        for snap in items:
            value = snap.get(key)
            if isinstance(value, dict):
                return dict(value)
        return None

    resolved_query = str(query or "")
    if not resolved_query:
        resolved_query = next(
            (str(snap.get("query") or "") for snap in items if snap.get("query")), ""
        )
    resolved_role = str(role or "")
    if not resolved_role:
        resolved_role = next(
            (str(snap.get("role") or "") for snap in items if snap.get("role")), ""
        )
    resolved_session = str(session_id or research_id or "")
    snapshot: dict[str, Any] = {
        "version": TASK_MEMORY_VERSION,
        "research_id": str(research_id or ""),
        "session_id": resolved_session,
        "parent_research_id": str(parent_research_id or ""),
        "saved_at": saved_at or datetime.now().isoformat(timespec="seconds"),
        "query": resolved_query,
        "role": resolved_role,
        "facets": merged_facets,
        "evidence": merged_evidence,
        "reuse_evidence": merged_reuse_evidence,
        "reuse": _merge_reuse_meta(reuse_meta_inputs),
        "semantic_reuse": _first_meta("semantic_reuse"),
        "weak_evidence": _first_meta("weak_evidence"),
        "llm_rewrite": _first_meta("llm_rewrite"),
        "sub_queries": merged_sub_queries,
        "open_questions": merged_open_questions,
        "learnings": merged_learnings,
        "truncated": truncated,
    }

    def _size(value: dict[str, Any]) -> int:
        return len(json.dumps(value, ensure_ascii=False).encode("utf-8"))

    while _size(snapshot) > _TASK_MEMORY_MAX_BYTES:
        truncated = True
        if snapshot["evidence"]:
            snapshot["evidence"].pop()
        elif snapshot["learnings"]:
            snapshot["learnings"].pop()
        elif snapshot["open_questions"]:
            snapshot["open_questions"].pop()
        elif snapshot["reuse_evidence"]:
            snapshot["reuse_evidence"].pop()
        elif snapshot["facets"]:
            snapshot["facets"].pop()
        elif snapshot["sub_queries"]:
            snapshot["sub_queries"].pop()
        else:
            break
    snapshot["truncated"] = truncated
    return snapshot
