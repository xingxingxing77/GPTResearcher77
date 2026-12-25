"""plan/94：跨轮研究会话复用的纯函数（匹配、冲突、复用来源构造与过期判断）。

输入只有用户查询、上一轮任务记忆/证据文本和本轮检索结果；不含年份、实体、
指标或题型词表，不调用模型。
"""

from __future__ import annotations

import hashlib
import re
from datetime import datetime
from typing import Any, Iterable

from .context_model import Origin, SourceDocument

SESSION_REUSE_MIN_OVERLAP = 2
SESSION_REUSE_MAX_CANDIDATES = 3
SESSION_REUSE_TEXT_CHARS = 1200
SESSION_REUSE_MAX_EVIDENCE = 20
SESSION_REUSE_MAX_AGE_DAYS = 30

_REUSE_TITLE_PREFIX_RE = re.compile(r"^\s*\[复用[^\]]*\]\s*")


def match_tokens(text: str) -> set[str]:
    """通用切词：英文数字按词，中文按相邻两字（单字段落保留单字）。"""
    lowered = (text or "").lower()
    tokens = set(re.findall(r"[a-z0-9]+", lowered))
    for segment in re.findall(r"[\u4e00-\u9fff]+", lowered):
        if len(segment) == 1:
            tokens.add(segment)
        for index in range(len(segment) - 1):
            tokens.add(segment[index : index + 2])
    return tokens


def _normalize_url(url: Any) -> str:
    return str(url or "").strip().rstrip("/").lower()


def _normalize_title(title: Any) -> str:
    text = _REUSE_TITLE_PREFIX_RE.sub("", str(title or ""))
    return re.sub(r"\s+", "", text).lower()


def _content_fingerprint(text: Any) -> str:
    normalized = re.sub(r"\s+", "", str(text or ""))
    return hashlib.md5(normalized.encode("utf-8")).hexdigest()


def reuse_source_key(item: dict) -> tuple[str, str]:
    """同一来源的身份：归一化链接 + 内容指纹（plan/100）。"""
    return (
        _normalize_url(item.get("url")),
        _content_fingerprint(item.get("text") or item.get("excerpt") or ""),
    )


def select_reuse_candidates(
    sub_queries: Iterable[str],
    reuse_evidence: Iterable[dict],
    previous_sub_queries: Iterable[dict] | None = None,
) -> list[dict]:
    """跨子查询统一匹配上一轮证据；返回与子查询等长的分配结果。

    先按既有词面重合规则为每个子查询算候选，再汇总所有候选的唯一来源（归一化
    链接 + 内容指纹），按跨子查询最高重合分取前 SESSION_REUSE_MAX_CANDIDATES 份
    （同分按上一轮顺序）；每个子查询只保留属于这些来源的候选，因唯一来源上限
    落选的子查询返回空候选以回退正常检索。
    """
    queries = [str(query or "") for query in (sub_queries or [])]
    evidence = [item for item in (reuse_evidence or []) if isinstance(item, dict)]
    linked: dict[int, list[str]] = {}
    for entry in previous_sub_queries or []:
        if not isinstance(entry, dict):
            continue
        text = str(entry.get("text") or "")
        for ref in entry.get("evidence_refs") or []:
            if isinstance(ref, int):
                linked.setdefault(ref, []).append(text)

    corpus: list[tuple[dict, set[str]]] = []
    canonical_items: dict[tuple[str, str], dict] = {}
    for item in evidence:
        citation_id = item.get("citation_id")
        pieces = [
            str(item.get("title") or ""),
            str(item.get("text") or item.get("excerpt") or ""),
        ]
        if isinstance(citation_id, int):
            pieces.extend(linked.get(citation_id, []))
        corpus.append((item, match_tokens(" ".join(pieces))))
        canonical_items.setdefault(reuse_source_key(item), item)

    per_query_candidates: list[list[tuple[int, int, dict]]] = []
    unique_scores: dict[tuple[str, str], tuple[int, int]] = {}
    for query in queries:
        query_tokens = match_tokens(query)
        scored: list[tuple[int, int, dict]] = []
        if query_tokens:
            for position, (item, tokens) in enumerate(corpus):
                score = len(tokens & query_tokens)
                if score > 0:
                    scored.append((score, position, item))
        if not scored:
            per_query_candidates.append([])
            continue
        scored.sort(key=lambda row: (-row[0], row[1]))
        top_score = scored[0][0]
        if top_score < SESSION_REUSE_MIN_OVERLAP:
            per_query_candidates.append([])
            continue
        threshold = max(SESSION_REUSE_MIN_OVERLAP, top_score // 2)
        chosen: list[tuple[int, int, dict]] = []
        for score, position, item in scored:
            if score < threshold or len(chosen) >= SESSION_REUSE_MAX_CANDIDATES:
                break
            chosen.append((score, position, item))
        per_query_candidates.append(chosen)
        for score, position, item in chosen:
            key = reuse_source_key(item)
            current = unique_scores.get(key)
            if current is None:
                unique_scores[key] = (score, position)
            else:
                unique_scores[key] = (max(current[0], score), min(current[1], position))

    ranked_keys = sorted(
        unique_scores, key=lambda key: (-unique_scores[key][0], unique_scores[key][1])
    )
    selected_keys = set(ranked_keys[:SESSION_REUSE_MAX_CANDIDATES])

    results: list[dict] = []
    for index, query in enumerate(queries):
        chosen: list[dict] = []
        seen_keys: set[tuple[str, str]] = set()
        for score, _position, item in per_query_candidates[index]:
            key = reuse_source_key(item)
            if key not in selected_keys or key in seen_keys:
                continue
            seen_keys.add(key)
            canonical = canonical_items.get(key, item)
            chosen.append({**canonical, "overlap": score})
        results.append({"query_index": index, "query": query, "candidates": chosen})
    return results


def find_conflict(evidence_item: dict, new_documents: Iterable[SourceDocument]) -> dict | None:
    """本轮新检索来源是否与某条上一轮证据冲突；冲突时返回新来源信息。"""
    old_url = _normalize_url(evidence_item.get("url"))
    old_title = _normalize_title(evidence_item.get("title"))
    old_fp = _content_fingerprint(evidence_item.get("text") or evidence_item.get("excerpt") or "")
    for doc in new_documents or []:
        if getattr(doc, "origin", None) == Origin.PREFETCHED:
            continue
        new_url = _normalize_url(getattr(doc, "url", ""))
        new_title = _normalize_title(getattr(doc, "title", ""))
        new_content = getattr(doc, "content", "")
        if old_url and new_url and old_url == new_url:
            return {
                "reason": "same_url",
                "new_url": str(getattr(doc, "url", "") or ""),
                "new_title": str(getattr(doc, "title", "") or ""),
                "new_content_hash": _content_fingerprint(new_content),
            }
        if old_title and new_title and old_title == new_title:
            new_fp = _content_fingerprint(new_content)
            if new_fp != old_fp:
                return {
                    "reason": "same_title_content_changed",
                    "new_url": str(getattr(doc, "url", "") or ""),
                    "new_title": str(getattr(doc, "title", "") or ""),
                    "new_content_hash": new_fp,
                }
    return None


def _parse_datetime(value: Any) -> datetime | None:
    text = str(value or "").strip()
    if not text:
        return None
    try:
        parsed = datetime.fromisoformat(text.replace("Z", "+00:00"))
    except Exception:
        return None
    if parsed.tzinfo is not None:
        parsed = parsed.replace(tzinfo=None)
    return parsed


def saved_at_age_days(saved_at: Any, now: datetime | None = None) -> float | None:
    parsed = _parse_datetime(saved_at)
    if parsed is None:
        return None
    current = now or datetime.now()
    return (current - parsed).total_seconds() / 86400.0


def is_session_reuse_expired(
    saved_at: Any,
    max_age_days: int = SESSION_REUSE_MAX_AGE_DAYS,
    now: datetime | None = None,
) -> bool:
    age = saved_at_age_days(saved_at, now=now)
    if age is None:
        return False
    return age > max_age_days


def build_reused_source(
    evidence_item: dict,
    source_research_id: str = "",
    source_saved_at: str = "",
) -> SourceDocument | None:
    """把上一轮证据构造成带来源/日期标注的预取来源。"""
    url = str(evidence_item.get("url") or "").strip()
    title = str(evidence_item.get("title") or "").strip()
    text = str(evidence_item.get("text") or evidence_item.get("excerpt") or "").strip()
    if not url and not title and not text:
        return None
    fetched_raw = str(evidence_item.get("fetched_at") or source_saved_at or "").strip()
    date_part = fetched_raw[:10] if fetched_raw else ""
    marker = f"[复用 · 上一轮 {date_part}]".strip() if date_part else "[复用 · 上一轮]"
    display_title = f"{marker} {title}".strip() if title else marker
    provenance = (
        f"（复用自上一轮研究 {source_research_id or '未知'}，抓取日期 {date_part or '未知'}；来源：{url}）"
    )
    content = f"{provenance}\n{text}".strip()
    fetched_dt = _parse_datetime(fetched_raw) or datetime.now()
    return SourceDocument(
        url=url,
        title=display_title,
        content=content,
        origin=Origin.PREFETCHED,
        fetched_at=fetched_dt,
    )
