"""研究上下文账本（外部接缝）。

ResearchContext 是全项目唯一的上下文权威：
    写回：observe()（幂等保序、分配引用编号）、note_learning()、record_visit()
    装配：recall()（选择链）、recall_from_vectorstore()、similar_written_contents()
    筛选：trust_curate()（LLM 重排，fail-open）
    状态：state（结构化任务状态）

M1 起 context 文本为账本派生视图（行为等价桥，契约 C4）；
M3 起装配经选择链（Dedupe → Relevance），trust 在研究收尾整体执行一次。

契约（plan/11 §4）：C2 幂等保序；C3 citation_id 单调稳定；C5 状态只增；
C6 observe 永不抛；C14 链 fail-open；C15 装配条目带 citation_id。
"""

from __future__ import annotations

import asyncio
import json
import logging
import re
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any, Callable, Iterable

from .context_model import (
    Assembly,
    EvidenceRef,
    FacetStatus,
    Learning,
    Origin,
    Purpose,
    SourceDocument,
    SubQueryStatus,
    TaskState,
)
from .selectors.base import ScoredDocument, SelectionResult, format_context_items, run_chain
from .selectors.dedupe import DedupeSelector
from .selectors.relevance import DEFAULT_WEB_MAX_RESULTS, RelevanceSelector
from .selectors.trust import TrustSelector
from .session_reuse import SESSION_REUSE_MAX_EVIDENCE, SESSION_REUSE_TEXT_CHARS
from ..events import get_event_bus

logger = logging.getLogger("research")

# 报告末尾声明小节的标题（固定文案）。写报告与判分都按它定位这一小节。
DECLARATION_HEADING = "未覆盖/未完成方面"
ABSENCE_HEADING = "资料未提供"
CONFIRMATION_HEADING = "需要确认的信息"

# plan/87：报告引句进声明小节前的展示清洗。只去格式噪声，不改写文字。
_QUOTE_LINK_RE = re.compile(r"\[(\d+)\]\([^)]*\)")
_QUOTE_OTHER_LINK_RE = re.compile(r"\[[^\]]*\]\([^)]*\)")
_QUOTE_MARKUP_RE = re.compile(r"[*_`>#]+")
_QUOTE_EMPTY_PAREN_RE = re.compile(r"\(\s*[,;，；、]?\s*\)")
_QUOTE_DANGLING_RE = re.compile(r"([,;，；、])\s*([)）])")
_QUOTE_BARE_URL_RE = re.compile(r"https?://[^\s()（）<>\"'，。；;、]+")


def _snapshot_clean_quote(text: str) -> str:
    """2026-12-27：任务记忆快照里的引句去掉来源地址。

    报告原句里夹带的旧摘要地址、markdown 链接、裸 URL 都从快照引句剔除；
    账本里的原句保持原样（只读事实不改）。
    """
    cleaned = _clean_quote_for_display(text)
    cleaned = _QUOTE_BARE_URL_RE.sub("", cleaned)
    cleaned = re.sub(r"\s+", " ", cleaned).strip()
    cleaned = cleaned.replace("()", "").replace("（）", "")
    return cleaned.strip(" ,;，；、")


def _clean_quote_for_display(text: str) -> str:
    """plan/87：把报告原句里的 markdown 记号、引用网址、表格竖线和多余空白清掉。

    只做排版层面的通用处理，不改写、不概括、不删内容词；清洗结果为空时由调用方退回原句。
    """
    cleaned = _QUOTE_LINK_RE.sub(r"[\1]", text or "")
    cleaned = _QUOTE_OTHER_LINK_RE.sub("", cleaned)
    cleaned = _QUOTE_MARKUP_RE.sub("", cleaned)
    cleaned = cleaned.replace("|", " ")
    cleaned = re.sub(r"\s+", " ", cleaned).strip()
    cleaned = _QUOTE_EMPTY_PAREN_RE.sub("", cleaned)
    cleaned = _QUOTE_DANGLING_RE.sub(r"\2", cleaned)
    return cleaned.strip(" ,;，；、|")


def _join_display_quotes(quotes: list[str]) -> str:
    """plan/87：清洗后按“；”连接，整行只保留末尾一个句号。"""
    parts: list[str] = []
    for quote in quotes:
        text = _clean_quote_for_display(quote)
        if not text:
            text = str(quote or "").strip()
        text = text.rstrip("。.!！?？")
        if text:
            parts.append(text)
    return "；".join(parts) + "。" if parts else ""


def _drop_facet_duplicate_labels(facet_text: str, labels: list[str]) -> list[str]:
    """plan/89：括号列表里去掉与方面原文完全相同的标签（写法统一后比对）。"""
    try:
        from ..stages.report_writer import _normalize_quote_text as normalize
    except Exception:  # pragma: no cover —— 理论兜底，正常路径都从 writer 导入
        normalize = lambda value: re.sub(r"\s+", "", value or "")  # noqa: E731
    target = normalize(facet_text or "")
    return [label for label in labels if label and normalize(label) != target]


def _snapshot_clip(value: Any, limit: int) -> str:
    """plan/93：把快照里的文本字段裁到上限，不改写内容。"""
    text = str(value or "").strip()
    if len(text) <= limit:
        return text
    return text[: max(0, limit - 1)].rstrip() + "…"


def _snapshot_excerpt(content: str, limit: int) -> str:
    """plan/93：从来源正文压缩空白后取前 limit 个字符，不存整篇正文。"""
    text = re.sub(r"\s+", " ", content or "").strip()
    if len(text) <= limit:
        return text
    return text[: max(0, limit - 1)].rstrip() + "…"

# plan/70 修法一：声明小节的两种形态。
# False：只印数量，不逐条列方面文字，也不调模型；
# True：逐条列出（声明门关＝剪过括号的方面文字直列；门开＝剪括号＋逐条确认）。
# plan/71 第 5 步（2026-12-06）：方面源头修正后，默认改回逐条列出；
# 只印数量保留为回滚形态（改回 False 即可），不删除。
_DECLARATION_LIST_FACETS = True

# 只印数量形态的固定措辞；N＝本来会逐条印出的方面行数之和（plan/70 §2.1.2）。
_DECLARATION_COUNT_LINE = (
    "- 有 {n} 个方面未能覆盖或未能确认是否已回答"
    "（为避免列出您没有问到的内容，此处不逐条列出）"
)

# plan/91：资料未提供小节的展示上限（只影响报告文本，不动账本与判定）。
_ABSENCE_MAX_LABELS = 6
_ABSENCE_MAX_QUOTES = 2
_ABSENCE_MAX_LINES = 10
_ABSENCE_OVERFLOW_LABELS = "等共 {n} 项"
_ABSENCE_OVERFLOW_QUOTES = "等共 {n} 句"
_ABSENCE_OVERFLOW_LINES = "- 另有 {n} 个方面资料未提供（未展开）"

# plan/93：任务记忆快照的字段与上限（只影响导出，不改账本与判定）。
TASK_MEMORY_VERSION = 1
_TASK_MEMORY_MAX_EVIDENCE = 40
_TASK_MEMORY_EXCERPT_CHARS = 300
_TASK_MEMORY_MAX_FACETS = 30
_TASK_MEMORY_MAX_SLOTS_PER_FACET = 8
_TASK_MEMORY_MAX_ABSENCES = 12
_TASK_MEMORY_MAX_LEARNINGS = 20
_TASK_MEMORY_MAX_OPEN_QUESTIONS = 20
_TASK_MEMORY_MAX_BYTES = 64 * 1024
_TASK_MEMORY_TITLE_CHARS = 200
_TASK_MEMORY_URL_CHARS = 1000
_TASK_MEMORY_TEXT_CHARS = 500
_TASK_MEMORY_QUOTE_CHARS = 300

__all__ = [
    "ABSENCE_HEADING",
    "CONFIRMATION_HEADING",
    "DECLARATION_HEADING",
    "ContextDeps",
    "ResearchContext",
]


@dataclass
class ContextDeps:
    """装配所需的外部依赖（agent.py 一次性注入，账本不反向持有 researcher）。"""

    cfg: Any = None
    memory: Any = None                 # 提供 get_embeddings()
    prompt_family: Any = None
    kwargs: dict[str, Any] = field(default_factory=dict)
    role: str | None = None
    websocket: Any = None
    verbose: bool = False
    cost_callback: Callable[[float], None] | None = None
    # 检索 trace 汇（契约 C26）：签名 (event_name, payload dict)
    trace_sink: Callable[[str, dict], None] | None = None
    events: Any = None


class ResearchContext:
    """账本 + 装配器（接口见 plan/11 §3）。"""

    def __init__(
        self,
        *,
        core_query: str = "",
        role: str | None = None,
        constraints: list[str] | None = None,
        deps: ContextDeps | None = None,
    ) -> None:
        self._core_query = core_query
        self._deps = deps
        self._sources: list[SourceDocument] = []
        self._index: dict[tuple[str, str], SourceDocument] = {}
        self._next_citation_id: int = 1
        self._visited_urls: list[str] = []
        self._visited_set: set[str] = set()
        self._context_value: str | list[str] = []
        self._state = TaskState(
            core_query=core_query,
            role=role,
            constraints=list(constraints or []),
        )
        self._learning_keys: set[tuple[str, str]] = set()
        # plan/94：跨轮会话复用的记录（只读元数据；不影响现有账本字段语义）。
        self._reuse_meta: dict[str, Any] | None = None
        self._reused_provenance: dict[int, dict[str, Any]] = {}
        # plan/95：缺口语义复用记录。
        self._semantic_reuse_meta: dict[str, Any] | None = None
        # plan/97：弱证据检出与有界模型改写记录，以及任务内嵌入缓存。
        self._weak_evidence_meta: dict[str, Any] | None = None
        self._llm_rewrite_meta: dict[str, Any] | None = None
        self._embedding_cache: dict[str, list[float]] = {}
        self._trust: TrustSelector | None = None
        if deps is not None:
            self._trust = TrustSelector(
                llm_call=self._llm_call,
                prompt_family=deps.prompt_family,
                role=deps.role,
                cfg=deps.cfg,
                cost_callback=deps.cost_callback,
                verbose=deps.verbose,
                websocket=deps.websocket,
                events=deps.events,
            )

    async def _llm_call(self, **kwargs: Any) -> Any:
        """trust 用的 LLM 入口：走 ModelGateway（用途标签 context.trust_curate）。"""
        from ..tools.model_gateway import ModelGateway, ModelTier

        cfg = getattr(self._deps, "cfg", None) if self._deps is not None else None
        gateway = ModelGateway(cfg, events=None)
        messages = kwargs.pop("messages", None) or []
        outcome = await gateway.text(
            ModelTier.SMART,
            messages,
            purpose="context.trust_curate",
            **kwargs,
        )
        if outcome.ok:
            return outcome.text
        raise RuntimeError(
            f"未能从 {kwargs.get('llm_provider')} API 获取响应"
        )

    # ------------------------------------------------------------------ 写回

    def observe(
        self,
        sources: Iterable[SourceDocument | dict],
        *,
        origin: Origin | None = None,
    ) -> list[SourceDocument]:
        """来源入账：幂等、保序、分配 citation_id。永不抛（契约 C6）。

        Args:
            sources: SourceDocument 或来源 dict（键兼容 url/href/source、
                raw_content/content/body/Content、title/Title、source_type）。
            origin: dict 条目的默认来源类型；dict 内 source_type=="mcp" 优先。

        Returns:
            本次实际新增的 SourceDocument 列表（重复键不计入）。
        """
        added: list[SourceDocument] = []
        duplicates = 0
        for raw in sources:
            try:
                doc = self._normalize(raw, origin)
            except Exception as exc:  # 契约 C6：账本故障不得中断研究
                logger.warning("observe() 归一化失败，已跳过该条目：%r（%s）", raw, exc)
                continue
            if doc is None:
                continue
            key = doc.dedup_key()
            if key in self._index:
                duplicates += 1
                continue
            doc.citation_id = self._next_citation_id
            self._next_citation_id += 1
            self._sources.append(doc)
            self._index[key] = doc
            added.append(doc)
        self._trace("context.observe", {
            "added": len(added),
            "duplicates": duplicates,
            "total_sources": len(self._sources),
        })
        return added

    def observe_scoped(
        self,
        sources: Iterable[SourceDocument | dict],
        *,
        origin: Origin | None = None,
    ) -> list[SourceDocument]:
        """入账并返回本次可装配的条目：新增条目，或全部重复时返回账本中匹配的既有条目。

        语义对齐旧行为：同一批内容再次进入装配时仍可被压缩（旧实现对重复
        scraped_data 会重新压缩出相同文本），只是条目现在来自账本而非临时列表。
        """
        added = self.observe(sources, origin=origin)
        if added:
            return added
        scoped: list[SourceDocument] = []
        for raw in sources:
            try:
                doc = self._normalize(raw, origin)
            except Exception:
                continue
            if doc is None:
                continue
            existing = self._index.get(doc.dedup_key())
            if existing is not None and existing not in scoped:
                scoped.append(existing)
        return scoped

    def note_learning(self, learning: str, citation: str | None = None) -> bool:
        """深度研究要点入账（幂等）。返回是否真正新增。"""
        text = (learning or "").strip()
        if not text:
            return False
        key = (text, citation or "")
        if key in self._learning_keys:
            return False
        self._learning_keys.add(key)
        self._state.learnings.append(Learning(text=text, citation_url=citation or ""))
        return True

    def record_visit(self, urls: Iterable[str]) -> list[str]:
        """记录已访问 URL（保序去重）。返回本次新增的 URL。"""
        added: list[str] = []
        for url in urls:
            if not url or url in self._visited_set:
                continue
            self._visited_set.add(url)
            self._visited_urls.append(url)
            added.append(url)
        return added

    def record_sub_query(self, text: str, status: str = "pending") -> SubQueryStatus | None:
        """登记/更新子查询状态（按 text 幂等：重复登记只更新状态）。"""
        text = (text or "").strip()
        if not text:
            return None
        for entry in self._state.sub_queries:
            if entry.text == text:
                entry.status = status
                return entry
        entry = SubQueryStatus(query_id=len(self._state.sub_queries) + 1, text=text, status=status)
        self._state.sub_queries.append(entry)
        return entry

    def sub_query_by_text(self) -> dict[str, SubQueryStatus]:
        """按子查询文字取当前状态条目（同一文字保留列表里最新的状态）。"""
        by_text: dict[str, SubQueryStatus] = {}
        for entry in self._state.sub_queries:
            by_text[entry.text] = entry
        return by_text

    # ------------------------------------------------------------ 计划覆盖（plan/65）

    def set_facets(self, facets: Iterable[FacetStatus]) -> None:
        """写入原查询的必需方面账本。"""
        self._state.facets = list(facets)

    def record_plan_coverage_meta(
        self,
        *,
        source: str,
        measured: bool,
        seconds: float,
        error: str,
        backfill_reasons: list[str],
        dropped_facets: int,
        supplement_count: int,
    ) -> None:
        """plan/65 r2：记录覆盖检查的来源、耗时与兜底账（三态可读）。"""
        st = self._state
        st.plan_coverage_source = source
        st.plan_coverage_measured = measured
        st.plan_coverage_seconds = seconds
        st.plan_coverage_error = error
        st.backfill_reasons = list(backfill_reasons)
        st.backfill_count = sum(1 for r in backfill_reasons if r == "backfilled")
        st.dropped_facets = dropped_facets
        st.supplement_count = supplement_count

    def record_plan_source(self, source: str, reason: str = "") -> None:
        """plan/115：记录规划走的是合并调用还是两步流程及回退原因。"""
        self._state.plan_source = str(source or "")
        self._state.plan_source_reason = str(reason or "")

    def facet_zero_reasons(self, facet_id: int) -> set[str]:
        """plan/117：与方面关联的子查询（covered_by 与 supplement_queries）零证据原因并集。"""
        state = self._state
        facet = next((f for f in state.facets if f.facet_id == facet_id), None)
        if facet is None:
            return set()
        query_ids = set(facet.covered_by or [])
        texts = set(facet.supplement_queries or [])
        reasons: set[str] = set()
        for entry in state.sub_queries:
            if entry.query_id in query_ids or entry.text in texts:
                if entry.zero_reason:
                    reasons.add(str(entry.zero_reason))
        return reasons

    def snapshot_answers(self) -> dict:
        """plan/117：保存答案层结论与核对元数据，交付第一稿时原样恢复。"""
        st = self._state
        facets = [
            {
                "facet_id": f.facet_id,
                "answer_status": f.answer_status,
                "answer_quote": f.answer_quote,
                "answer_quote_raw": f.answer_quote_raw,
                "answer_verified_by": f.answer_verified_by,
                "facts_source": f.facts_source,
                "slots": [dict(slot) for slot in (f.slots or [])],
                "uncovered_segments": list(f.uncovered_segments or []),
                "report_absences": [dict(entry) for entry in (f.report_absences or [])],
            }
            for f in st.facets
        ]
        meta = {
            "answer_coverage_source": st.answer_coverage_source,
            "answer_coverage_measured": st.answer_coverage_measured,
            "answer_coverage_seconds": st.answer_coverage_seconds,
            "answer_coverage_error": st.answer_coverage_error,
            "answer_coverage_retry_attempted": st.answer_coverage_retry_attempted,
            "answer_coverage_retry_seconds": st.answer_coverage_retry_seconds,
            "answer_coverage_retry_error": st.answer_coverage_retry_error,
            "answer_coverage_retry_facets": st.answer_coverage_retry_facets,
            "answer_coverage_retry_accepted": st.answer_coverage_retry_accepted,
        }
        return {"facets": facets, "meta": meta}

    def restore_answers(self, snapshot: dict) -> None:
        """plan/117：把答案层字段与核对元数据恢复成快照中的第一稿状态。"""
        if not isinstance(snapshot, dict):
            return
        st = self._state
        meta = snapshot.get("meta") or {}
        for key, value in meta.items():
            setattr(st, str(key), value)
        by_id = {f.facet_id: f for f in st.facets}
        for item in snapshot.get("facets") or []:
            if not isinstance(item, dict):
                continue
            facet = by_id.get(item.get("facet_id"))
            if facet is None:
                continue
            facet.answer_status = str(item.get("answer_status") or "unknown")
            facet.answer_quote = str(item.get("answer_quote") or "")
            facet.answer_quote_raw = str(item.get("answer_quote_raw") or "")
            facet.answer_verified_by = str(item.get("answer_verified_by") or "")
            facet.facts_source = str(item.get("facts_source") or "")
            facet.slots = [dict(slot) for slot in (item.get("slots") or []) if isinstance(slot, dict)]
            facet.uncovered_segments = [
                str(seg) for seg in (item.get("uncovered_segments") or [])
            ]
            facet.report_absences = [
                dict(entry) for entry in (item.get("report_absences") or []) if isinstance(entry, dict)
            ]

    def record_closure_meta(self, meta: dict | None) -> None:
        """plan/117：写入答案缺口闭环记录。"""
        self._state.closure_meta = dict(meta) if isinstance(meta, dict) else None

    @property
    def plan_coverage(self) -> float | None:
        """已覆盖方面 / 全部方面。

        plan/65 r2：没有方面账本或覆盖检查未完成（未测量）时返回 None，
        不得把"未测量"报成 0%。
        """
        if not self._state.facets or not self._state.plan_coverage_measured:
            return None
        covered = sum(
            1
            for f in self._state.facets
            if f.covered_by or f.status == "supplemented"
        )
        return covered / len(self._state.facets)

    def derive_facet_evidence(self) -> None:
        """检索收尾后：把补充/覆盖查询的执行结果回填到方面账本（证据层）。

        计划层（status）与证据层（evidence_status）分开记账：
        计划覆盖不代表拿到了证据，检索失败要能在账本和报告里看出来。
        """
        st = self._state
        if not st.facets:
            return
        by_text = {q.text: q for q in st.sub_queries}
        supplemented_n = recovered = variant_tried = empty_n = 0
        for facet in st.facets:
            if facet.status == "supplemented":
                supplemented_n += 1
            refs: list[int] = []
            for qid in facet.covered_by:
                for q in st.sub_queries:
                    if q.query_id == qid:
                        refs.extend(q.evidence_refs)
            for text in facet.supplement_queries:
                entry = by_text.get(text)
                if entry is None:
                    continue
                refs.extend(entry.evidence_refs)
                if entry.attempts >= 2:
                    facet.variant_attempted = True
            facet.evidence_refs = sorted(set(refs))
            planned = bool(facet.covered_by) or facet.status == "supplemented"
            if planned:
                facet.evidence_status = "covered" if facet.evidence_refs else "missing"
            if facet.status == "supplemented":
                if facet.variant_attempted:
                    variant_tried += 1
                if facet.evidence_refs:
                    recovered += 1
                else:
                    empty_n += 1
        st.supplemented_facets = supplemented_n
        st.supplement_recovered_facets = recovered
        st.supplement_variant_attempted = variant_tried
        st.supplement_empty = empty_n

    # ------------------------------------------------------------ 答案覆盖（plan/69）

    def record_answer_coverage_meta(
        self, *, source: str, measured: bool, seconds: float, error: str,
        retry: dict | None = None,
    ) -> None:
        """plan/69：记录答案覆盖检查的来源、耗时与错误（四态：llm / fallback / skipped / off）。

        plan/82：retry 记录有界补齐是否发起、耗时、错误名、方面数和并入条数。
        """
        st = self._state
        st.answer_coverage_source = source
        st.answer_coverage_measured = measured
        st.answer_coverage_seconds = seconds
        st.answer_coverage_error = error
        retry = retry if isinstance(retry, dict) else {}
        st.answer_coverage_retry_attempted = bool(retry.get("attempted", False))
        st.answer_coverage_retry_seconds = float(retry.get("seconds", 0.0) or 0.0)
        st.answer_coverage_retry_error = str(retry.get("error", "") or "")
        st.answer_coverage_retry_facets = int(retry.get("facets", 0) or 0)
        st.answer_coverage_retry_accepted = int(retry.get("accepted", 0) or 0)

    def record_facet_answers(self, answers: Iterable[Any]) -> int:
        """plan/69：按方面顺序写入答案层结论。

        answers 每项为 (状态, 摘句) 二元组，或带 status/quote/raw/verified_by 的字典
        （plan/70 修法二：模型原样摘句留存，校验没过也存）。plan/80 的字典还可带
        slots；非法 slot 的方面由上游先聚合为 unknown。返回写入的方面数。
        """
        written = 0
        for facet, item in zip(self._state.facets, answers):
            uncovered: list[str] = []
            if isinstance(item, dict):
                status = item.get("status")
                quote = str(item.get("quote") or "")
                raw = str(item.get("raw") or "")
                verified = str(item.get("verified_by") or "")
                raw_slots = item.get("slots")
                slots = (
                    [dict(slot) for slot in raw_slots if isinstance(slot, dict)]
                    if isinstance(raw_slots, list)
                    else []
                )
                raw_uncovered = item.get("uncovered_segments")
                uncovered = (
                    [str(segment) for segment in raw_uncovered if str(segment).strip()]
                    if isinstance(raw_uncovered, list)
                    else []
                )
                raw_absences = item.get("report_absences")
                report_absences = (
                    [dict(entry) for entry in raw_absences if isinstance(entry, dict)]
                    if isinstance(raw_absences, list)
                    else []
                )
                slots_valid = bool(item.get("slots_valid", bool(slots)))
            else:
                status, quote = item
                quote = str(quote or "")
                raw = quote
                verified = "l1" if status == "answered" else ""
                slots = []
                slots_valid = False
                report_absences = []
            facet.answer_status = status if status in ("answered", "missing", "unknown") else "unknown"
            facet.answer_quote = quote if facet.answer_status == "answered" else ""
            facet.answer_quote_raw = raw
            facet.answer_verified_by = (
                verified if facet.answer_status == "answered" and verified else ""
            )
            facet.slots = slots
            facet.facts_source = "valid" if slots_valid and slots else "none"
            facet.report_absences = report_absences
            facet.uncovered_segments = uncovered
            written += 1
        return written

    @property
    def answer_coverage(self) -> float | None:
        """已答方面 / 全部方面。

        plan/69：没有方面账本或答案覆盖检查未完成（未核对）时返回 None，
        不得把"未核对"报成 0%。分母是全部方面；原句对不上、记 unknown 的方面
        计入分母、不计入分子。
        """
        if not self._state.facets or not self._state.answer_coverage_measured:
            return None
        return sum(1 for f in self._state.facets if f.answer_status == "answered") / len(
            self._state.facets
        )

    @property
    def fact_counts(self) -> dict | None:
        """plan/88：事实账本计数；核对未完成时返回 None（不把"未核对"报成 0）。

        只统计通过校验的信息位（facts_source=valid）；没有合法信息位的方面单列
        facets_without_facts，供声明的诚实兜底对账。
        """
        if not self._state.facets or not self._state.answer_coverage_measured:
            return None
        total = met = unmet = unknown = without = 0
        for facet in self._state.facets:
            if getattr(facet, "facts_source", "") != "valid":
                without += 1
                continue
            for slot in facet.slots:
                state = slot.get("state")
                if state not in ("met", "unmet", "unknown"):
                    continue
                total += 1
                met += int(state == "met")
                unmet += int(state == "unmet")
                unknown += int(state == "unknown")
        return {
            "total": total,
            "met": met,
            "unmet": unmet,
            "unknown": unknown,
            "facets_without_facts": without,
        }

    @property
    def fact_coverage(self) -> float | None:
        """plan/88：已答事实 / 全部事实；没有事实或核对未完成时返回 None。"""
        counts = self.fact_counts
        if not counts or not counts["total"]:
            return None
        return counts["met"] / counts["total"]

    def set_reuse_meta(self, meta: dict | None) -> None:
        """plan/94：记录本轮会话复用情况（来源、复用证据、跳过检索数、冲突）。"""
        self._reuse_meta = dict(meta) if isinstance(meta, dict) else None

    @property
    def reuse_meta(self) -> dict | None:
        return dict(self._reuse_meta) if isinstance(self._reuse_meta, dict) else None

    def mark_reused_source(
        self,
        citation_id: int,
        *,
        source_research_id: str,
        fetched_at: str,
        original_text: str,
    ) -> None:
        """plan/94：给一条复用来源登记来源研究、抓取日期与原始文本。"""
        try:
            key = int(citation_id)
        except Exception:
            return
        self._reused_provenance[key] = {
            "source_research_id": str(source_research_id or ""),
            "fetched_at": str(fetched_at or ""),
            "original_text": str(original_text or ""),
        }

    def has_reused_sources(self) -> bool:
        return bool(self._reused_provenance)

    def reused_provenance(self, citation_id: int) -> dict | None:
        item = self._reused_provenance.get(citation_id)
        return dict(item) if item else None

    def set_semantic_reuse_meta(self, meta: dict | None) -> None:
        """plan/95：记录本轮缺口语义复用情况（缺口、阈值、命中、耗时、失败原因）。"""
        self._semantic_reuse_meta = dict(meta) if isinstance(meta, dict) else None

    @property
    def semantic_reuse_meta(self) -> dict | None:
        return (
            dict(self._semantic_reuse_meta)
            if isinstance(self._semantic_reuse_meta, dict)
            else None
        )

    def set_weak_evidence_meta(self, meta: dict | None) -> None:
        """plan/97：记录本轮弱证据检出情况（阈值、检查数、检出、耗时、失败原因）。"""
        self._weak_evidence_meta = dict(meta) if isinstance(meta, dict) else None

    @property
    def weak_evidence_meta(self) -> dict | None:
        return (
            dict(self._weak_evidence_meta)
            if isinstance(self._weak_evidence_meta, dict)
            else None
        )

    def set_llm_rewrite_meta(self, meta: dict | None) -> None:
        """plan/97：记录有界模型改写情况（缺口、调用、查询、耗时、费用、失败原因）。"""
        self._llm_rewrite_meta = dict(meta) if isinstance(meta, dict) else None

    @property
    def llm_rewrite_meta(self) -> dict | None:
        return (
            dict(self._llm_rewrite_meta)
            if isinstance(self._llm_rewrite_meta, dict)
            else None
        )

    def pending_embedding_texts(self, texts: list[str]) -> list[str]:
        """plan/97：返回尚未缓存嵌入的文本（去重保序）。"""
        pending: list[str] = []
        seen: set[str] = set()
        for text in texts:
            key = str(text)
            if key in self._embedding_cache or key in seen:
                continue
            seen.add(key)
            pending.append(key)
        return pending

    async def embed_texts_cached(self, texts: list[str]) -> list[list[float]]:
        """plan/97：任务内按文本缓存嵌入；只对未缓存文本批量调用嵌入模型。"""
        pending = self.pending_embedding_texts(texts)
        if pending:
            vectors = await self.embed_texts(pending)
            for key, vector in zip(pending, vectors):
                self._embedding_cache[key] = vector
        return [self._embedding_cache[str(text)] for text in texts]

    async def embed_texts(self, texts: list[str]) -> list[list[float]]:
        """plan/95：调用配置的嵌入模型批量取向量（失败抛异常，由调用方放行）。"""
        if not texts:
            return []
        deps = self._deps
        memory = getattr(deps, "memory", None) if deps is not None else None
        if memory is None:
            raise RuntimeError("embedding memory unavailable")
        embeddings = memory.get_embeddings()
        if embeddings is None:
            raise RuntimeError("embedding model unavailable")
        vectors = await asyncio.to_thread(embeddings.embed_documents, list(texts))
        if not isinstance(vectors, list) or len(vectors) != len(texts):
            raise RuntimeError("embedding result size mismatch")
        normalized: list[list[float]] = []
        for vector in vectors:
            if not vector:
                raise RuntimeError("empty embedding vector")
            normalized.append([float(value) for value in vector])
        return normalized

    def export_task_memory(
        self,
        research_id: str = "",
        session_id: str = "",
        parent_research_id: str = "",
    ) -> dict:
        """plan/93：导出本次任务的紧凑记忆快照（纯数据，零 I/O、零模型调用）。

        只读任务账本与来源账本；不修改任何字段。证据短摘句来自本次任务已抓取的
        来源正文（压缩空白后截断），不保存整篇正文。超出字段上限时截断并置
        `truncated=True`。
        """
        state = self._state
        truncated = False
        sources_by_id = {
            doc.citation_id: doc
            for doc in self._sources
            if getattr(doc, "citation_id", None) is not None
        }

        if len(state.facets) > _TASK_MEMORY_MAX_FACETS:
            truncated = True
        facets_snapshot: list[dict] = []
        for facet in state.facets[:_TASK_MEMORY_MAX_FACETS]:
            slots_snapshot: list[dict] = []
            raw_slots = facet.slots or []
            if len(raw_slots) > _TASK_MEMORY_MAX_SLOTS_PER_FACET:
                truncated = True
            for slot in raw_slots[:_TASK_MEMORY_MAX_SLOTS_PER_FACET]:
                if not isinstance(slot, dict):
                    continue
                slots_snapshot.append(
                    {
                        "label": _snapshot_clip(slot.get("slot"), _TASK_MEMORY_TEXT_CHARS),
                        "state": str(slot.get("state") or ""),
                        "kind": str(slot.get("kind") or ""),
                        "quote": _snapshot_clip(
                            _snapshot_clean_quote(slot.get("quote")),
                            _TASK_MEMORY_QUOTE_CHARS,
                        ),
                    }
                )
            raw_absences = facet.report_absences or []
            if len(raw_absences) > _TASK_MEMORY_MAX_ABSENCES:
                truncated = True
            absences_snapshot = [
                {
                    "item": _snapshot_clip(entry.get("item"), _TASK_MEMORY_TEXT_CHARS),
                    "quote": _snapshot_clip(
                        _snapshot_clean_quote(entry.get("quote")),
                        _TASK_MEMORY_QUOTE_CHARS,
                    ),
                }
                for entry in raw_absences[:_TASK_MEMORY_MAX_ABSENCES]
                if isinstance(entry, dict)
            ]
            facets_snapshot.append(
                {
                    "facet_id": facet.facet_id,
                    "text": _snapshot_clip(facet.text, _TASK_MEMORY_TEXT_CHARS),
                    "plan_status": facet.status,
                    "evidence_status": facet.evidence_status,
                    "answer_status": facet.answer_status,
                    "answer_quote": _snapshot_clip(
                        _snapshot_clean_quote(facet.answer_quote),
                        _TASK_MEMORY_QUOTE_CHARS,
                    ),
                    "slots": slots_snapshot,
                    "report_absences": absences_snapshot,
                    "uncovered_segments": [
                        _snapshot_clip(segment, _TASK_MEMORY_TEXT_CHARS)
                        for segment in (facet.uncovered_segments or [])
                    ],
                }
            )

        if len(state.evidence) > _TASK_MEMORY_MAX_EVIDENCE:
            truncated = True
        evidence_snapshot: list[dict] = []
        for ref in state.evidence[:_TASK_MEMORY_MAX_EVIDENCE]:
            source = sources_by_id.get(ref.citation_id)
            title = ""
            url = str(ref.url or "")
            excerpt = ""
            fetched_at = ""
            if source is not None:
                title = str(source.title or "")
                url = str(source.url or url)
                excerpt = _snapshot_excerpt(source.content, _TASK_MEMORY_EXCERPT_CHARS)
                fetched = getattr(source, "fetched_at", None)
                fetched_at = fetched.isoformat() if fetched is not None else ""
            evidence_snapshot.append(
                {
                    "citation_id": ref.citation_id,
                    "title": _snapshot_clip(title, _TASK_MEMORY_TITLE_CHARS),
                    "url": _snapshot_clip(url, _TASK_MEMORY_URL_CHARS),
                    "excerpt": excerpt,
                    "fetched_at": fetched_at,
                    "first_query_id": ref.first_query_id,
                    "query_ids": list(ref.query_ids),
                }
            )

        sub_queries_snapshot = [
            {
                "query_id": entry.query_id,
                "text": _snapshot_clip(entry.text, _TASK_MEMORY_TEXT_CHARS),
                "status": entry.status,
                "zero_reason": entry.zero_reason,
                "recovered_by": entry.recovered_by,
                "evidence_refs": list(entry.evidence_refs),
            }
            for entry in state.sub_queries
        ]

        if len(state.learnings) > _TASK_MEMORY_MAX_LEARNINGS:
            truncated = True
        learnings_snapshot = [
            {
                "text": _snapshot_clip(item.text, _TASK_MEMORY_TEXT_CHARS),
                "citation_url": _snapshot_clip(item.citation_url, _TASK_MEMORY_URL_CHARS),
            }
            for item in state.learnings[:_TASK_MEMORY_MAX_LEARNINGS]
        ]

        if len(state.open_questions) > _TASK_MEMORY_MAX_OPEN_QUESTIONS:
            truncated = True
        open_questions_snapshot = [
            _snapshot_clip(item, _TASK_MEMORY_TEXT_CHARS)
            for item in state.open_questions[:_TASK_MEMORY_MAX_OPEN_QUESTIONS]
        ]

        reuse_evidence: list[dict] = []
        for ref in state.evidence:
            if len(reuse_evidence) >= SESSION_REUSE_MAX_EVIDENCE:
                truncated = True
                break
            source = sources_by_id.get(ref.citation_id)
            if source is None:
                continue
            provenance = self._reused_provenance.get(ref.citation_id) or {}
            raw_text = provenance.get("original_text") or source.content
            text = _snapshot_excerpt(raw_text, SESSION_REUSE_TEXT_CHARS)
            if not text:
                continue
            fetched = getattr(source, "fetched_at", None)
            fetched_at = str(provenance.get("fetched_at") or "")
            if not fetched_at and fetched is not None:
                fetched_at = fetched.isoformat()
            item = {
                "citation_id": ref.citation_id,
                "title": _snapshot_clip(str(source.title or ""), _TASK_MEMORY_TITLE_CHARS),
                "url": _snapshot_clip(str(source.url or ref.url or ""), _TASK_MEMORY_URL_CHARS),
                "text": text,
                "fetched_at": fetched_at,
            }
            if provenance.get("source_research_id"):
                item["source_research_id"] = str(provenance["source_research_id"])
            reuse_evidence.append(item)

        snapshot: dict = {
            "version": TASK_MEMORY_VERSION,
            "research_id": str(research_id or ""),
            "session_id": str(session_id or research_id or ""),
            "parent_research_id": str(parent_research_id or ""),
            "saved_at": datetime.now().isoformat(timespec="seconds"),
            "query": str(state.core_query or ""),
            "role": state.role,
            "plan_source": state.plan_source,
            "plan_source_reason": state.plan_source_reason,
            "answer_gap_closure": (
                dict(state.closure_meta) if isinstance(state.closure_meta, dict) else None
            ),
            "facets": facets_snapshot,
            "evidence": evidence_snapshot,
            "reuse_evidence": reuse_evidence,
            "reuse": dict(self._reuse_meta) if isinstance(self._reuse_meta, dict) else None,
            "semantic_reuse": (
                dict(self._semantic_reuse_meta)
                if isinstance(self._semantic_reuse_meta, dict)
                else None
            ),
            "weak_evidence": (
                dict(self._weak_evidence_meta)
                if isinstance(self._weak_evidence_meta, dict)
                else None
            ),
            "llm_rewrite": (
                dict(self._llm_rewrite_meta)
                if isinstance(self._llm_rewrite_meta, dict)
                else None
            ),
            "sub_queries": sub_queries_snapshot,
            "open_questions": open_questions_snapshot,
            "learnings": learnings_snapshot,
            "truncated": truncated,
        }

        def _size(value: dict) -> int:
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

    def record_declaration_gate(self, *, source: str, seconds: float, error: str) -> None:
        """plan/70：记录声明门的来源、耗时与错误（四态：llm / fallback / skipped / off）。"""
        st = self._state
        st.declaration_gate_source = source
        st.declaration_gate_seconds = seconds
        st.declaration_gate_error = error

    def record_declaration_listing(
        self, *, printed: bool, texts: dict[int, str] | None = None
    ) -> None:
        """plan/70/71：没走声明门时，按"是否逐条印出"写方面级声明账（未判定）。

        printed=True：逐条印出；texts 给定时写实际印出的文字（剪过括号），
        没给就用方面原文；printed=False：只印数量，没有任何方面文字。
        """
        for index, facet in enumerate(self._state.facets):
            facet.declaration_in_query = None
            if not printed:
                facet.declaration_text = ""
            elif texts is not None:
                facet.declaration_text = texts.get(index, "")
            else:
                facet.declaration_text = facet.text

    def record_declaration_verdicts(
        self, items: Iterable[tuple[int, str]], verdicts: Iterable[bool]
    ) -> None:
        """plan/70：把声明门的逐条结论写进方面账（items＝(方面序号, 剪过括号的文字)）。"""
        for (index, text), verdict in zip(items, verdicts):
            if not 0 <= index < len(self._state.facets):
                continue
            facet = self._state.facets[index]
            facet.declaration_in_query = bool(verdict)
            facet.declaration_text = text if verdict else ""

    _DECLARATION_MARKERS = {
        "plan": "计划未覆盖",
        "evidence": "已规划但未检索到证据",
        "missing": "报告未回答",
        "unknown": "未能确认报告是否回答",
        "partial": "部分回答",
    }

    @staticmethod
    def _slot_labels(facet: FacetStatus, state: str) -> list[str]:
        """按出现顺序返回某状态下的 slot 原文，稳定去重。"""
        labels: list[str] = []
        for slot in facet.slots:
            if slot.get("state") != state:
                continue
            text = str(slot.get("slot") or "").strip()
            if text and text not in labels:
                labels.append(text)
        return labels

    @staticmethod
    def _restore_facet_fragment(facet_text: str, fragment: str) -> str:
        """把切过的片段对回方面原文里的连续片段；对不上就原样返回。"""
        text = facet_text or ""
        piece = (fragment or "").strip()
        if not piece:
            return ""
        if piece in text:
            return piece
        try:
            from ..stages.report_writer import _normalize_quote_text as normalize
        except Exception:
            return piece
        target = normalize(piece)
        if not target:
            return piece
        for start in range(len(text)):
            for end in range(start + 1, len(text) + 1):
                if normalize(text[start:end]) == target:
                    return text[start:end]
        return piece

    def _fact_label(self, facet: FacetStatus, slot: dict) -> str:
        """plan/88：一条事实的展示标签（方面原文里的连续片段，稳定去重前的原始文字）。"""
        text = str(slot.get("slot") or "").strip()
        if not text:
            return ""
        return self._restore_facet_fragment(facet.text, text) or text

    def _fact_labels(
        self,
        facet: FacetStatus,
        states: tuple[str, ...],
        kinds: tuple[str, ...] | None = None,
    ) -> list[str]:
        """plan/88：按出现顺序返回某组状态/依据类型的事实标签，稳定去重。"""
        labels: list[str] = []
        for slot in facet.slots:
            if slot.get("state") not in states:
                continue
            if kinds is not None and slot.get("kind") not in kinds:
                continue
            label = self._fact_label(facet, slot)
            if label and label not in labels:
                labels.append(label)
        return labels

    def _partial_answer_marker(self, facet: FacetStatus) -> str:
        """把同一方面的 unmet/unknown slot 和未覆盖片段合并成一条声明。"""
        if facet.answer_status != "answered":
            return ""
        missing = self._fact_labels(facet, ("unmet",))
        uncertain = self._fact_labels(facet, ("unknown",))
        for segment in getattr(facet, "uncovered_segments", []) or []:
            restored = self._restore_facet_fragment(facet.text, str(segment))
            if restored and restored not in uncertain:
                uncertain.append(restored)
        parts: list[str] = []
        if missing:
            parts.append("缺 " + "、".join(missing))
        if uncertain:
            parts.append("未确认 " + "、".join(uncertain))
        return "部分回答，" + "；".join(parts) if parts else ""

    def declaration_entries(self) -> list[dict]:
        """plan/70：声明小节里按方面逐条列出的候选行（确定性，顺序＝现有声明的顺序）。

        每个条目：{index（方面序号，列表序）, kind（plan/evidence/missing/unknown）,
        text（方面原文）, suffix（计划层的固定后缀）}。
        """
        st = self._state
        entries: list[dict] = []
        listed: set[int] = set()
        for index, facet in enumerate(st.facets):
            if facet.status == "uncovered":
                suffix = {
                    "truncated": "（方面过长已截断）",
                    "cap": "（超出补充上限）",
                    "no_candidate": "（方面原文不可用）",
                }.get(facet.reason, "")
                entries.append({"index": index, "kind": "plan", "text": facet.text, "suffix": suffix})
                listed.add(index)
            elif facet.evidence_status == "missing":
                entries.append({"index": index, "kind": "evidence", "text": facet.text, "suffix": ""})
                listed.add(index)
        # 答案层：按方面顺序，只列模型判未答、且计划层没有列出的方面
        for index, facet in enumerate(st.facets):
            if index in listed:
                continue
            if facet.answer_status == "missing":
                gaps = _drop_facet_duplicate_labels(facet.text, self._fact_labels(facet, ("unmet",)))
                marker = "报告未回答"
                if gaps:
                    marker = f"报告未回答（缺 {'、'.join(gaps)}）"
                entries.append(
                    {"index": index, "kind": "missing", "text": facet.text, "suffix": "", "marker": marker}
                )
            elif facet.answer_status == "answered":
                marker = self._partial_answer_marker(facet)
                if marker:
                    entries.append({
                        "index": index,
                        "kind": "partial",
                        "text": facet.text,
                        "suffix": "",
                        "marker": marker,
                    })
            elif facet.answer_status == "unknown" and st.answer_coverage_measured:
                entries.append({"index": index, "kind": "unknown", "text": facet.text, "suffix": ""})
        return entries

    def _confirmation_lines(self) -> list[str]:
        """按方面合并合法 confirmation slot，生成独立确认小节的行。"""
        lines: list[str] = []
        for facet in self._state.facets:
            if facet.answer_status != "answered":
                continue
            pairs: list[tuple[str, str]] = []
            for slot in facet.slots:
                if (
                    slot.get("state") == "met"
                    and slot.get("kind") == "existence"
                    and slot.get("confirmation_required") is True
                ):
                    quote = str(slot.get("confirmation_quote") or "")
                    if quote and all(quote != existing for _, existing in pairs):
                        pairs.append((self._fact_label(facet, slot), quote))
            if pairs:
                labels = _drop_facet_duplicate_labels(
                    facet.text, [label for label, _ in pairs if label]
                )
                label_text = f"（{'、'.join(labels)}）" if labels else ""
                lines.append(
                    f"- {facet.text}：公开资料尚未确认{label_text}，需进一步核实。"
                    f"原文：{_join_display_quotes([quote for _, quote in pairs])}"
                )
        return lines

    def coverage_declaration(
        self,
        *,
        entries: Iterable[tuple[int, str]] | None = None,
        count_only: bool | None = None,
    ) -> str:
        """报告末尾的确定性"未覆盖/未完成方面"小节；无需声明时返回空串。

        plan/65 r2 列计划层（计划没覆盖、已规划但没检索到证据）；
        plan/69 加答案层（报告写完后核对出的"报告未回答"与"未能确认"）；
        plan/70 修法一：count_only=True（产品默认）只印一行数量，
        entries 给定时只印其中列出的方面（声明门判过的用剪过括号的文字）。
        只列方面文字与固定措辞，不列答案。
        """
        st = self._state
        if not st.facets and not st.dropped_facets:
            return ""
        candidates = self.declaration_entries()
        if count_only is None:
            count_only = not _DECLARATION_LIST_FACETS
        lines: list[str] = []
        if st.plan_coverage_source == "fallback":
            lines.append("- 覆盖检查未完成（超时或解析失败），以下方面未经逐项核对")
        if count_only:
            if candidates:
                lines.append(_DECLARATION_COUNT_LINE.format(n=len(candidates)))
        else:
            if entries is None:
                chosen = {entry["index"]: entry["text"] for entry in candidates}
            else:
                chosen = {int(index): str(text) for index, text in entries}
            for entry in candidates:
                text = chosen.get(entry["index"])
                if not text:
                    continue
                marker = entry.get("marker") or self._DECLARATION_MARKERS[entry["kind"]]
                lines.append(f"- {text}：{marker}{entry['suffix']}")
        if st.dropped_facets:
            lines.append(f"- 另有 {st.dropped_facets} 个方面未展开")
        if st.answer_coverage_source == "fallback":
            lines.append("- 答案覆盖检查未完成（超时或解析失败），报告是否回答了其余方面未经逐项核对")
        sections: list[str] = []
        if lines:
            sections.append(f"## {DECLARATION_HEADING}\n\n" + "\n".join(lines))
        absences = self._absence_lines()
        if absences:
            sections.append(f"## {ABSENCE_HEADING}\n\n" + "\n".join(absences))
        confirmations = self._confirmation_lines()
        if confirmations:
            sections.append(
                f"## {CONFIRMATION_HEADING}\n\n" + "\n".join(confirmations)
            )
        return "\n\n".join(sections)

    def _absence_lines(self) -> list[str]:
        """plan/86：只由"报告说资料没有"类信息位支撑的方面，单列一节并附报告原句。

        plan/88：行里点名支撑它的事实标签（最多 2 条引句，和引句上限一致）。
        plan/90：报告明确说“没有”的具体事项（report_absences）按原句分组，同一句里的多个事项一起点名。
        plan/91：同一方面合并为一行；每行事项最多 6 条、原文最多 2 句，整节最多 10 行；
        被省略的展示项用“等共 N 项 / 等共 N 句 / 另有 N 个方面”如实计数。
        只印方面原文、事实标签、固定措辞和上游已逐字校验过的报告原句；没有这类方面时整节不出现。
        """
        from ..stages.report_writer import _normalize_quote_text as normalize_quote

        lines: list[str] = []
        for facet in self._state.facets:
            if facet.answer_status != "answered":
                continue
            groups: list[dict] = []
            for slot in facet.slots:
                if slot.get("state") == "met" and slot.get("kind") == "absence":
                    quote = str(slot.get("quote") or "").strip()
                    if not quote:
                        continue
                    label = self._fact_label(facet, slot)
                    group = next((item for item in groups if item["quote"] == quote), None)
                    if group is None:
                        group = {"labels": [], "quote": quote}
                        groups.append(group)
                    if label:
                        group["labels"].append(label)
            groups = groups[:2]
            extra_groups: list[dict] = []
            for entry in getattr(facet, "report_absences", []) or []:
                item = str(entry.get("item") or "").strip()
                quote = str(entry.get("quote") or "").strip()
                if not item or not quote:
                    continue
                key = normalize_quote(quote)
                group = next(
                    (candidate for candidate in groups
                     if normalize_quote(candidate["quote"]) == key),
                    None,
                )
                if group is None:
                    group = next(
                        (candidate for candidate in extra_groups
                         if normalize_quote(candidate["quote"]) == key),
                        None,
                    )
                if group is None:
                    group = {"labels": [], "quote": quote}
                    extra_groups.append(group)
                group["labels"].append(item)

            all_groups = groups + extra_groups
            if not all_groups:
                continue

            def render_labels(labels: list[str]) -> str:
                deduped: list[str] = []
                seen: set[str] = set()
                for label in labels:
                    normalized = normalize_quote(label)
                    if not normalized or normalized in seen:
                        continue
                    seen.add(normalized)
                    deduped.append(label)
                deduped = _drop_facet_duplicate_labels(facet.text, deduped)
                if not deduped:
                    return ""
                total = len(deduped)
                shown = deduped[:_ABSENCE_MAX_LABELS]
                text = "、".join(shown)
                if total > len(shown):
                    text += " " + _ABSENCE_OVERFLOW_LABELS.format(n=total)
                return f"（{text}）"

            def render_quotes(quotes: list[str]) -> str:
                deduped: list[str] = []
                seen: set[str] = set()
                for quote in quotes:
                    normalized = normalize_quote(quote)
                    if not normalized or normalized in seen:
                        continue
                    seen.add(normalized)
                    deduped.append(quote)
                if not deduped:
                    return ""
                total = len(deduped)
                shown = deduped[:_ABSENCE_MAX_QUOTES]
                text = _join_display_quotes(shown)
                if total > len(shown):
                    overflow = _ABSENCE_OVERFLOW_QUOTES.format(n=total)
                    if text.endswith("。"):
                        text = text[:-1] + f" {overflow}。"
                    else:
                        text += f" {overflow}。"
                return text

            labels = [label for group in all_groups for label in group["labels"]]
            quotes = [group["quote"] for group in all_groups]
            lines.append(
                f"- {facet.text}：资料未提供{render_labels(labels)}。"
                f"原文：{render_quotes(quotes)}"
            )

        if len(lines) > _ABSENCE_MAX_LINES:
            overflow = len(lines) - _ABSENCE_MAX_LINES
            lines = lines[:_ABSENCE_MAX_LINES] + [
                _ABSENCE_OVERFLOW_LINES.format(n=overflow)
            ]
        return lines

    # ------------------------------------------------------------ 工作记忆台账

    def begin_sub_query(self, text: str) -> SubQueryStatus | None:
        """置 running 并累计尝试次数（plan/61 P0）。"""
        entry = self.record_sub_query(text, status="running")
        if entry is not None:
            entry.attempts += 1
        return entry

    def finish_sub_query(
        self,
        text: str,
        status: str,
        fail_reason: str = "",
        retrieval_errors: list[str] | None = None,
        retriever_error_signal: bool = False,
        all_not_configured: bool = False,
    ) -> SubQueryStatus | None:
        """置 done/failed，并判定无证据原因（plan/62、plan110）。

        - retrieval_error：有检索失败信号（HTTP500/超时等）
        - no_evidence：无信号且至少一次调用拿到确定结局
        - not_configured：全部检索器都未配置（plan110）
        - unknown：无信号且检索器不保证能透出结局
        - processing_error：子查询处理异常
        """
        if status not in ("done", "failed"):
            raise ValueError(f"非法子查询终态：{status}")
        entry = self.record_sub_query(text, status=status)
        if entry is None:
            return None
        entry.fail_reason = (fail_reason or "")[:200]
        entry.retrieval_errors = list(retrieval_errors or [])
        if status == "failed":
            entry.zero_reason = "processing_error"
        elif entry.evidence_refs:
            entry.zero_reason = ""
        elif entry.retrieval_errors:
            entry.zero_reason = "retrieval_error"
        elif retriever_error_signal:
            entry.zero_reason = "no_evidence"
        elif all_not_configured:
            entry.zero_reason = "not_configured"
        else:
            entry.zero_reason = entry.zero_reason or "unknown"
        return entry

    def link_evidence(self, query_id: int, docs: Iterable[SourceDocument]) -> None:
        """把本轮看到的来源挂到子查询与任务证据台账（按 citation_id 去重）。"""
        entry = next(
            (q for q in self._state.sub_queries if q.query_id == query_id), None
        )
        if entry is None:
            return
        for doc in docs:
            citation_id = getattr(doc, "citation_id", None)
            if citation_id is None:
                continue
            _, content_hash = doc.dedup_key()
            ref = next(
                (e for e in self._state.evidence if e.citation_id == citation_id),
                None,
            )
            if ref is None:
                ref = EvidenceRef(
                    citation_id=citation_id,
                    url=doc.url,
                    content_hash=content_hash,
                    first_query_id=query_id,
                )
                self._state.evidence.append(ref)
            if query_id not in ref.query_ids:
                ref.query_ids.append(query_id)
            if citation_id not in entry.evidence_refs:
                entry.evidence_refs.append(citation_id)
        if entry.evidence_refs:
            entry.zero_reason = ""

    def gap_query_ids(self) -> list[int]:
        """只读缺口快照：failed，或 done 但没有任何证据的子查询。"""
        return [
            q.query_id
            for q in self._state.sub_queries
            if q.status == "failed" or (q.status == "done" and not q.evidence_refs)
        ]

    def add_open_question(self, question: str) -> bool:
        """登记待确认问题（幂等追加，契约 C5）。"""
        text = (question or "").strip()
        if not text or text in self._state.open_questions:
            return False
        self._state.open_questions.append(text)
        return True

    def set_result(self, value: str | list | None) -> None:
        """写入对外文本结果（与旧 `researcher.context = ...` 赋值语义一致）。

        str 原样保存；list 原样保存（保序），其中的 dict 条目同时入结构化账本；
        None 归一为 []。这是 M1 的行为等价桥（契约 C4）。
        """
        if value is None:
            self._context_value = []
            return
        if isinstance(value, str):
            self._context_value = value
            return
        if isinstance(value, list):
            self._context_value = list(value)
            dict_items = [item for item in value if isinstance(item, dict)]
            if dict_items:
                self.observe(dict_items)
            return
        logger.warning("set_result() 收到不支持类型 %s，已忽略", type(value).__name__)

    # 兼容别名：setter 桥语义与 set_result 相同，弃用告警由 agent.py 的 property 触发
    def replace_from(self, value: str | list | None) -> None:
        self.set_result(value)

    # ------------------------------------------------------------------ 装配

    async def recall(
        self,
        query: str,
        *,
        purpose: Purpose = Purpose.REPORT,
        items: list[SourceDocument] | None = None,
        max_results: int = DEFAULT_WEB_MAX_RESULTS,
    ) -> Any:
        """装配一次上下文：条目（默认全部账本来源）→ Dedupe → Relevance。

        Args:
            query: 装配所面向的查询（相关性过滤的锚点）。
            purpose: 装配目的（M4 渲染分区用）。
            items: 限定装配范围的条目（如单个子查询刚抓取的来源）；
                缺省时使用全部账本来源。
            max_results: web 装配上限（与旧 get_similar_content_by_query 一致，缺省 10）。

        Returns:
            Assembly（items 为排序后的 SourceDocument，可能为片段并共享父来源 citation_id）。
        """
        base = items if items is not None else self._sources
        if purpose == Purpose.SUB_QUERY:
            # 记忆是报告背景，不参与子查询装配，避免每个子查询重复带上它
            base = [doc for doc in base if doc.origin != Origin.MEMORY]
        scored = [ScoredDocument(document=doc) for doc in base]
        selectors: list[Any] = [DedupeSelector()]
        relevance = self._build_relevance_selector(max_results)
        if relevance is not None:
            selectors.append(relevance)
        result = await run_chain(selectors, scored, query=query, purpose=purpose)
        self._trace("context.recall", {
            "query": str(query)[:80],
            "purpose": purpose.value if hasattr(purpose, "value") else str(purpose),
            "items_in": len(scored),
            "items_out": len(result.items),
            "dropped": len(result.dropped),
            "selectors": [getattr(s, "name", type(s).__name__) for s in selectors],
        })
        return self._to_assembly(result, purpose)

    async def recall_from_vectorstore(
        self, query: str, *, vector_store: Any, filter: dict | None = None, k: int = 8
    ) -> Any:
        """从外部向量库装配（与旧 VectorstoreCompressor 行为一致：top-k 相似检索，无阈值过滤）。

        Args:
            vector_store: 外部向量库包装（调用方传入，账本不持有）。
            filter: 向量库查询过滤条件。
            k: top-k，与旧 get_similar_content_by_query_with_vectorstore 的 8 一致。

        向量库返回的条目不在账本中，citation_id 为 None（引用编号在 M4 渲染层
        按来源清单统一分配，决策 D11）。
        """
        if vector_store is None:
            logger.warning("recall_from_vectorstore() 缺少 vector_store，返回空装配")
            return self._to_assembly(SelectionResult(), Purpose.SUB_QUERY)
        results = await vector_store.asimilarity_search(query=query, k=k, filter=filter)
        items = [
            SourceDocument(
                url=str(doc.metadata.get("source") or ""),
                title=str(doc.metadata.get("title") or ""),
                content=str(doc.page_content or ""),
                origin=Origin.VECTORSTORE,
            )
            for doc in results
        ]
        return self._to_assembly(
            SelectionResult(items=[ScoredDocument(document=doc) for doc in items]),
            Purpose.SUB_QUERY,
        )

    async def similar_written_contents(
        self,
        current_subtopic: str,
        draft_section_titles: list[str],
        written_contents: list[dict],
        max_results: int = 10,
    ) -> list[str]:
        """跨章节查重（原 ContextManager.get_similar_written_contents_by_draft_section_titles）。

        M5 修复 D7：按查询顺序稳定去重（dict.fromkeys），不再受 PYTHONHASHSEED 影响。
        """
        all_queries = [current_subtopic] + list(draft_section_titles)

        async def process_query(query: str) -> list[str]:
            return list(
                await self._similar_written_contents_by_query(query, written_contents)
            )

        results = await asyncio.gather(*[process_query(q) for q in all_queries])
        # 稳定去重：按出现顺序保留首个（修复决策 D7 的 set 并集乱序）
        ordered: dict[str, None] = {}
        for items in results:
            for item in items:
                ordered.setdefault(item, None)
        return list(ordered)[:max_results]

    async def _similar_written_contents_by_query(
        self,
        query: str,
        written_contents: list[dict],
        max_results: int = 10,
    ) -> list[str]:
        from .compression import WrittenContentCompressor

        deps = self._deps
        if deps is None:
            return []
        (deps.events or get_event_bus()).progress(
            "fetching_relevant_written_content",
            f"🔎 正在根据查询获取相关已写内容：{query}……",
        )
        compressor = WrittenContentCompressor(
            documents=written_contents,
            embeddings=deps.memory.get_embeddings(),
            similarity_threshold=self._written_similarity_threshold(),
            **deps.kwargs,
        )
        return await compressor.async_get_context(
            query=query,
            max_results=max_results,
            cost_callback=deps.cost_callback,
        )

    async def trust_curate(self, query: str, source_data: Any, max_results: int = 10) -> Any:
        """LLM 重排来源（契约 C16：失败退回原文）。trust 在研究收尾整体执行一次。"""
        if self._trust is None:
            logger.warning("trust_curate() 缺少依赖（deps 未注入），跳过筛选")
            return source_data
        return await self._trust.curate(query, source_data, max_results)

    # ------------------------------------------------------------------ 读出

    @property
    def context_value(self) -> str | list[str]:
        """对外文本视图：与重构前 `researcher.context` 的类型与内容逐字节一致。"""
        return self._context_value

    def text_view(self, joiner: str = "\n\n") -> str:
        """规范文本视图（内部消费）：list 以 joiner 连接为单个字符串。"""
        value = self._context_value
        if isinstance(value, list):
            return joiner.join(str(item) for item in value)
        return str(value)

    @property
    def sources(self) -> list[SourceDocument]:
        """结构化来源（入账序，只读视图）。"""
        return list(self._sources)

    @property
    def visited_urls(self) -> list[str]:
        return list(self._visited_urls)

    @property
    def state(self) -> TaskState:
        """结构化任务状态（契约 C5）。"""
        return self._state

    # ------------------------------------------------------------------ 内部

    def _trace(self, event: str, payload: dict) -> None:
        """检索 trace（契约 C26）：trace_sink 存在时发放事件，异常不外抛。"""
        sink = self._deps.trace_sink if self._deps else None
        if sink is None:
            return
        try:
            sink(event, payload)
        except Exception as exc:
            logger.warning("trace_sink 发放失败（已忽略）：%s", exc)

    def _build_relevance_selector(self, max_results: int) -> RelevanceSelector | None:
        deps = self._deps
        if deps is None or deps.memory is None:
            return None
        cfg = deps.cfg
        compression_threshold = getattr(cfg, "compression_threshold", None)
        if compression_threshold is None:
            import os

            compression_threshold = int(os.environ.get("COMPRESSION_THRESHOLD", 8000))
        return RelevanceSelector(
            embeddings=deps.memory.get_embeddings(),
            similarity_threshold=getattr(cfg, "similarity_threshold", None),
            compression_threshold=compression_threshold,
            max_results=max_results,
            cost_callback=deps.cost_callback,
            invoke_kwargs=dict(deps.kwargs or {}),
        )

    def _written_similarity_threshold(self) -> float:
        cfg = self._deps.cfg if self._deps else None
        value = getattr(cfg, "written_content_similarity", None)
        if value is None:
            value = 0.5  # 与旧 context_manager 硬编码一致
        return float(value)

    def _to_assembly(self, result: SelectionResult, purpose: Purpose) -> Assembly:
        return Assembly(
            items=[scored.document for scored in result.items],
            purpose=purpose,
            dropped=[(record.citation_id, record.reason) for record in result.dropped],
        )

    def _normalize(
        self, raw: SourceDocument | dict | Any, origin: Origin | None
    ) -> SourceDocument | None:
        """归一化任意入账条目为 SourceDocument；无法识别的输入返回 None。"""
        if raw is None:
            return None
        if isinstance(raw, SourceDocument):
            return SourceDocument(
                url=str(raw.url or ""),
                title=str(raw.title or ""),
                content=str(raw.content or ""),
                origin=raw.origin,
                fetched_at=raw.fetched_at,
            )
        if isinstance(raw, dict):
            url = raw.get("url") or raw.get("href") or raw.get("source") or ""
            content = (
                raw.get("raw_content")
                or raw.get("content")
                or raw.get("body")
                or raw.get("Content")
                or ""
            )
            title = raw.get("title") or raw.get("Title") or ""
            resolved_origin: Origin
            if raw.get("source_type") == "mcp":
                resolved_origin = Origin.MCP
            else:
                resolved_origin = origin or Origin.WEB
            return SourceDocument(
                url=str(url),
                title=str(title),
                content=str(content),
                origin=resolved_origin,
            )
        logger.warning("observe() 收到不可识别的条目类型 %s，已跳过", type(raw).__name__)
        return None
