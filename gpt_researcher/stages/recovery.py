"""计划 109：补查阶梯（发现缺口后的五道补救工序）。

本模块收拢工作记忆的开关配置对象，并把五道补查工序收进一个固定顺序的循环。
"""

from __future__ import annotations

import asyncio
import re
import time
from dataclasses import dataclass
from typing import Protocol, Sequence

from ..context.context_model import SubQueryStatus
from ..context.selectors import DEFAULT_WEB_MAX_RESULTS, format_context_items
from ..context.semantic_reuse import (
    SEMANTIC_REUSE_EVIDENCE_CHARS,
    SEMANTIC_REUSE_MAX_EVIDENCE,
    SEMANTIC_REUSE_MAX_GAPS,
    SEMANTIC_REUSE_MIN_SIMILARITY,
    SEMANTIC_REUSE_TIMEOUT_S,
    pick_best_semantic_match,
)
from ..context.weak_evidence import (
    LLM_REWRITE_MAX_CONCURRENCY,
    LLM_REWRITE_MAX_GAPS,
    LLM_REWRITE_MAX_QUERIES,
    LLM_REWRITE_MAX_TOKENS,
    LLM_REWRITE_PROMPT,
    LLM_REWRITE_TIMEOUT_S,
    LLM_REWRITE_TOTAL_TIMEOUT_S,
    WEAK_EVIDENCE_MAX_SIMILARITY,
    WEAK_EVIDENCE_TIMEOUT_S,
    max_chunk_similarity,
    parse_rewrite_queries,
    source_chunks,
)

# 失败重试与查询变体的预算（第 7.2 节表的代码常量）
RETRY_MAX_SUB_QUERIES = 3
VARIANT_MAX_GAPS = 3
VARIANT_MAX_VARIANTS = 2


def _plan_retry_sub_queries(
    sub_queries: list[str], states_by_text: dict, max_retries: int = 3
) -> list[tuple[int, str]]:
    """plan/63：只挑 retrieval_error 且 attempts<2 的子查询，最多 max_retries 个。"""
    selected: list[tuple[int, str]] = []
    for index, sub_query in enumerate(sub_queries):
        state = states_by_text.get(sub_query)
        if state is None:
            continue
        if state.zero_reason != "retrieval_error" or state.attempts >= 2:
            continue
        selected.append((index, sub_query))
        if len(selected) >= max_retries:
            break
    return selected


_TIME_RE = re.compile(r"(?:19|20)\d{2}\s*年?")
# plan/65 r2：移除单字连接词（的/和/及/与），防止"以及→以、参与→参"式误删
_QUESTION_RE = re.compile(
    r"分别|是多少|是什么|有哪些|哪里|哪个|多少|如何|是否|，|。|？|\?"
)


def _strip_variant_query(query: str) -> str:
    text = _TIME_RE.sub(" ", query or "")
    text = _QUESTION_RE.sub(" ", text)
    return re.sub(r"\s+", " ", text).strip()


def _entity_from_core(core_query: str) -> str:
    core = (core_query or "").strip()
    if not core:
        return ""
    first = re.split(r"[\s，。？?]", core)[0]
    return first[:12]


def _build_query_variants(sub_query: str, core_query: str) -> list[str]:
    """plan/64：去时间/问句修饰 + 补实体，最多 2 个变体。"""
    stripped = _strip_variant_query(sub_query)
    variants: list[str] = []
    if stripped and stripped != sub_query:
        variants.append(stripped)
    entity = _entity_from_core(core_query)
    if entity and entity not in sub_query:
        variants.insert(0, f"{entity} {stripped or sub_query}".strip())
    out: list[str] = []
    for variant in variants:
        if variant and variant != sub_query and variant not in out:
            out.append(variant)
    return out[:2]


def _plan_variant_retries(
    sub_queries: list[str],
    states_by_text: dict,
    core_query: str,
    max_gaps: int = 3,
) -> list[tuple[int, str, list[str]]]:
    """plan/64：只挑 no_evidence 且 attempts<3 的缺口，最多 max_gaps 个。"""
    selected: list[tuple[int, str, list[str]]] = []
    for index, sub_query in enumerate(sub_queries):
        state = states_by_text.get(sub_query)
        if state is None:
            continue
        if state.zero_reason != "no_evidence" or state.attempts >= 3:
            continue
        variants = _build_query_variants(sub_query, core_query)
        if not variants:
            continue
        selected.append((index, sub_query, variants))
        if len(selected) >= max_gaps:
            break
    return selected


def _flag(cfg, key: str, default: bool) -> bool:
    if cfg is None:
        return default
    return bool(getattr(cfg, key, default))


@dataclass(frozen=True)
class WorkingMemorySettings:
    """工作记忆相关的 9 个开关（键名与缺省值与原 14 处读取完全一致）。"""

    ledger: bool
    retry: bool
    query_variants: bool
    plan_coverage: bool
    answer_coverage: bool
    declaration_gate: bool
    semantic: bool
    weak_evidence: bool
    llm_rewrite: bool

    @classmethod
    def from_cfg(cls, cfg) -> "WorkingMemorySettings":
        return cls(
            ledger=_flag(cfg, "working_memory_ledger", False),
            retry=_flag(cfg, "working_memory_retry", False),
            query_variants=_flag(cfg, "working_memory_query_variants", True),
            plan_coverage=_flag(cfg, "working_memory_plan_coverage", True),
            answer_coverage=_flag(cfg, "working_memory_answer_coverage", False),
            declaration_gate=_flag(cfg, "working_memory_declaration_gate", False),
            semantic=_flag(cfg, "working_memory_ledger_semantic", True),
            weak_evidence=_flag(cfg, "working_memory_weak_evidence", True),
            llm_rewrite=_flag(cfg, "working_memory_llm_rewrite", True),
        )


@dataclass
class Gap:
    """账本里一个待补的缺口。"""

    index: int
    sub_query: str
    entry: SubQueryStatus
    reason: str


@dataclass
class RecoveryContext:
    """一轮补查的上下文：各工序就地修改 context，并把元数据写进账本。"""

    sub_queries: list[str]
    scraped_data: list | None
    query_domains: list | None
    context: list[str]
    settings: WorkingMemorySettings
    core_query: str


class RecoveryStage(Protocol):
    name: str

    def enabled(self, settings: WorkingMemorySettings) -> bool: ...

    async def run(self, rcx: RecoveryContext) -> None: ...


class RecoveryLoop:
    """按固定顺序执行 enabled 的补查工序；每道工序读一次账本当前缺口。"""

    def __init__(self, conductor, stages: Sequence[RecoveryStage]) -> None:
        self.conductor = conductor
        self.stages = list(stages)
        self._active_rcx: RecoveryContext | None = None

    def gaps(self, reason: str | tuple[str, ...]) -> list[Gap]:
        reasons = (reason,) if isinstance(reason, str) else tuple(reason)
        rc = self.conductor.researcher.research_context
        state = rc.state
        latest_by_text: dict[str, SubQueryStatus] = {}
        for entry in state.sub_queries:
            latest_by_text[entry.text] = entry
        active = self._active_rcx
        out: list[Gap] = []
        seen: set[str] = set()
        if active is not None:
            candidates = list(enumerate(active.sub_queries))
        else:
            candidates = list(enumerate(entry.text for entry in state.sub_queries))
        for index, text in candidates:
            if text in seen:
                continue
            seen.add(text)
            entry = latest_by_text.get(text)
            if entry is None or entry.zero_reason not in reasons:
                continue
            out.append(
                Gap(
                    index=index,
                    sub_query=text,
                    entry=entry,
                    reason=entry.zero_reason,
                )
            )
        return out

    async def run(self, rcx: RecoveryContext) -> None:
        previous = self._active_rcx
        self._active_rcx = rcx
        try:
            for stage in self.stages:
                if not stage.enabled(rcx.settings):
                    continue
                async with self.conductor._events().span(
                    stage.name, parent=self.conductor._span_parent()
                ):
                    await stage.run(rcx)
        finally:
            self._active_rcx = previous


class RetryStage:
    """失败重试：retrieval_error 且 attempts<2 的子查询，最多 3 个依次重试。"""

    name = "recovery.retry"

    def __init__(self, conductor) -> None:
        self.conductor = conductor

    def enabled(self, settings: WorkingMemorySettings) -> bool:
        return bool(settings.retry)

    async def run(self, rcx: RecoveryContext) -> None:
        conductor = self.conductor
        states = {
            q.text: q
            for q in conductor.researcher.research_context.state.sub_queries
        }
        retries = _plan_retry_sub_queries(
            rcx.sub_queries, states, max_retries=RETRY_MAX_SUB_QUERIES
        )
        for index, sub_query in retries:
            retry_context = await conductor._process_sub_query(
                sub_query, rcx.scraped_data, rcx.query_domains
            )
            if retry_context:
                rcx.context[index] = retry_context
        if retries:
            conductor.logger.info(f"工作记忆补查：{len(retries)} 个子查询")


class QueryVariantStage:
    """查询变体：no_evidence 且 attempts<3 的缺口，最多 3 个，每缺口最多 2 个变体。"""

    name = "recovery.variants"

    def __init__(self, conductor) -> None:
        self.conductor = conductor

    def enabled(self, settings: WorkingMemorySettings) -> bool:
        return bool(settings.query_variants)

    async def run(self, rcx: RecoveryContext) -> None:
        conductor = self.conductor
        states = {
            q.text: q
            for q in conductor.researcher.research_context.state.sub_queries
        }
        core_query = rcx.core_query
        variant_retries = _plan_variant_retries(
            rcx.sub_queries, states, core_query, max_gaps=VARIANT_MAX_GAPS
        )
        for index, sub_query, variants in variant_retries:
            for variant in variants:
                current = {
                    q.text: q
                    for q in conductor.researcher.research_context.state.sub_queries
                }.get(sub_query)
                if (
                    current is None
                    or current.zero_reason != "no_evidence"
                    or current.attempts >= 3
                ):
                    break
                current.variant_queries.append(variant)
                retry_context = await conductor._process_sub_query(
                    sub_query,
                    rcx.scraped_data,
                    rcx.query_domains,
                    state_text=sub_query,
                    search_query=variant,
                )
                if retry_context:
                    rcx.context[index] = retry_context
                    break
        if variant_retries:
            conductor.logger.info(
                f"工作记忆查询变体补查：{len(variant_retries)} 个缺口"
            )


def _legacy_researcher():
    """取已加载的 researcher 模块：兼容测试对模块级常量的 monkeypatch。"""
    from . import research_conductor as researcher_module

    return researcher_module


class WeakEvidenceStage:
    """弱证据检出：有来源但查询与来源切片最大余弦低于阈值时记 weak_evidence。"""

    name = "recovery.weak_evidence"

    def __init__(self, conductor) -> None:
        self.conductor = conductor

    def enabled(self, settings: WorkingMemorySettings) -> bool:
        # 开关关闭时仍进 run 记一条 disabled 账本（与旧流程一致）。
        return True

    async def run(self, rcx: RecoveryContext) -> None:
        researcher_module = _legacy_researcher()
        WEAK_EVIDENCE_MAX_SIMILARITY = (
            researcher_module.WEAK_EVIDENCE_MAX_SIMILARITY
        )
        WEAK_EVIDENCE_TIMEOUT_S = researcher_module.WEAK_EVIDENCE_TIMEOUT_S
        """plan/97：有返回来源但查询与来源切片最大余弦低于阈值时记 weak_evidence。"""
        rc = self.conductor.researcher.research_context
        settings = rcx.settings
        context = rcx.context
        enabled = bool(settings.weak_evidence)
        meta: dict = {
            "enabled": enabled,
            "threshold": WEAK_EVIDENCE_MAX_SIMILARITY,
            "checked": 0,
            "detected": [],
            "embedding_calls": 0,
            "embedded_texts": 0,
            "seconds": 0.0,
            "failed_reason": "",
        }
        if not enabled:
            meta["failed_reason"] = "disabled"
            rc.set_weak_evidence_meta(meta)
            rcx.context = context
            return
        states = {q.text: q for q in rc.state.sub_queries}
        entries: list[tuple[int, str, object]] = []
        seen: set[str] = set()
        for index, sub_query in enumerate(rcx.sub_queries):
            entry = states.get(sub_query)
            if entry is None or sub_query in seen:
                continue
            seen.add(sub_query)
            if not entry.evidence_refs or entry.zero_reason:
                continue
            entries.append((index, sub_query, entry))
        if not entries:
            rc.set_weak_evidence_meta(meta)
            rcx.context = context
            return

        sources_by_id = {
            doc.citation_id: doc
            for doc in rc.sources
            if getattr(doc, "citation_id", None) is not None
        }
        checked_items: list[tuple[int, str, object, list[dict]]] = []
        query_texts: list[str] = []
        chunk_texts: list[str] = []
        for index, sub_query, entry in entries:
            source_chunks_list: list[dict] = []
            for citation_id in dict.fromkeys(entry.evidence_refs):
                if len(source_chunks_list) >= SEMANTIC_REUSE_MAX_EVIDENCE:
                    break
                source = sources_by_id.get(citation_id)
                if source is None:
                    continue
                chunks = source_chunks(source)
                if not chunks:
                    continue
                source_chunks_list.append(
                    {
                        "citation_id": citation_id,
                        "url": str(source.url or ""),
                        "title": str(source.title or ""),
                        "chunks": chunks,
                    }
                )
                chunk_texts.extend(chunks)
            if not source_chunks_list:
                continue
            query_texts.append(sub_query)
            checked_items.append((index, sub_query, entry, source_chunks_list))
        if not checked_items:
            rc.set_weak_evidence_meta(meta)
            rcx.context = context
            return

        texts = query_texts + chunk_texts
        pending = rc.pending_embedding_texts(texts)
        meta["embedding_calls"] = 1 if pending else 0
        meta["embedded_texts"] = len(pending)
        started = time.monotonic()
        try:
            vectors = await asyncio.wait_for(
                rc.embed_texts_cached(texts), timeout=WEAK_EVIDENCE_TIMEOUT_S
            )
        except asyncio.TimeoutError:
            meta["failed_reason"] = "embedding_timeout"
            meta["seconds"] = round(time.monotonic() - started, 2)
            rc.set_weak_evidence_meta(meta)
            rcx.context = context
            return
        except Exception as exc:
            meta["failed_reason"] = type(exc).__name__ or "embedding_error"
            meta["seconds"] = round(time.monotonic() - started, 2)
            rc.set_weak_evidence_meta(meta)
            rcx.context = context
            return

        query_count = len(query_texts)
        query_vectors = vectors[:query_count]
        rest = vectors[query_count:]
        cursor = 0
        meta["checked"] = len(checked_items)
        for (index, sub_query, entry, source_chunks_list), query_vector in zip(
            checked_items, query_vectors
        ):
            best_score = 0.0
            best_chunk = ""
            best_source: dict | None = None
            for source_info in source_chunks_list:
                count = len(source_info["chunks"])
                chunk_vectors = rest[cursor : cursor + count]
                cursor += count
                score, chunk = max_chunk_similarity(
                    query_vector, source_info["chunks"], chunk_vectors
                )
                if best_source is None or score > best_score:
                    best_score = score
                    best_chunk = chunk
                    best_source = source_info
            if best_source is None:
                continue
            if best_score < WEAK_EVIDENCE_MAX_SIMILARITY:
                entry.zero_reason = "weak_evidence"
                meta["detected"].append(
                    {
                        "query": sub_query,
                        "query_index": index,
                        "citation_id": best_source["citation_id"],
                        "url": best_source["url"],
                        "title": best_source["title"],
                        "max_similarity": round(best_score, 4),
                        "chunk": best_chunk[:200],
                    }
                )
        meta["seconds"] = round(time.monotonic() - started, 2)
        rc.set_weak_evidence_meta(meta)
        rcx.context = context


class SemanticReuseStage:
    """语义复用：对 no_evidence/weak_evidence 缺口用本次任务证据做零模型语义复用。"""

    name = "recovery.semantic_reuse"

    def __init__(self, conductor) -> None:
        self.conductor = conductor

    def enabled(self, settings: WorkingMemorySettings) -> bool:
        # 开关关闭时仍进 run 记一条 disabled 账本（与旧流程一致）。
        return True

    async def run(self, rcx: RecoveryContext) -> None:
        researcher_module = _legacy_researcher()
        SEMANTIC_REUSE_MIN_SIMILARITY = (
            researcher_module.SEMANTIC_REUSE_MIN_SIMILARITY
        )
        SEMANTIC_REUSE_MAX_GAPS = researcher_module.SEMANTIC_REUSE_MAX_GAPS
        SEMANTIC_REUSE_MAX_EVIDENCE = (
            researcher_module.SEMANTIC_REUSE_MAX_EVIDENCE
        )
        SEMANTIC_REUSE_EVIDENCE_CHARS = (
            researcher_module.SEMANTIC_REUSE_EVIDENCE_CHARS
        )
        SEMANTIC_REUSE_TIMEOUT_S = researcher_module.SEMANTIC_REUSE_TIMEOUT_S
        """plan/95/97：对 no_evidence/weak_evidence 缺口用本次任务证据做零模型语义复用。"""
        rc = self.conductor.researcher.research_context
        settings = rcx.settings
        context = rcx.context
        if not bool(settings.semantic):
            rc.set_semantic_reuse_meta(
                {
                    "enabled": False,
                    "threshold": SEMANTIC_REUSE_MIN_SIMILARITY,
                    "gaps": 0,
                    "recovered": [],
                    "failed_reason": "disabled",
                    "embedding_calls": 0,
                    "embedded_texts": 0,
                    "seconds": 0.0,
                }
            )
            rcx.context = context
            return
        states = {q.text: q for q in rc.state.sub_queries}
        gap_items: list[tuple[int, str, object]] = []
        seen: set[str] = set()
        for index, sub_query in enumerate(rcx.sub_queries):
            entry = states.get(sub_query)
            if (
                entry is None
                or entry.zero_reason not in ("no_evidence", "weak_evidence")
                or sub_query in seen
            ):
                continue
            seen.add(sub_query)
            gap_items.append((index, sub_query, entry))
        meta: dict = {
            "enabled": True,
            "threshold": SEMANTIC_REUSE_MIN_SIMILARITY,
            "gaps": min(len(gap_items), SEMANTIC_REUSE_MAX_GAPS),
            "recovered": [],
            "failed_reason": "",
            "embedding_calls": 0,
            "embedded_texts": 0,
            "seconds": 0.0,
        }
        if not gap_items:
            rc.set_semantic_reuse_meta(meta)
            rcx.context = context
            return
        gap_items = gap_items[:SEMANTIC_REUSE_MAX_GAPS]

        sources_by_id = {
            doc.citation_id: doc
            for doc in rc.sources
            if getattr(doc, "citation_id", None) is not None
        }
        candidates: list[dict] = []
        for ref in rc.state.evidence[:SEMANTIC_REUSE_MAX_EVIDENCE]:
            source = sources_by_id.get(ref.citation_id)
            if source is None:
                continue
            raw_text = str(source.content or "").strip()
            if not raw_text:
                continue
            excerpt = raw_text[:SEMANTIC_REUSE_EVIDENCE_CHARS]
            chunks = source_chunks(source)
            if not chunks:
                continue
            flat_excerpt = re.sub(r"\s+", " ", excerpt).strip()
            candidates.append(
                {
                    "citation_id": source.citation_id,
                    "url": str(source.url or ""),
                    "title": str(source.title or ""),
                    "text": flat_excerpt,
                    "entity_text": f"{source.title or ''} {flat_excerpt}",
                    "chunks": chunks,
                    "vectors": [],
                }
            )
        if not candidates:
            meta["failed_reason"] = "no_evidence_to_reuse"
            rc.set_semantic_reuse_meta(meta)
            rcx.context = context
            return

        texts = [query for _, query, _ in gap_items] + [
            chunk for candidate in candidates for chunk in candidate["chunks"]
        ]
        pending = rc.pending_embedding_texts(texts)
        started = time.time()
        try:
            vectors = await asyncio.wait_for(
                rc.embed_texts_cached(texts), timeout=SEMANTIC_REUSE_TIMEOUT_S
            )
        except asyncio.TimeoutError:
            meta["failed_reason"] = "embedding_timeout"
            meta["seconds"] = round(time.time() - started, 2)
            rc.set_semantic_reuse_meta(meta)
            rcx.context = context
            return
        except Exception as exc:
            meta["failed_reason"] = type(exc).__name__ or "embedding_error"
            meta["seconds"] = round(time.time() - started, 2)
            rc.set_semantic_reuse_meta(meta)
            rcx.context = context
            return
        meta["embedding_calls"] = 1 if pending else 0
        meta["embedded_texts"] = len(texts)
        gap_count = len(gap_items)
        query_vectors = vectors[:gap_count]
        rest = vectors[gap_count:]
        cursor = 0
        for candidate in candidates:
            count = len(candidate["chunks"])
            candidate["vectors"] = rest[cursor : cursor + count]
            cursor += count
        for (index, sub_query, entry), query_vector in zip(gap_items, query_vectors):
            match = pick_best_semantic_match(
                sub_query,
                query_vector,
                candidates,
                threshold=SEMANTIC_REUSE_MIN_SIMILARITY,
            )
            if not match:
                continue
            citation_id = match.get("citation_id")
            source = sources_by_id.get(citation_id)
            if source is None:
                continue
            prior_reason = entry.zero_reason
            rc.link_evidence(entry.query_id, [source])
            entry.recovered_by = "ledger_semantic"
            entry.zero_reason = ""
            context[index] = format_context_items(
                [source], top_n=DEFAULT_WEB_MAX_RESULTS
            ).strip()
            meta["recovered"].append(
                {
                    "query": sub_query,
                    "query_index": index,
                    "prior_reason": prior_reason,
                    "citation_id": citation_id,
                    "url": source.url,
                    "title": source.title,
                    "similarity": match.get("similarity"),
                    "chunk": match.get("chunk"),
                }
            )
        meta["seconds"] = round(time.time() - started, 2)
        rc.set_semantic_reuse_meta(meta)
        rcx.context = context


async def rewrite_evidence_relevance(
    conductor, query: str, citation_ids: list[int]
) -> tuple[bool | None, float]:
    """plan/97：改写结果与原缺口的相关度检查；嵌入失败返回 None（按原流程放行）。"""
    researcher_module = _legacy_researcher()
    WEAK_EVIDENCE_TIMEOUT_S = researcher_module.WEAK_EVIDENCE_TIMEOUT_S
    WEAK_EVIDENCE_MAX_SIMILARITY = researcher_module.WEAK_EVIDENCE_MAX_SIMILARITY
    rc = conductor.researcher.research_context
    sources_by_id = {
        doc.citation_id: doc
        for doc in rc.sources
        if getattr(doc, "citation_id", None) is not None
    }
    chunk_groups: list[list[str]] = []
    chunk_texts: list[str] = []
    for citation_id in citation_ids:
        source = sources_by_id.get(citation_id)
        if source is None:
            continue
        chunks = source_chunks(source)
        if not chunks:
            continue
        chunk_groups.append(chunks)
        chunk_texts.extend(chunks)
    if not chunk_groups:
        return None, 0.0
    texts = [query, *chunk_texts]
    try:
        vectors = await asyncio.wait_for(
            rc.embed_texts_cached(texts), timeout=WEAK_EVIDENCE_TIMEOUT_S
        )
    except Exception:
        return None, 0.0
    query_vector = vectors[0]
    rest = vectors[1:]
    cursor = 0
    best = 0.0
    for chunks in chunk_groups:
        count = len(chunks)
        score, _ = max_chunk_similarity(
            query_vector, chunks, rest[cursor : cursor + count]
        )
        cursor += count
        if score > best:
            best = score
    return best >= WEAK_EVIDENCE_MAX_SIMILARITY, round(best, 4)


def rollback_rewrite_evidence(conductor, entry, before_refs: set[int]) -> list[int]:
    """plan/97：改写结果仍为弱证据时，撤销本次新挂上的证据引用。"""
    rc = conductor.researcher.research_context
    new_ids = [cid for cid in entry.evidence_refs if cid not in before_refs]
    if not new_ids:
        return []
    entry.evidence_refs = [cid for cid in entry.evidence_refs if cid in before_refs]
    for citation_id in new_ids:
        ref = next(
            (item for item in rc.state.evidence if item.citation_id == citation_id),
            None,
        )
        if ref is None:
            continue
        ref.query_ids = [
            query_id for query_id in ref.query_ids if query_id != entry.query_id
        ]
        if not ref.query_ids:
            rc.state.evidence = [
                item
                for item in rc.state.evidence
                if item.citation_id != citation_id
            ]
    return new_ids


class LlmRewriteStage:
    """模型改写：语义复用后仍缺的缺口，每缺口 1 次、每任务最多 3 个并行、总时限 10 秒。"""

    name = "recovery.llm_rewrite"

    def __init__(self, conductor) -> None:
        self.conductor = conductor

    def enabled(self, settings: WorkingMemorySettings) -> bool:
        # 开关关闭时仍进 run 记一条 disabled 账本（与旧流程一致）。
        return True

    async def run(self, rcx: RecoveryContext) -> None:
        researcher_module = _legacy_researcher()
        LLM_REWRITE_MAX_GAPS = researcher_module.LLM_REWRITE_MAX_GAPS
        LLM_REWRITE_MAX_CONCURRENCY = (
            researcher_module.LLM_REWRITE_MAX_CONCURRENCY
        )
        LLM_REWRITE_MAX_QUERIES = researcher_module.LLM_REWRITE_MAX_QUERIES
        LLM_REWRITE_MAX_TOKENS = researcher_module.LLM_REWRITE_MAX_TOKENS
        LLM_REWRITE_PROMPT = researcher_module.LLM_REWRITE_PROMPT
        LLM_REWRITE_TIMEOUT_S = researcher_module.LLM_REWRITE_TIMEOUT_S
        LLM_REWRITE_TOTAL_TIMEOUT_S = (
            researcher_module.LLM_REWRITE_TOTAL_TIMEOUT_S
        )
        ModelGateway = researcher_module.ModelGateway
        ModelTier = researcher_module.ModelTier
        """plan/97/98：语义复用后仍缺的缺口，每缺口 1 次、每任务最多 3 个并行、总时限 10 秒的有界改写。"""
        conductor = self.conductor
        rc = conductor.researcher.research_context
        cfg = getattr(conductor.researcher, "cfg", None)
        settings = rcx.settings
        context = rcx.context
        sub_queries = rcx.sub_queries
        scraped_data = rcx.scraped_data
        query_domains = rcx.query_domains
        enabled = bool(settings.llm_rewrite)
        provider = str(getattr(cfg, "fast_llm_provider", "") or "")
        model = str(getattr(cfg, "fast_llm_model", "") or "")
        gateway = ModelGateway(cfg, events=None)
        meta: dict = {
            "enabled": enabled,
            "gaps": 0,
            "attempted": [],
            "llm_calls": 0,
            "retrieval_calls": 0,
            "relevance_checks": 0,
            "recovered": 0,
            "budget_overrun": False,
            "model": f"{provider}:{model}" if (provider or model) else "",
            "failed_reason": "",
            "seconds": 0.0,
            "stage_seconds": 0.0,
            "llm_phase_seconds": 0.0,
            "concurrency": 0,
            "max_concurrent_llm": 0,
            "cost_usd": 0.0,
        }
        if not enabled:
            meta["failed_reason"] = "disabled"
            rc.set_llm_rewrite_meta(meta)
            rcx.context = context
            return

        states = {q.text: q for q in rc.state.sub_queries}
        gap_items: list[tuple[int, str, object, str]] = []
        seen: set[str] = set()
        for index, sub_query in enumerate(sub_queries):
            entry = states.get(sub_query)
            if entry is None or sub_query in seen:
                continue
            seen.add(sub_query)
            if entry.zero_reason not in ("no_evidence", "weak_evidence"):
                continue
            gap_items.append((index, sub_query, entry, entry.zero_reason))
        meta["gaps"] = min(len(gap_items), LLM_REWRITE_MAX_GAPS)
        if not gap_items:
            rc.set_llm_rewrite_meta(meta)
            rcx.context = context
            return
        gap_items = gap_items[:LLM_REWRITE_MAX_GAPS]

        max_tokens = int(
            getattr(cfg, "fast_token_limit", LLM_REWRITE_MAX_TOKENS)
            or LLM_REWRITE_MAX_TOKENS
        )
        started_all = time.monotonic()
        stage_cost_before = conductor._researcher_cost()
        base_add_costs = getattr(conductor.researcher, "add_costs", None)

        jobs: list[dict] = []
        for index, sub_query, entry, prior_reason in gap_items:
            attempt: dict = {
                "query": sub_query,
                "query_index": index,
                "prior_reason": prior_reason,
                "status": "",
                "queries": [],
                "queries_tried": [],
                "rejected_queries": [],
                "recovered_query": "",
                "recovered_citation_ids": [],
                "relevance_score": None,
                "llm_seconds": 0.0,
                "seconds": 0.0,
                "cost_usd": 0.0,
                "error": "",
                "timeout_scope": "",
            }
            gap_cost = {"value": 0.0}

            def _cost_callback(
                cost: float,
                *,
                _gap_cost: dict = gap_cost,
                _base_add_costs=base_add_costs,
            ) -> None:
                try:
                    amount = float(cost)
                except Exception:
                    amount = 0.0
                _gap_cost["value"] += max(0.0, amount)
                if callable(_base_add_costs):
                    _base_add_costs(cost)

            jobs.append(
                {
                    "index": index,
                    "sub_query": sub_query,
                    "entry": entry,
                    "prior_reason": prior_reason,
                    "attempt": attempt,
                    "cost": gap_cost,
                    "cost_callback": _cost_callback,
                    "response": None,
                    "started": time.monotonic(),
                    "before_refs": set(entry.evidence_refs),
                }
            )
        meta["concurrency"] = min(len(jobs), LLM_REWRITE_MAX_CONCURRENCY)
        meta["llm_calls"] = len(jobs)
        semaphore = asyncio.Semaphore(LLM_REWRITE_MAX_CONCURRENCY)
        active = {"now": 0, "max": 0}

        async def _run_llm(job: dict):
            attempt = job["attempt"]
            sub_query = job["sub_query"]
            llm_started = time.monotonic()
            try:
                async with semaphore:
                    active["now"] += 1
                    active["max"] = max(active["max"], active["now"])
                    try:
                        outcome = await asyncio.wait_for(
                            gateway.text(
                                ModelTier.FAST,
                                [
                                    {
                                        "role": "user",
                                        "content": f"{LLM_REWRITE_PROMPT}\n\n问题：{sub_query}",
                                    }
                                ],
                                purpose="recovery.llm_rewrite",
                                model=model or None,
                                llm_provider=provider or None,
                                temperature=0.2,
                                max_tokens=max_tokens,
                                llm_kwargs=getattr(cfg, "llm_kwargs", None),
                                cost_callback=job["cost_callback"],
                            ),
                            timeout=LLM_REWRITE_TIMEOUT_S,
                        )
                    finally:
                        active["now"] -= 1
                if not outcome.ok:
                    attempt["status"] = "llm_error"
                    attempt["error"] = outcome.error_type or "llm_error"
                    return None
                return outcome.text
            except asyncio.TimeoutError:
                attempt["status"] = "llm_timeout"
                attempt["error"] = "TimeoutError"
                attempt["timeout_scope"] = "call"
                return None
            except asyncio.CancelledError:
                raise
            except Exception as exc:
                attempt["status"] = "llm_error"
                attempt["error"] = type(exc).__name__ or "llm_error"
                return None
            finally:
                attempt["llm_seconds"] = round(time.monotonic() - llm_started, 2)

        llm_phase_started = time.monotonic()
        tasks = [asyncio.create_task(_run_llm(job)) for job in jobs]
        _, pending = await asyncio.wait(
            tasks, timeout=LLM_REWRITE_TOTAL_TIMEOUT_S
        )
        pending_set = set(pending)
        if pending:
            for task in pending:
                task.cancel()
            await asyncio.gather(*pending, return_exceptions=True)
        for task, job in zip(tasks, jobs):
            attempt = job["attempt"]
            if task in pending_set:
                job["response"] = None
                if not attempt["status"]:
                    attempt["status"] = "llm_timeout"
                    attempt["error"] = "TimeoutError"
                    attempt["timeout_scope"] = "stage"
                continue
            try:
                job["response"] = task.result()
            except asyncio.CancelledError:
                job["response"] = None
                if not attempt["status"]:
                    attempt["status"] = "llm_timeout"
                    attempt["error"] = "TimeoutError"
                    attempt["timeout_scope"] = "stage"
            except Exception as exc:
                job["response"] = None
                if not attempt["status"]:
                    attempt["status"] = "llm_error"
                    attempt["error"] = type(exc).__name__ or "llm_error"
        meta["llm_phase_seconds"] = round(time.monotonic() - llm_phase_started, 2)
        meta["max_concurrent_llm"] = active["max"]

        for job in jobs:
            index = job["index"]
            sub_query = job["sub_query"]
            entry = job["entry"]
            prior_reason = job["prior_reason"]
            attempt = job["attempt"]
            try:
                if not attempt["status"]:
                    parsed = parse_rewrite_queries(job["response"], sub_query)
                    if parsed is None:
                        attempt["status"] = "parse_failed"
                        attempt["error"] = "parse_failed"
                    elif not parsed:
                        attempt["status"] = "no_queries"
                        attempt["error"] = "no_queries"
                    else:
                        attempt["queries"] = parsed
                        recovered = False
                        for rewritten in parsed:
                            before_refs = set(entry.evidence_refs)
                            retry_context = await conductor._process_sub_query(
                                sub_query,
                                scraped_data,
                                query_domains,
                                state_text=sub_query,
                                search_query=rewritten,
                            )
                            meta["retrieval_calls"] += 1
                            attempt["queries_tried"].append(rewritten)
                            new_ids = [
                                cid
                                for cid in entry.evidence_refs
                                if cid not in before_refs
                            ]
                            if not new_ids:
                                entry.zero_reason = prior_reason
                                attempt["rejected_queries"].append(
                                    {"query": rewritten, "reason": "no_new_evidence"}
                                )
                                continue
                            meta["relevance_checks"] += 1
                            is_strong, score = await conductor._rewrite_evidence_relevance(
                                sub_query, new_ids
                            )
                            if is_strong is False:
                                conductor._rollback_rewrite_evidence(entry, before_refs)
                                entry.zero_reason = prior_reason
                                attempt["rejected_queries"].append(
                                    {
                                        "query": rewritten,
                                        "reason": "weak_result",
                                        "score": score,
                                    }
                                )
                                continue
                            entry.zero_reason = ""
                            entry.recovered_by = "llm_rewrite"
                            if retry_context and retry_context.strip():
                                context[index] = retry_context.strip()
                            attempt["status"] = "recovered"
                            attempt["recovered_query"] = rewritten
                            attempt["recovered_citation_ids"] = new_ids
                            attempt["relevance_score"] = score
                            meta["recovered"] += 1
                            recovered = True
                            break
                        if not recovered and not attempt["status"]:
                            attempt["status"] = "no_evidence_found"
                            attempt["error"] = "no_evidence_found"
                            entry.zero_reason = prior_reason
            except Exception as exc:
                if attempt["status"] != "recovered":
                    conductor._rollback_rewrite_evidence(entry, job["before_refs"])
                    if not attempt["status"]:
                        attempt["status"] = "error"
                        attempt["error"] = type(exc).__name__ or "error"
                    entry.zero_reason = prior_reason
            if not attempt["status"]:
                attempt["status"] = "failed"
            if attempt["status"] != "recovered":
                entry.zero_reason = prior_reason
            attempt["cost_usd"] = round(job["cost"]["value"], 6)
            attempt["seconds"] = round(time.monotonic() - job["started"], 2)
            meta["attempted"].append(attempt)

        stage_cost = max(0.0, conductor._researcher_cost() - stage_cost_before)
        callback_cost = sum(job["cost"]["value"] for job in jobs)
        elapsed = time.monotonic() - started_all
        meta["seconds"] = round(elapsed, 2)
        meta["stage_seconds"] = meta["seconds"]
        meta["cost_usd"] = round(max(stage_cost, callback_cost), 6)
        meta["budget_overrun"] = (
            meta["llm_calls"] > LLM_REWRITE_MAX_GAPS
            or len(meta["attempted"]) > LLM_REWRITE_MAX_GAPS
            or any(
                len(attempt.get("queries") or []) > LLM_REWRITE_MAX_QUERIES
                or len(attempt.get("queries_tried") or []) > LLM_REWRITE_MAX_QUERIES
                for attempt in meta["attempted"]
            )
        )
        rc.set_llm_rewrite_meta(meta)
        rcx.context = context


def default_stages(conductor) -> list[RecoveryStage]:
    return [
        RetryStage(conductor),
        QueryVariantStage(conductor),
        WeakEvidenceStage(conductor),
        SemanticReuseStage(conductor),
        LlmRewriteStage(conductor),
    ]


def describe_budgets() -> list[dict]:
    """从各工序常量读出预算表（不手抄数字）。"""
    return [
        {
            "stage": RetryStage.name,
            "max_items": RETRY_MAX_SUB_QUERIES,
        },
        {
            "stage": QueryVariantStage.name,
            "max_gaps": VARIANT_MAX_GAPS,
            "max_variants": VARIANT_MAX_VARIANTS,
        },
        {
            "stage": WeakEvidenceStage.name,
            "max_similarity": WEAK_EVIDENCE_MAX_SIMILARITY,
            "timeout_s": WEAK_EVIDENCE_TIMEOUT_S,
        },
        {
            "stage": SemanticReuseStage.name,
            "max_gaps": SEMANTIC_REUSE_MAX_GAPS,
            "max_evidence": SEMANTIC_REUSE_MAX_EVIDENCE,
            "min_similarity": SEMANTIC_REUSE_MIN_SIMILARITY,
            "timeout_s": SEMANTIC_REUSE_TIMEOUT_S,
        },
        {
            "stage": LlmRewriteStage.name,
            "max_gaps": LLM_REWRITE_MAX_GAPS,
            "max_concurrency": LLM_REWRITE_MAX_CONCURRENCY,
            "max_queries": LLM_REWRITE_MAX_QUERIES,
            "timeout_s": LLM_REWRITE_TIMEOUT_S,
            "total_timeout_s": LLM_REWRITE_TOTAL_TIMEOUT_S,
            "max_tokens": LLM_REWRITE_MAX_TOKENS,
        },
    ]
