"""GPT Researcher 的研究执行工序。

本模块提供 ResearchConductor 类，负责管理与协调研究流程，
包括查询规划、网络搜索与上下文汇聚。
"""

import asyncio
import logging
import os
import random
import re
import time
from contextvars import ContextVar
from uuid import uuid4

import json_repair

from ..actions.query_processing import get_search_results, plan_research_outline
from ..context.model import FacetStatus, Origin, Purpose
from ..events import EventKind, get_event_bus_for
from ..tools.adapters.memory import MemoryRecallTool, MemoryWriteTool
from ..tools.adapters.search import SearchTool
from ..tools.contract import ToolCall
from ..tools.executor import RunContext, ToolExecutor
from ..tools.model_gateway import ModelGateway, ModelTier
from ..tools.registry import (
    RetrieverSpec,
    is_mcp_retriever,
    retriever_caps,
    retriever_name,
)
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
from ..context.session_reuse import (
    build_reused_source,
    find_conflict,
    reuse_source_key,
    select_reuse_candidates,
)
from ..document import DocumentLoader, LangChainDocumentLoader, OnlineDocumentLoader
from ..memory.episodic import RunSnapshot
from ..retrieval.multi_source import MultiSourceOrchestrator
from ..utils.enum import ReportSource, ReportType
from ..utils.logging_config import get_task_json_handler
from .recovery import WorkingMemorySettings


def _wm_settings(researcher) -> WorkingMemorySettings:
    """取研究者已建好的开关对象；测试里的假研究者没有 run_ctx 时按 cfg 现算。"""
    run_ctx = getattr(researcher, "run_ctx", None)
    wm = getattr(run_ctx, "wm", None)
    if isinstance(wm, WorkingMemorySettings):
        return wm
    return WorkingMemorySettings.from_cfg(getattr(researcher, "cfg", None))


# plan/62：按 asyncio 子任务隔离的检索错误桶（None = 未开启工作记忆）
_RETRIEVAL_ERRORS: ContextVar[list[dict] | None] = ContextVar(
    "gptr_retrieval_errors", default=None
)


def _summarize_retrieval_error(err: dict) -> str:
    status = err.get("status")
    if status:
        return f"HTTP{status}"
    return str(err.get("type") or "Unknown")[:50]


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


_PLAN_COVERAGE_PROMPT = """你是研究计划的覆盖检查器。给定原始任务和已生成的子查询，请：
1. 只把原始任务拆成最小必需方面，每个方面写成一句可回答的问题。方面只能来自原始任务的文字和它的直接展开；子查询只用于第 2 步的覆盖判断，不得作为方面内容的来源。方面里不得出现原始任务没有提到的具体事物（具体的项目、产品、业务、事件、地点、机构、数字或专有名称）。每个方面只问一件事；原始任务里有并列的多件事，就拆成多条方面。
   【规则 A，具体信息各自成条】原始任务里的每个具体信息需求（数量、时间、名称、来源、名单、条件）必须各自成为一条方面；原始任务同时要求比较、评估、建议或流程时，另加一条专门问这项比较或评估的方面，不得把具体信息合并进去或替换掉。
   【规则 B，问资料状态的问法要展开】原始任务问的是某项信息有没有被资料说清楚或公开（问的是资料的状态，不是事实本身）时，保留这条问法，另拆一条问它指向的具体信息是什么、有哪些；原始任务问的是某件事本身是否成立时，不额外拆。
   【规则 C，不新增具体事物；它高于规则 B】按规则 B 另拆的那条，只能沿用原始任务里已经出现的说法，不得引入新事物；原始任务已经直接写明某项具体信息时，不再为它另拆“具体是什么”。
   每个方面必须自包含：读者不看原任务也能知道在问谁/什么；不要强行套某类模板；
2. 判断每条子查询覆盖了哪些方面；
3. 对没有被子查询覆盖的方面，给出最多 2 条补充子查询；不要重复已有子查询；
   每个未覆盖方面都必须落到某条补充子查询上，不要留空。

只输出 JSON，不要解释：
{
  "facets": [{"text": "<方面问题原文>", "keywords": ["<关键词>"]}],
  "coverage": [{"facet_index": 0, "covered_by": [1, 2]}],
  "supplements": [{"facet_indexes": [2], "query": "..."}]
}
facet_index 从 0 开始；covered_by 是子查询编号（从 1 开始）。"""

_FACET_MAX_CHARS = 120
_FACET_MAX_COUNT = 12
_KEYWORD_MAX_COUNT = 8
_SUPPLEMENT_MAX = 2
# plan/68：覆盖检查等待上限。报告 99 实测成功跑 15.2–41.5s，60s 在 16 个 on 跑里
# 掐掉 4 个（思考模型尾部延迟，非并发问题）；120s ≈ 已见成功最大值的 3 倍，
# 超时样本的真实耗时未知，赌输了由 plan/68 主判据拦截回滚。回滚：改回 60。
_PLAN_COVERAGE_TIMEOUT_S = 120
# plan/71：计划覆盖调用与核对调用共用 65536 输出上限（思考模型 8192 会被思考吃满、正文为空）。
_PLAN_COVERAGE_MAX_TOKENS = 65536


def _normalize_query_text(text: str) -> str:
    """查询归一化：去空白与常见标点，用于"方面原文是否已是现有查询"的判等。"""
    return re.sub(r"[\s，。、；;：:？?！!（）()《》\"'“”‘’\-—_.·]+", "", text or "")


def _sanitize_facet_text(text: str) -> tuple[str, str]:
    """源头把关：方面过长先按问句取首段，仍超长截到上限；返回 (文本, 原因)。"""
    text = (text or "").strip()
    if len(text) <= _FACET_MAX_CHARS:
        return text, ""
    first = re.split(r"[？?；;]", text)[0].strip()
    if first and len(first) <= _FACET_MAX_CHARS:
        return first, "truncated"
    return text[:_FACET_MAX_CHARS], "truncated"


def _is_usable_facet_text(text: str) -> bool:
    """方面原文能否当查询：非空且不只剩标点（不做任何词表/指代预判）。"""
    return bool(_normalize_query_text(text))


def _text_bigrams(text: str) -> set[str]:
    text = re.sub(r"\s+", "", text or "")
    return {text[i : i + 2] for i in range(max(0, len(text) - 1))}


def _is_duplicate_query(candidate: str, existing: list[str], threshold: float = 0.8) -> bool:
    cand = _text_bigrams(candidate)
    if not cand:
        return True
    for other in existing:
        other_grams = _text_bigrams(other)
        if not other_grams:
            continue
        overlap = len(cand & other_grams) / max(1, len(cand | other_grams))
        if overlap >= threshold:
            return True
    return False


def _fallback_facets(query: str) -> list[FacetStatus]:
    """LLM 覆盖检查失败时的规则降级：按问句切分方面（补充由兜底层统一生成）。"""
    parts = [p.strip() for p in re.split(r"[？?；;]", query or "") if p.strip()]
    if not parts:
        parts = [(query or "").strip()]
    facets: list[FacetStatus] = []
    for text in parts:
        if len(facets) >= _FACET_MAX_COUNT:
            break
        clean, reason = _sanitize_facet_text(text)
        if not clean:
            continue
        facets.append(FacetStatus(facet_id=len(facets) + 1, text=clean, reason=reason))
    return facets


def _backfill_supplements(
    facets: list[FacetStatus],
    planned_sub_queries: list[str],
    supplements: list[str],
) -> list[str]:
    """plan/65 r2 通用兜底：未覆盖方面直接用**方面原文**当补充查询。

    不识别年份/指标/实体，不设任何词表；补不齐的交给账本与报告声明。
    返回兜底原因列表。
    """
    reasons: list[str] = []
    planned_norm = {_normalize_query_text(q) for q in planned_sub_queries}
    supplement_norm = {_normalize_query_text(q) for q in supplements}
    for facet in facets:
        if facet.covered_by or facet.status == "supplemented":
            continue
        candidate = facet.text.strip()
        if not _is_usable_facet_text(candidate):
            facet.reason = facet.reason or "no_candidate"
            reasons.append("no_candidate")
            continue
        norm = _normalize_query_text(candidate)
        if norm in planned_norm:
            # 方面原文与某条计划查询等价：链接过去，不新增查询。
            for index, query in enumerate(planned_sub_queries):
                if _normalize_query_text(query) == norm:
                    facet.covered_by = [index + 1]
                    facet.status = "covered"
                    reasons.append("linked_existing")
                    break
            continue
        if norm in supplement_norm:
            facet.status = "supplemented"
            facet.supplement_queries.append(candidate)
            reasons.append("linked_existing")
            continue
        if len(supplements) >= _SUPPLEMENT_MAX:
            facet.reason = facet.reason or "cap"
            reasons.append("cap")
            continue
        supplements.append(candidate)
        supplement_norm.add(norm)
        facet.status = "supplemented"
        facet.supplement_queries.append(candidate)
        reasons.append("backfilled")
    return reasons


def _parse_plan_coverage(
    raw: str, planned_sub_queries: list[str]
) -> tuple[list[FacetStatus], list[str], list[str], int] | None:
    """解析覆盖检查 JSON；结构不合法时返回 None（由调用方降级）。

    返回 (facets, supplements, backfill_reasons, dropped_facets)。
    """
    try:
        parsed = json_repair.loads(raw)
    except Exception:
        return None
    if not isinstance(parsed, dict):
        return None
    raw_facets = parsed.get("facets")
    if not isinstance(raw_facets, list) or not raw_facets:
        return None

    facets: list[FacetStatus] = []
    dropped = 0
    for item in raw_facets:
        if not isinstance(item, dict):
            continue
        text = str(item.get("text") or "").strip()
        if not text:
            continue
        if len(facets) >= _FACET_MAX_COUNT:
            dropped += 1
            continue
        text, trunc_reason = _sanitize_facet_text(text)
        if not text:
            continue
        keywords = [
            str(k).strip()
            for k in (item.get("keywords") or [])
            if str(k).strip()
        ]
        kw_reason = ""
        if len(keywords) > _KEYWORD_MAX_COUNT:
            keywords = keywords[:_KEYWORD_MAX_COUNT]
            kw_reason = "keywords_cap"
        facets.append(
            FacetStatus(
                facet_id=len(facets) + 1,
                text=text,
                keywords=keywords,
                reason=trunc_reason or kw_reason,
            )
        )
    if not facets:
        return None

    coverage = parsed.get("coverage")
    if isinstance(coverage, list):
        for entry in coverage:
            if not isinstance(entry, dict):
                continue
            try:
                index = int(entry.get("facet_index"))
            except (TypeError, ValueError):
                continue
            if not 0 <= index < len(facets):
                continue
            covered: list[int] = []
            for value in entry.get("covered_by") or []:
                try:
                    query_id = int(value)
                except (TypeError, ValueError):
                    continue
                if 1 <= query_id <= len(planned_sub_queries):
                    covered.append(query_id)
            facets[index].covered_by = sorted(set(covered))
            facets[index].status = "covered" if covered else "uncovered"

    uncovered = {i for i, f in enumerate(facets) if not f.covered_by}
    supplements: list[str] = []
    for item in parsed.get("supplements") or []:
        if not isinstance(item, dict):
            continue
        query = str(item.get("query") or "").strip()
        if not query:
            continue
        indexes: list[int] = []
        for value in item.get("facet_indexes") or []:
            try:
                index = int(value)
            except (TypeError, ValueError):
                continue
            if index in uncovered:
                indexes.append(index)
        if not indexes:
            continue
        if _is_duplicate_query(query, planned_sub_queries + supplements):
            continue
        supplements.append(query)
        for index in indexes:
            facets[index].status = "supplemented"
            facets[index].supplement_queries.append(query)
        if len(supplements) >= _SUPPLEMENT_MAX:
            break

    backfill_reasons = _backfill_supplements(facets, planned_sub_queries, supplements)
    if dropped:
        backfill_reasons.append("facets_cap")
    return facets, supplements, backfill_reasons, dropped


class ResearchConductor:
    """管理与协调研究流程。

    该类负责主要研究工作流，包括规划研究查询、执行网络搜索、
    管理 MCP 检索器，以及从各类来源汇聚上下文。

    Attributes:
        researcher: 所属的 GPTResearcher 实例。
        logger: 用于记录研究事件的 logger。
        json_handler: JSON 日志处理器。
    """

    def __init__(self, researcher):
        """初始化 ResearchConductor。

        Args:
            researcher: 拥有该执行器的 GPTResearcher 实例。
        """
        self.researcher = researcher
        self.logger = logging.getLogger('research')
        self.json_handler = get_task_json_handler()
        self._run_id = ""
        self._memory_docs: list = []
        # plan/49：复合题缺口（来自 RecallResult.gaps）注入研究上下文，避免编造。
        self._memory_gaps: list = []
        # 多源（MCP）检索编排：策略/缓存/冗余判定自 M5 起剥离到 retrieval 层，
        # 权威实例挂在 researcher 上（GPTResearcher.multi_source），此处不另建

    def _is_top_level(self) -> bool:
        if getattr(self.researcher, "_memory_is_sub_research", False):
            return False
        return not getattr(self.researcher, "parent_query", "")

    def _events(self):
        return get_event_bus_for(self.researcher)

    def _span_parent(self) -> str:
        return getattr(self.researcher, "parent_query", "") or ""

    def _tool_context(self, query_domains: list | None = None) -> RunContext:
        ctx = RunContext.from_researcher(self.researcher)
        if query_domains is not None:
            ctx.query_domains = list(query_domains)
        return ctx

    def _tool_executor(self) -> ToolExecutor:
        return getattr(self.researcher, "tool_executor", None) or ToolExecutor(
            self._events()
        )

    async def _run_memory_tool(self, tool, args: dict):
        result = await self._tool_executor().run(
            tool,
            ToolCall(tool=tool.name, args=args),
            self._tool_context(),
        )
        if result.status.value == "not_configured":
            return result
        if result.status.value == "failed":
            raise RuntimeError(result.error or f"{tool.name} 失败")
        return result

    async def _recall_memory(self) -> None:
        """顶层研究开始时召回一次情景记忆，并入账为 Origin.MEMORY。"""
        self._run_id = uuid4().hex
        self._memory_docs = []
        self._memory_gaps = []
        manager = getattr(self.researcher, "episodic_memory", None)
        if manager is None or not self._is_top_level():
            return
        try:
            async with self._events().span("memory.recall", parent=self._span_parent()):
                outcome = await self._run_memory_tool(
                    MemoryRecallTool(), {"query": self.researcher.query}
                )
            if outcome.status.value == "not_configured":
                return
            result = outcome.raw
            documents = list(outcome.items or [])
        except Exception as exc:
            self.logger.warning("情景记忆召回失败（已忽略）：%s", exc)
            self._trace_memory_error("recall.manager", exc)
            return
        self._memory_gaps = list(getattr(result, "gaps", []) or [])
        if not documents:
            return
        added = self.researcher.research_context.observe(
            documents, origin=Origin.MEMORY
        )
        self._memory_docs = added or documents

    def _prefix_memory(self, data):
        """把记忆块放在最终上下文之前；记忆缺失的子问题以"缺口说明"提示，避免编造。"""
        gap_note = ""
        if self._memory_gaps:
            items = "；".join(str(g)[:120] for g in self._memory_gaps[:5])
            gap_note = (
                "记忆缺口：长期记忆中没有以下问题的可用信息："
                f"{items}。\n"
                "回答要求：1) 开头先用一行说明本次能回答哪些部分、哪些部分记忆中没有；"
                "2) 对缺失部分给出建议的查证方向（应查哪类官方来源或口径），"
                "但不要编造具体事实。"
            )
        if not self._memory_docs and not gap_note:
            return data
        parts = []
        if self._memory_docs:
            parts.append(format_context_items(self._memory_docs))
        if gap_note:
            parts.append(gap_note)
        memory_text = "\n\n".join(parts)
        if isinstance(data, list):
            return [memory_text, *data]
        if isinstance(data, str):
            return f"{memory_text}\n\n{data}" if data else memory_text
        return data

    async def _write_episodic_memory(
        self, context_text: str, source_urls: list[str] | None = None
    ) -> None:
        """顶层研究收尾写一条情景记忆；无来源或非顶层时跳过。"""
        manager = getattr(self.researcher, "episodic_memory", None)
        if manager is None or not self._is_top_level():
            return
        if source_urls is None:
            source_urls = [
                document.url
                for document in self.researcher.research_context.sources
                if document.origin != Origin.MEMORY and document.url
            ]
        normalized_urls: list[str] = []
        for url in source_urls:
            if url and url not in normalized_urls:
                normalized_urls.append(url)
        if not normalized_urls:
            return
        snapshot = RunSnapshot(
            run_id=self._run_id,
            query=self.researcher.query,
            sub_queries=[
                entry.text
                for entry in self.researcher.research_context.state.sub_queries
            ],
            context_text=context_text,
            source_urls=normalized_urls[:10],
            report_type=self.researcher.report_type,
            report_source=self.researcher.report_source,
        )
        try:
            async with self._events().span("memory.write", parent=self._span_parent()):
                await self._run_memory_tool(MemoryWriteTool(), {"snapshot": snapshot})
        except Exception as exc:
            self.logger.warning("情景记忆写入失败（已忽略）：%s", exc)
            self._trace_memory_error(
                "write.manager", exc, run_id=self._run_id
            )

    def _trace_memory_error(self, stage: str, exc: Exception, **extra) -> None:
        handler = self.json_handler
        if handler is None:
            return
        try:
            handler.log_event(
                "memory.error",
                {
                    "stage": stage,
                    "error": str(exc),
                    "error_type": type(exc).__name__,
                    **extra,
                },
            )
        except Exception:
            pass

    """
    在批量检索前先做一次「预热搜索」：只用 self.researcher.retrievers[0] 对原查询
    真实检索一次，把结果作为规划提示词的参考，再返回一组子查询列表
    （MCP 是唯一检索器时跳过 LLM，直接返回原查询）。
    调用方是 _get_context_by_web_search 与 _get_context_by_vectorstore，二者都把
    返回值当作「接下来要分别检索的问题清单」。
    注意它不是零副作用的规划：这次检索会真实发起网络请求或 MCP 工具调用并计入成本；
    即使随后走向量库检索路径，这里也会先用第一个检索器真实检索一次。
    """
    async def _check_plan_coverage(
        self, query: str, planned_sub_queries: list[str]
    ) -> tuple[list[FacetStatus], list[str], dict]:
        """plan/65 r2：一次 FAST_LLM 覆盖检查；失败也走方面原文兜底并记三态账。"""
        cfg = self.researcher.cfg
        prompt = (
            f"{_PLAN_COVERAGE_PROMPT}\n\n原始任务：{query}\n"
            f"已生成子查询（编号从 1 开始）：\n"
            + "\n".join(
                f"{i + 1}. {q}" for i, q in enumerate(planned_sub_queries)
            )
        )
        started = time.monotonic()
        gateway = getattr(self.researcher, "gateway", None)
        cost_callback = None
        if not isinstance(gateway, ModelGateway):
            gateway = ModelGateway(cfg, events=None)
            cost_callback = getattr(self.researcher, "add_costs", None)
        try:
            async with get_event_bus_for(self.researcher).span(
                "plan.coverage",
                parent=getattr(self.researcher, "parent_query", "") or "",
            ):
                outcome = await asyncio.wait_for(
                    gateway.text(
                        ModelTier.FAST,
                        [{"role": "user", "content": prompt}],
                        purpose="plan.coverage",
                        model=cfg.fast_llm_model,
                        llm_provider=cfg.fast_llm_provider,
                        temperature=0.2,
                        max_tokens=_PLAN_COVERAGE_MAX_TOKENS,
                        llm_kwargs=cfg.llm_kwargs,
                        cost_callback=cost_callback,
                    ),
                    timeout=_PLAN_COVERAGE_TIMEOUT_S,
                )
        except Exception as exc:
            elapsed = round(time.monotonic() - started, 1)
            self.logger.warning(
                f"计划覆盖检查失败（{elapsed}s），降级规则方面并兜底补充："
                f"{type(exc).__name__}: {exc}"
            )
            facets = _fallback_facets(query)
            supplements: list[str] = []
            reasons = _backfill_supplements(facets, planned_sub_queries, supplements)
            meta = {
                "source": "fallback",
                "measured": False,
                "seconds": elapsed,
                "error": f"{type(exc).__name__}",
                "backfill_reasons": ["check_failed"] + reasons,
                "dropped_facets": 0,
            }
            return facets, supplements, meta
        if not outcome.ok:
            elapsed = round(time.monotonic() - started, 1)
            error_type = outcome.error_type or "RuntimeError"
            self.logger.warning(
                f"计划覆盖检查失败（{elapsed}s），降级规则方面并兜底补充："
                f"{error_type}: {outcome.reason}"
            )
            facets = _fallback_facets(query)
            supplements = []
            reasons = _backfill_supplements(facets, planned_sub_queries, supplements)
            meta = {
                "source": "fallback",
                "measured": False,
                "seconds": elapsed,
                "error": error_type,
                "backfill_reasons": ["check_failed"] + reasons,
                "dropped_facets": 0,
            }
            return facets, supplements, meta
        response = outcome.text
        parsed = _parse_plan_coverage(response, planned_sub_queries)
        elapsed = round(time.monotonic() - started, 1)
        if parsed is None:
            self.logger.warning("计划覆盖检查 JSON 不合法，降级规则方面并兜底补充")
            facets = _fallback_facets(query)
            supplements = []
            reasons = _backfill_supplements(facets, planned_sub_queries, supplements)
            meta = {
                "source": "fallback",
                "measured": False,
                "seconds": elapsed,
                "error": "parse_failed",
                "backfill_reasons": ["parse_failed"] + reasons,
                "dropped_facets": 0,
            }
            return facets, supplements, meta
        facets, supplements, reasons, dropped = parsed
        self.logger.info(
            "计划覆盖检查耗时 %.1fs：方面 %d，补充 %d",
            elapsed,
            len(facets),
            len(supplements),
        )
        meta = {
            "source": "llm",
            "measured": True,
            "seconds": elapsed,
            "error": "",
            "backfill_reasons": reasons,
            "dropped_facets": dropped,
        }
        return facets, supplements, meta

    async def plan_research(self, query, query_domains=None):
        """做一次首检索器预热搜索，并返回后续逐个检索用的子查询列表。
        Args:
            query: 原始查询
        Returns:
            查询列表
        """
        events = self._events()
        events.emit(
            EventKind.PROGRESS,
            "planning_research",
            f"🌐 正在浏览网络，以进一步了解任务：{query}……",
            verbose_only=False,
        )

        async with events.span("plan.warmup_search", parent=self._span_parent()):
            search_results = await get_search_results(
                query,
                self.researcher.retrievers[0],
                query_domains,
                researcher=self.researcher,
                max_results=self.researcher.cfg.max_search_results_per_query,
            )
        self.logger.info(f"已获得初始搜索结果：{len(search_results)} 条")

        events.emit(
            EventKind.PROGRESS,
            "planning_research",
            "🤔 正在规划研究策略与子任务……",
            verbose_only=False,
        )

        retriever_names = [retriever_name(r) for r in self.researcher.retrievers]
        # 去掉重复日志——该信息将统一在 conduct_research 中记录一次

        # 生成大纲，同时传入原始查询，预热搜索结果，角色提示词，配置
        async with events.span("plan.sub_queries", parent=self._span_parent()):
            outline = await plan_research_outline(
                query=query,
                search_results=search_results,
                agent_role_prompt=self.researcher.role,
                cfg=self.researcher.cfg,
                parent_query=self.researcher.parent_query,
                report_type=self.researcher.report_type,
                # 调用花费记账
                cost_callback=self.researcher.add_costs,
                # 检索器类名列表
                retriever_names=retriever_names,  # Pass retriever names for MCP optimization
                **self.researcher.kwargs
            )
        self.logger.info(f"研究大纲已规划：{outline}")
        return outline

    async def conduct_research(self):
        """运行 GPT Researcher 执行研究"""
        if self.json_handler:
            self.json_handler.update_content("query", self.researcher.query)
        
        self.logger.info(f"开始研究查询：{self.researcher.query}")
        
        # 在研究开始时记录当前启用的检索器
        retriever_names = [retriever_name(r) for r in self.researcher.retrievers]
        self.logger.info(f"启用的检索器：{retriever_names}")
        
        # 注意：这里刻意不清空 visited_urls。它可能由父研究者共享
        # （例如详细报告会把已积累的 URL 传给每个子主题研究者），
        # 以免已经抓取过的 URL 被重复拉取。
        research_data = []
        await self._recall_memory()

        events = self._events()
        events.progress(
            "starting_research",
            f"🔍 正在启动研究任务：“{self.researcher.query}”……",
        )
        events.progress("agent_generated", self.researcher.agent)

        # 智能体/角色选择只由 GPTResearcher.conduct_research 负责（含 _log_event 埋点），
        # 本方法经其调用，进入时必然已就绪——不再重复 choose_agent 分支（M5 清理）

        # 检查是否配置了 MCP 检索器
        has_mcp_retriever = any(is_mcp_retriever(r) for r in self.researcher.retrievers)
        if has_mcp_retriever:
            self.logger.info("已配置 MCP 检索器，将用于标准研究流程")

        # 根据来源类型执行研究
        if self.researcher.source_urls:
            self.logger.info("使用提供的来源 URL")
            research_data = await self._get_context_by_urls(self.researcher.source_urls)
            if research_data and len(research_data) == 0:
                events.progress(
                    "answering_from_memory",
                    "🧐 未能从提供的来源中找到相关上下文……",
                )
            if self.researcher.complement_source_urls:
                self.logger.info("正在补充网络搜索")
                additional_research = await self._get_context_by_web_search(self.researcher.query, [], self.researcher.query_domains)
                research_data += ' '.join(additional_research)
        elif self.researcher.report_source == ReportSource.Web.value:
            self.logger.info("使用所有已配置的检索器进行网络搜索")
            research_data = await self._get_context_by_web_search(self.researcher.query, [], self.researcher.query_domains)
        elif self.researcher.report_source == ReportSource.Local.value:
            self.logger.info("使用本地搜索")
            document_data = await DocumentLoader(self.researcher.cfg.doc_path).load()
            self.logger.info(f"已加载 {len(document_data)} 个文档")
            if self.researcher.vector_store:
                self.researcher.vector_store.load(document_data)

            research_data = await self._get_context_by_web_search(self.researcher.query, document_data, self.researcher.query_domains)
        # 混合搜索：同时包含本地文档与网络来源
        elif self.researcher.report_source == ReportSource.Hybrid.value:
            if self.researcher.document_urls:
                document_data = await OnlineDocumentLoader(self.researcher.document_urls).load()
            else:
                document_data = await DocumentLoader(self.researcher.cfg.doc_path).load()
            if self.researcher.vector_store:
                self.researcher.vector_store.load(document_data)
            # 本地文档与网络两条链路互相独立，因此并发执行；
            # visited_urls 仍会在两者间去重。
            docs_context, web_context = await asyncio.gather(
                self._get_context_by_web_search(self.researcher.query, document_data, self.researcher.query_domains),
                self._get_context_by_web_search(self.researcher.query, [], self.researcher.query_domains),
            )
            research_data = self.researcher.prompt_family.join_local_web_documents(docs_context, web_context)
        elif self.researcher.report_source == ReportSource.Azure.value:
            from ..document.azure_document_loader import AzureDocumentLoader
            azure_loader = AzureDocumentLoader(
                container_name=os.getenv("AZURE_CONTAINER_NAME"),
                connection_string=os.getenv("AZURE_CONNECTION_STRING")
            )
            azure_files = await azure_loader.load()
            document_data = await DocumentLoader(azure_files).load()  # Reuse existing loader
            research_data = await self._get_context_by_web_search(self.researcher.query, document_data)
            
        elif self.researcher.report_source == ReportSource.LangChainDocuments.value:
            langchain_documents_data = await LangChainDocumentLoader(
                self.researcher.documents
            ).load()
            if self.researcher.vector_store:
                self.researcher.vector_store.load(langchain_documents_data)
            research_data = await self._get_context_by_web_search(
                self.researcher.query, langchain_documents_data, self.researcher.query_domains
            )
        elif self.researcher.report_source == ReportSource.LangChainVectorStore.value:
            research_data = await self._get_context_by_vectorstore(self.researcher.query, self.researcher.vector_store_filter)

        # 对来源进行排序与筛选
        self.researcher.research_context.set_result(research_data)
        if self.researcher.cfg.curate_sources:
            self.logger.info("正在筛选来源")
            curated = await self.researcher.research_context.trust_curate(
                self.researcher.query, research_data
            )
            # curate_sources() 返回带 Title/Content/Source 键的 List[dict]。
            # 统一转为 str，避免下游代码（如 "\n".join、.split()、len()）
            # 因 researcher.context 不是字符串而报错。
            if isinstance(curated, list):
                self.researcher.research_context.set_result("\n\n".join(
                    "Title: {title}\nContent: {content}\nSource: {source}".format(
                        title=s.get("Title", ""),
                        content=s.get("Content", ""),
                        source=s.get("Source", ""),
                    ) if isinstance(s, dict) else str(s)
                    for s in curated
                ))
            else:
                self.researcher.research_context.set_result(curated)

        memory_free = self.researcher.research_context.text_view()
        if self._memory_docs:
            self.researcher.research_context.set_result(
                self._prefix_memory(memory_free)
            )
        await self._write_episodic_memory(memory_free)

        events.progress(
            "research_step_finalized",
            f"研究步骤已完成。\n💸 研究总费用：${self.researcher.get_costs()}",
        )
        if self.researcher.verbose and self.json_handler:
            self.json_handler.update_content("costs", self.researcher.get_costs())
            self.json_handler.update_content("context", self.researcher.context)

        self.logger.info(f"研究完成。上下文大小：{len(str(self.researcher.context))}")
        return self.researcher.context

    async def _get_context_by_urls(self, urls):
        """抓取并压缩给定 URL 的上下文"""
        self.logger.info(f"正在从 URL 获取上下文：{urls}")
        
        new_search_urls = await self._get_new_urls(urls)
        self.logger.info(f"待处理的新 URL：{new_search_urls}")

        scraped_content = await self.researcher.scraper_manager.browse_urls(new_search_urls)
        self.logger.info(f"已从 {len(scraped_content)} 个 URL 抓取内容")

        if self.researcher.vector_store:
            self.researcher.vector_store.load(scraped_content)

        scoped = self.researcher.research_context.observe_scoped(scraped_content)
        assembly = await self.researcher.research_context.recall(
            self.researcher.query, purpose=Purpose.SUB_QUERY, items=scoped
        )
        return format_context_items(assembly.items, top_n=DEFAULT_WEB_MAX_RESULTS)

    # 其他方法可参照此方式补充日志……

    """
    面向用户自带向量库的来源路径：先调用 plan_research 生成子查询，并（非子主题报告时）
    把原查询追加进去，再对每个查询并发走向量库做相似内容压缩，返回逐条查询的上下文列表。
    调用方是 conduct_research 的 LangChainVectorStore 分支，返回值直接赋给
    researcher.context，之后由 write_report 消费。
    注意两点：plan_research 内部会先用第一个检索器真实检索一次；这里返回的是
    未拼接的列表，而不是单个上下文字符串。
    """
    async def _get_context_by_vectorstore(self, query, filter: dict | None = None):
        """
        用向量库为每个子查询取上下文并返回列表；子查询生成阶段会先做一次真实检索。
        Returns:
            context: 上下文列表
        """
        self.logger.info(f"开始向量库搜索，查询：{query}")
        context = []
        # 生成子查询（包含原始查询）
        sub_queries = await self.plan_research(query)
        # 若非子研究者，则把原始查询也加入研究，以获得更好结果
        if self.researcher.report_type != "subtopic_report":
            sub_queries.append(query)

        if getattr(self.researcher, "episodic_memory", None) is not None:
            for sub_query in sub_queries:
                self.researcher.research_context.record_sub_query(sub_query)

        self._events().progress(
            "subqueries",
            f"🗂️ 我将基于以下查询开展研究：{sub_queries}……",
            data=sub_queries,
        )

        # 使用 asyncio.gather 异步处理各子查询
        context = await asyncio.gather(
            *[
                self._process_sub_query_with_vectorstore(sub_query, filter)
                for sub_query in sub_queries
            ]
        )
        return context

    async def _get_context_by_web_search(self, query, scraped_data: list | None = None, query_domains: list | None = None):
        """
        通过搜索查询并抓取结果来生成研究任务的上下文
        scraped_data：已经拿到手的语料列表
        Returns:
            context: 上下文列表
        """
        self.logger.info(f"开始网络搜索，查询：{query}")
        
        if scraped_data is None:
            scraped_data = []
        if query_domains is None:
            query_domains = []

        # MCP 缓存填充已剥离到多源编排器（加锁，并发轮次只填充一次）
        async with self._events().span("mcp.warmup", parent=self._span_parent()):
            await self.researcher.multi_source.ensure_cache(query)

        # 生成子查询（包含原始查询）
        sub_queries = await self.plan_research(query, query_domains)
        self.logger.info(f"已生成子查询：{sub_queries}")

        settings = _wm_settings(self.researcher)
        ledger_enabled = settings.ledger
        plan_coverage_enabled = settings.plan_coverage
        if ledger_enabled and plan_coverage_enabled:
            facets, supplements, cov_meta = await self._check_plan_coverage(
                query, sub_queries
            )
            self.researcher.research_context.set_facets(facets)
            self.researcher.research_context.record_plan_coverage_meta(
                source=cov_meta["source"],
                measured=cov_meta["measured"],
                seconds=cov_meta["seconds"],
                error=cov_meta["error"],
                backfill_reasons=cov_meta["backfill_reasons"],
                dropped_facets=cov_meta["dropped_facets"],
                supplement_count=len(supplements),
            )
            if supplements:
                sub_queries.extend(supplements)
                self.logger.info(f"计划覆盖补充子查询：{supplements}")

        # 若非子研究者，则把原始查询也加入研究，以获得更好结果
        if self.researcher.report_type != "subtopic_report":
            sub_queries.append(query)

        if getattr(self.researcher, "episodic_memory", None) is not None:
            for sub_query in sub_queries:
                self.researcher.research_context.record_sub_query(sub_query)

        self._events().progress(
            "subqueries",
            f"🗂️ 我将基于以下查询开展研究：{sub_queries}……",
            data=sub_queries,
        )

        # 使用 asyncio.gather 异步处理各子查询（plan/94：先按会话复用上一轮证据）
        try:
            context = await self._collect_sub_query_contexts(
                sub_queries, scraped_data, query_domains, ledger_enabled
            )
            settings = _wm_settings(self.researcher)
            retry_enabled = settings.retry
            ledger_enabled = settings.ledger
            if ledger_enabled and retry_enabled:
                async with self._events().span(
                    "recovery.retry", parent=self._span_parent()
                ):
                    states = {
                        q.text: q
                        for q in self.researcher.research_context.state.sub_queries
                    }
                    retries = _plan_retry_sub_queries(sub_queries, states, max_retries=3)
                    for index, sub_query in retries:
                        retry_context = await self._process_sub_query(
                            sub_query, scraped_data, query_domains
                        )
                        if retry_context:
                            context[index] = retry_context
                    if retries:
                        self.logger.info(f"工作记忆补查：{len(retries)} 个子查询")
            variants_enabled = settings.query_variants
            if ledger_enabled and variants_enabled:
                async with self._events().span(
                    "recovery.variants", parent=self._span_parent()
                ):
                    states = {
                        q.text: q
                        for q in self.researcher.research_context.state.sub_queries
                    }
                    core_query = self.researcher.research_context.state.core_query
                    variant_retries = _plan_variant_retries(
                        sub_queries, states, core_query, max_gaps=3
                    )
                    for index, sub_query, variants in variant_retries:
                        for variant in variants:
                            current = {
                                q.text: q
                                for q in self.researcher.research_context.state.sub_queries
                            }.get(sub_query)
                            if (
                                current is None
                                or current.zero_reason != "no_evidence"
                                or current.attempts >= 3
                            ):
                                break
                            current.variant_queries.append(variant)
                            retry_context = await self._process_sub_query(
                                sub_query,
                                scraped_data,
                                query_domains,
                                state_text=sub_query,
                                search_query=variant,
                            )
                            if retry_context:
                                context[index] = retry_context
                                break
                    if variant_retries:
                        self.logger.info(
                            f"工作记忆查询变体补查：{len(variant_retries)} 个缺口"
                        )
            if ledger_enabled:
                context = await self._apply_gap_recovery(
                    sub_queries, context, scraped_data, query_domains
                )
            if ledger_enabled and plan_coverage_enabled:
                self.researcher.research_context.derive_facet_evidence()
            self.logger.info(f"已从 {len(context)} 个子查询收集上下文")
            # 过滤空结果并拼接上下文
            context = [c for c in context if c]
            if context:
                combined_context = " ".join(context)
                self.logger.info(f"合并后的上下文大小：{len(combined_context)}")
                return combined_context
            return []
        except Exception as e:
            self.logger.error(f"网络搜索出错：{e}", exc_info=True)
            return []

    async def _apply_gap_recovery(
        self,
        sub_queries: list[str],
        context: list[str],
        scraped_data: list | None = None,
        query_domains: list | None = None,
    ) -> list[str]:
        """plan/97：弱证据检出 → 零模型语义复用 → 有界模型改写。"""
        context = await self._apply_weak_evidence_detection(sub_queries, context)
        context = await self._apply_semantic_gap_reuse(sub_queries, context)
        context = await self._apply_bounded_llm_rewrite(
            sub_queries, context, scraped_data, query_domains
        )
        return context

    async def _apply_weak_evidence_detection(
        self,
        sub_queries: list[str],
        context: list[str],
    ) -> list[str]:
        async with self._events().span(
            "recovery.weak_evidence", parent=self._span_parent()
        ):
            return await self._apply_weak_evidence_detection_impl(sub_queries, context)

    async def _apply_weak_evidence_detection_impl(
        self,
        sub_queries: list[str],
        context: list[str],
    ) -> list[str]:
        """plan/97：有返回来源但查询与来源切片最大余弦低于阈值时记 weak_evidence。"""
        rc = self.researcher.research_context
        cfg = getattr(self.researcher, "cfg", None)
        settings = _wm_settings(self.researcher)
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
            return context
        states = {q.text: q for q in rc.state.sub_queries}
        entries: list[tuple[int, str, object]] = []
        seen: set[str] = set()
        for index, sub_query in enumerate(sub_queries):
            entry = states.get(sub_query)
            if entry is None or sub_query in seen:
                continue
            seen.add(sub_query)
            if not entry.evidence_refs or entry.zero_reason:
                continue
            entries.append((index, sub_query, entry))
        if not entries:
            rc.set_weak_evidence_meta(meta)
            return context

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
            return context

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
            return context
        except Exception as exc:
            meta["failed_reason"] = type(exc).__name__ or "embedding_error"
            meta["seconds"] = round(time.monotonic() - started, 2)
            rc.set_weak_evidence_meta(meta)
            return context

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
        return context

    async def _apply_semantic_gap_reuse(
        self,
        sub_queries: list[str],
        context: list[str],
    ) -> list[str]:
        async with self._events().span(
            "recovery.semantic_reuse", parent=self._span_parent()
        ):
            return await self._apply_semantic_gap_reuse_impl(sub_queries, context)

    async def _apply_semantic_gap_reuse_impl(
        self,
        sub_queries: list[str],
        context: list[str],
    ) -> list[str]:
        """plan/95/97：对 no_evidence/weak_evidence 缺口用本次任务证据做零模型语义复用。"""
        rc = self.researcher.research_context
        settings = _wm_settings(self.researcher)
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
            return context
        states = {q.text: q for q in rc.state.sub_queries}
        gap_items: list[tuple[int, str, object]] = []
        seen: set[str] = set()
        for index, sub_query in enumerate(sub_queries):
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
            return context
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
            return context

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
            return context
        except Exception as exc:
            meta["failed_reason"] = type(exc).__name__ or "embedding_error"
            meta["seconds"] = round(time.time() - started, 2)
            rc.set_semantic_reuse_meta(meta)
            return context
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
        return context

    def _researcher_cost(self) -> float:
        getter = getattr(self.researcher, "get_costs", None)
        if not callable(getter):
            return 0.0
        try:
            return float(getter() or 0.0)
        except Exception:
            return 0.0

    async def _rewrite_evidence_relevance(
        self, query: str, citation_ids: list[int]
    ) -> tuple[bool | None, float]:
        """plan/97：改写结果与原缺口的相关度检查；嵌入失败返回 None（按原流程放行）。"""
        rc = self.researcher.research_context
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

    def _rollback_rewrite_evidence(self, entry, before_refs: set[int]) -> list[int]:
        """plan/97：改写结果仍为弱证据时，撤销本次新挂上的证据引用。"""
        rc = self.researcher.research_context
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

    async def _apply_bounded_llm_rewrite(
        self,
        sub_queries: list[str],
        context: list[str],
        scraped_data: list | None = None,
        query_domains: list | None = None,
    ) -> list[str]:
        async with self._events().span(
            "recovery.llm_rewrite", parent=self._span_parent()
        ):
            return await self._apply_bounded_llm_rewrite_impl(
                sub_queries, context, scraped_data, query_domains
            )

    async def _apply_bounded_llm_rewrite_impl(
        self,
        sub_queries: list[str],
        context: list[str],
        scraped_data: list | None = None,
        query_domains: list | None = None,
    ) -> list[str]:
        """plan/97/98：语义复用后仍缺的缺口，每缺口 1 次、每任务最多 3 个并行、总时限 10 秒的有界改写。"""
        rc = self.researcher.research_context
        cfg = getattr(self.researcher, "cfg", None)
        settings = _wm_settings(self.researcher)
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
            return context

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
            return context
        gap_items = gap_items[:LLM_REWRITE_MAX_GAPS]

        max_tokens = int(
            getattr(cfg, "fast_token_limit", LLM_REWRITE_MAX_TOKENS)
            or LLM_REWRITE_MAX_TOKENS
        )
        started_all = time.monotonic()
        stage_cost_before = self._researcher_cost()
        base_add_costs = getattr(self.researcher, "add_costs", None)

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
                            retry_context = await self._process_sub_query(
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
                            is_strong, score = await self._rewrite_evidence_relevance(
                                sub_query, new_ids
                            )
                            if is_strong is False:
                                self._rollback_rewrite_evidence(entry, before_refs)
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
                    self._rollback_rewrite_evidence(entry, job["before_refs"])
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

        stage_cost = max(0.0, self._researcher_cost() - stage_cost_before)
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
        return context

    async def _collect_sub_query_contexts(
        self,
        sub_queries: list[str],
        scraped_data: list | None,
        query_domains: list | None,
        ledger_enabled: bool,
    ) -> list[str]:
        async with self._events().span(
            "research.sub_queries", parent=self._span_parent()
        ):
            return await self._collect_sub_query_contexts_impl(
                sub_queries, scraped_data, query_domains, ledger_enabled
            )

    async def _collect_sub_query_contexts_impl(
        self,
        sub_queries: list[str],
        scraped_data: list | None,
        query_domains: list | None,
        ledger_enabled: bool,
    ) -> list[str]:
        """plan/94：逐子查询收集上下文；有上一轮会话证据时先匹配、能覆盖就跳过检索。"""
        reuse_state = getattr(self.researcher, "session_reuse", None)
        if not isinstance(reuse_state, dict):
            return list(
                await asyncio.gather(
                    *[
                        self._process_sub_query(sub_query, scraped_data, query_domains)
                        for sub_query in sub_queries
                    ]
                )
            )

        rc = self.researcher.research_context
        try:
            enabled = bool(reuse_state.get("enabled"))
            meta: dict = {
                "enabled": enabled,
                "source_research_id": str(reuse_state.get("source_research_id") or ""),
                "source_saved_at": str(reuse_state.get("source_saved_at") or ""),
                "skipped_reason": str(reuse_state.get("skipped_reason") or ""),
                "reused": [],
                "unique_sources": [],
                "unique_source_count": 0,
                "deduped_count": 0,
                "skipped_retrieval_count": 0,
                "unmatched_subqueries": 0,
                "conflicts": [],
            }
            reuse_active = enabled and ledger_enabled and bool(reuse_state.get("evidence"))
            if not reuse_active:
                if not ledger_enabled:
                    meta["skipped_reason"] = meta["skipped_reason"] or "ledger_off"
                meta["unmatched_subqueries"] = len(sub_queries)
                rc.set_reuse_meta(meta)
                return list(
                    await asyncio.gather(
                        *[
                            self._process_sub_query(sub_query, scraped_data, query_domains)
                            for sub_query in sub_queries
                        ]
                    )
                )

            assignments = select_reuse_candidates(
                sub_queries,
                reuse_state.get("evidence") or [],
                reuse_state.get("sub_queries") or [],
            )
            by_index = {item["query_index"]: item for item in assignments}
            results: list[str] = [""] * len(sub_queries)
            retrieved: set[int] = set()

            async def _run_retrieval(indices: list[int]) -> None:
                if not indices:
                    return
                gathered = await asyncio.gather(
                    *[
                        self._process_sub_query(
                            sub_queries[index], scraped_data, query_domains
                        )
                        for index in indices
                    ]
                )
                for index, content in zip(indices, gathered):
                    results[index] = content
                retrieved.update(indices)

            initial = [
                index
                for index in range(len(sub_queries))
                if not by_index[index]["candidates"]
            ]
            await _run_retrieval(initial)

            # 冲突检测：本轮新检索来源与已选上一轮证据同链接/同标题但内容不同 →
            # 以新检索为准，移除旧证据；子查询若因此没有可用证据，改为普通检索。
            while True:
                new_docs = [
                    doc
                    for doc in rc.sources
                    if getattr(doc, "origin", None) != Origin.PREFETCHED
                ]
                newly_empty: list[int] = []
                for index, item in by_index.items():
                    candidates = item["candidates"]
                    if not candidates:
                        continue
                    kept = []
                    for candidate in candidates:
                        conflict = find_conflict(candidate, new_docs)
                        if conflict is None:
                            kept.append(candidate)
                        else:
                            meta["conflicts"].append(
                                {
                                    "old_citation_id": candidate.get("citation_id"),
                                    "url": str(candidate.get("url") or ""),
                                    "title": str(candidate.get("title") or ""),
                                    "fetched_at": str(candidate.get("fetched_at") or ""),
                                    "new_url": conflict.get("new_url") or "",
                                    "new_title": conflict.get("new_title") or "",
                                    "reason": conflict.get("reason") or "",
                                    "query": sub_queries[index],
                                }
                            )
                    if len(kept) != len(candidates):
                        item["candidates"] = kept
                        if not kept and index not in retrieved:
                            newly_empty.append(index)
                if not newly_empty:
                    break
                await _run_retrieval(newly_empty)

            rendered_keys: set[tuple[str, str]] = set()
            unique_sources_by_key: dict[tuple[str, str], dict] = {}
            for index in range(len(sub_queries)):
                item = by_index.get(index)
                if item is None or not item["candidates"]:
                    continue
                content, records = await self._process_reused_sub_query(
                    sub_queries[index],
                    item["candidates"],
                    reuse_state,
                    query_index=index,
                    rendered_keys=rendered_keys,
                    unique_sources=unique_sources_by_key,
                )
                results[index] = content
                meta["reused"].extend(records)
                meta["skipped_retrieval_count"] += 1
            meta["unique_sources"] = list(unique_sources_by_key.values())
            meta["unique_source_count"] = len(meta["unique_sources"])
            meta["deduped_count"] = sum(
                1 for record in meta["reused"] if not record.get("rendered")
            )
            meta["unmatched_subqueries"] = sum(
                1
                for index in range(len(sub_queries))
                if not by_index[index]["candidates"]
            )
            rc.set_reuse_meta(meta)
            return results
        except Exception as exc:
            self.logger.warning(
                "会话证据复用失败，回退普通检索：%s", exc, exc_info=True
            )
            try:
                rc.set_reuse_meta(
                    {
                        "enabled": False,
                        "source_research_id": str(
                            reuse_state.get("source_research_id") or ""
                        ),
                        "source_saved_at": str(
                            reuse_state.get("source_saved_at") or ""
                        ),
                        "skipped_reason": "error",
                        "reused": [],
                        "unique_sources": [],
                        "unique_source_count": 0,
                        "deduped_count": 0,
                        "skipped_retrieval_count": 0,
                        "unmatched_subqueries": len(sub_queries),
                        "conflicts": [],
                    }
                )
            except Exception:
                pass
            return list(
                await asyncio.gather(
                    *[
                        self._process_sub_query(sub_query, scraped_data, query_domains)
                        for sub_query in sub_queries
                    ]
                )
            )

    async def _process_reused_sub_query(
        self,
        sub_query: str,
        candidates: list[dict],
        reuse_state: dict,
        *,
        query_index: int | None = None,
        rendered_keys: set[tuple[str, str]] | None = None,
        unique_sources: dict[tuple[str, str], dict] | None = None,
    ) -> tuple[str, list[dict]]:
        """plan/94/100：用上一轮证据直接装配一个子查询的上下文（不调用检索器）。

        同一来源（归一化链接 + 内容指纹）一轮只渲染一次：后续覆盖它的子查询仍
        挂回证据引用并跳过检索，但返回空文本、不重复拼接来源内容。
        """
        rc = self.researcher.research_context
        ledger_entry = rc.begin_sub_query(sub_query)
        source_research_id = str(reuse_state.get("source_research_id") or "")
        source_saved_at = str(reuse_state.get("source_saved_at") or "")
        if rendered_keys is None:
            rendered_keys = set()
        docs = []
        render_docs = []
        records: list[dict] = []
        for candidate in candidates:
            key = reuse_source_key(candidate)
            original_text = str(
                candidate.get("text") or candidate.get("excerpt") or ""
            )
            doc = build_reused_source(
                candidate,
                source_research_id=source_research_id,
                source_saved_at=source_saved_at,
            )
            if doc is None:
                continue
            scoped = rc.observe_scoped([doc])
            for observed in scoped:
                rc.mark_reused_source(
                    observed.citation_id,
                    source_research_id=str(
                        candidate.get("source_research_id") or source_research_id
                    ),
                    fetched_at=str(
                        candidate.get("fetched_at") or source_saved_at or ""
                    ),
                    original_text=original_text,
                )
                if observed not in docs:
                    docs.append(observed)
                should_render = key not in rendered_keys
                if should_render:
                    rendered_keys.add(key)
                    if observed not in render_docs:
                        render_docs.append(observed)
                record = {
                    "old_citation_id": candidate.get("citation_id"),
                    "new_citation_id": observed.citation_id,
                    "url": observed.url,
                    "title": str(candidate.get("title") or ""),
                    "fetched_at": str(
                        candidate.get("fetched_at") or source_saved_at or ""
                    ),
                    "query": sub_query,
                    "query_index": query_index,
                    "rendered": should_render,
                }
                records.append(record)
                if unique_sources is not None:
                    entry = unique_sources.get(key)
                    if entry is None:
                        entry = {
                            "old_citation_id": candidate.get("citation_id"),
                            "new_citation_id": observed.citation_id,
                            "url": observed.url,
                            "title": str(candidate.get("title") or ""),
                            "fetched_at": record["fetched_at"],
                            "query_indices": [],
                        }
                        unique_sources[key] = entry
                    if query_index is not None and query_index not in entry["query_indices"]:
                        entry["query_indices"].append(query_index)
        if ledger_entry is not None and docs:
            rc.link_evidence(ledger_entry.query_id, docs)
        if render_docs:
            combined = format_context_items(
                render_docs, top_n=DEFAULT_WEB_MAX_RESULTS
            ).strip()
            rc.finish_sub_query(sub_query, "done")
            return combined, records
        rc.finish_sub_query(sub_query, "done")
        return "", records

    async def _process_sub_query(
        self,
        sub_query: str,
        scraped_data: list | None = None,
        query_domains: list | None = None,
        state_text: str | None = None,
        search_query: str | None = None,
    ):
        async with self._events().span(
            "research.sub_query",
            sub_query=str(sub_query)[:80],
            parent=self._span_parent(),
        ):
            return await self._process_sub_query_impl(
                sub_query, scraped_data, query_domains, state_text, search_query
            )

    async def _process_sub_query_impl(
        self,
        sub_query: str,
        scraped_data: list | None = None,
        query_domains: list | None = None,
        state_text: str | None = None,
        search_query: str | None = None,
    ):
        """接收一个子查询，据此抓取 URL 并汇总上下文。

        plan/64：state_text 用于状态归属（变体补查仍挂回原子查询），
        search_query 用于实际检索/装配（规则变体）。
        """
        state_key = state_text or sub_query
        query_for_search = search_query or sub_query
        if self.json_handler:
            self.json_handler.log_event("sub_query", {
                "query": sub_query,
                "scraped_data_size": len(scraped_data)
            })
        
        self._events().progress(
            "running_subquery_research",
            f"\n🔍 正在研究：“{sub_query}”……",
        )

        # plan/61 P0：工作记忆状态机 + 证据台账（默认关闭，只记账不改答案）
        settings = _wm_settings(self.researcher)
        ledger_enabled = bool(settings.ledger)
        ledger_entry = (
            self.researcher.research_context.begin_sub_query(state_key)
            if ledger_enabled
            else None
        )
        error_token = _RETRIEVAL_ERRORS.set([]) if ledger_enabled else None
        non_mcp_retrievers = [
            r
            for r in self.researcher.retrievers
            if "mcpretriever" not in r.__name__.lower()
        ]
        retriever_error_signal = bool(non_mcp_retrievers) and all(
            retriever_caps(r).reports_outcome or bool(getattr(r, "error_signal", False))
            for r in non_mcp_retrievers
        )

        try:
            # 识别 MCP 检索器并做双 Tavily 冗余判定（编排已剥离到 retrieval 层）
            mcp_retrievers, non_mcp_retrievers = MultiSourceOrchestrator.split_retrievers(
                self.researcher.retrievers
            )
            if mcp_retrievers and self.researcher.multi_source.tavily_mcp_redundant(
                mcp_retrievers, non_mcp_retrievers
            ):
                self.logger.warning(
                    "跳过 LLM MCP 的 Tavily 路径，因为 TavilySearch 已配置为直接检索器；如需保留 MCP，请设置不含 tavily 的 RETRIEVER，或使用非 Tavily 的 MCP 服务器。"
                )
                self._events().progress(
                    "mcp_tavily_deduped",
                    "⚠️ 跳过 Tavily MCP（与直接使用 Tavily 检索器重复），以避免重复的 API 费用",
                )
                mcp_retrievers = []

            # MCP 条目（结构化 dict）与抓取数据一起入账，统一走选择链装配（契约 C25）
            mcp_context = await self.researcher.multi_source.for_sub_query(sub_query, mcp_retrievers)

            if not scraped_data:
                scraped_data = await self._scrape_data_by_urls(query_for_search, query_domains)
                self.logger.info(f"抓取数据大小：{len(scraped_data)}")

            scoped = self.researcher.research_context.observe_scoped(
                list(scraped_data or []) + list(mcp_context)
            )
            if ledger_entry is not None:
                self.researcher.research_context.link_evidence(
                    ledger_entry.query_id, scoped
                )
            assembly = await self.researcher.research_context.recall(
                query_for_search, purpose=Purpose.SUB_QUERY, items=scoped
            )
            # 旧 _combine_mcp_and_web_context 对 web_context 做过 strip()，保留该语义
            combined_context = format_context_items(assembly.items, top_n=DEFAULT_WEB_MAX_RESULTS).strip()

            # 记录上下文合并结果
            if combined_context:
                context_length = len(str(combined_context))
                self.logger.info(f"“{sub_query}”的合并上下文：{context_length} 字符")

                mcp_count = len(mcp_context)
                web_available = bool(scraped_data)
                self._events().progress(
                    "context_combined",
                    f"📚 已合并研究上下文：{mcp_count} 个 MCP 来源，{'包含网页内容' if web_available else '无网页内容'}",
                )
            else:
                self.logger.warning(f"子查询未找到合并上下文：{sub_query}")
                self._events().progress(
                    "subquery_context_not_found",
                    f"🤷 未找到与“{sub_query}”相关的内容……",
                )

            if combined_context and self.json_handler:
                self.json_handler.log_event("content_found", {
                    "sub_query": sub_query,
                    "content_size": len(str(combined_context)),
                    "mcp_sources": len(mcp_context),
                    "web_content": bool(scraped_data)
                })

            if ledger_entry is not None:
                errors = _RETRIEVAL_ERRORS.get() or []
                self.researcher.research_context.finish_sub_query(
                    state_key,
                    "done",
                    retrieval_errors=[
                        _summarize_retrieval_error(e) for e in errors
                    ],
                    retriever_error_signal=retriever_error_signal,
                )
            return combined_context

        except Exception as e:
            self.logger.error(f"处理子查询 {sub_query} 时出错：{e}", exc_info=True)
            if ledger_entry is not None:
                errors = _RETRIEVAL_ERRORS.get() or []
                self.researcher.research_context.finish_sub_query(
                    state_key,
                    "failed",
                    fail_reason=str(e),
                    retrieval_errors=[
                        _summarize_retrieval_error(e2) for e2 in errors
                    ],
                )
            self._events().progress(
                "subquery_error",
                f"❌ 处理“{sub_query}”时出错：{str(e)}",
            )
            return ""
            
        except Exception as e:
            self.logger.error(f"处理子查询 {sub_query} 时出错：{e}", exc_info=True)
            if ledger_entry is not None:
                errors = _RETRIEVAL_ERRORS.get() or []
                self.researcher.research_context.finish_sub_query(
                    state_key,
                    "failed",
                    fail_reason=str(e),
                    retrieval_errors=[
                        _summarize_retrieval_error(e2) for e2 in errors
                    ],
                )
            self._events().progress(
                "subquery_error",
                f"❌ 处理“{sub_query}”时出错：{str(e)}",
            )
            return ""
        finally:
            if error_token is not None:
                _RETRIEVAL_ERRORS.reset(error_token)

    async def _process_sub_query_with_vectorstore(self, sub_query: str, filter: dict | None = None):
        """接收一个子查询，并从用户提供的向量库中汇总上下文

        Args:
            sub_query (str): 从原始查询生成的子查询

        Returns:
            str: 从搜索中得到的上下文
        """
        self._events().progress(
            "running_subquery_with_vectorstore_research",
            f"\n🔍 正在研究：“{sub_query}”……",
        )

        assembly = await self.researcher.research_context.recall_from_vectorstore(
            sub_query, vector_store=self.researcher.vector_store, filter=filter
        )
        context = format_context_items(assembly.items)

        return context

    async def _get_new_urls(self, url_set_input):
        """从给定 URL 集合中获取新 URL。
        Args: url_set_input (set[str]): 要从中获取新 URL 的集合
        Returns: list[str]: 该集合中新增的 URL
        """

        new_urls = []
        for url in url_set_input:
            if url not in self.researcher.visited_urls:
                self.researcher.visited_urls.add(url)
                new_urls.append(url)
                self._events().progress(
                    "added_source_url",
                    f"✅ 已将来源 URL 加入研究：{url}\n",
                    data=url,
                )

        return new_urls


    # 遍历所有检索器，把搜索结果分流成"已预取内容的 URL"和"待抓取的 URL"两类，最终返回去重、打乱后的待抓取 URL 列表和预取内容列表。
    async def _search_relevant_source_urls(self, query, query_domains: list | None = None):
        """遍历非 MCP 检索器，经工具执行器执行搜索并分流全文与待抓取链接。"""
        new_search_urls = []
        prefetched_content = []
        if query_domains is None:
            query_domains = []

        ctx = self._tool_context(query_domains)
        executor = self._tool_executor()
        jobs = []
        for retriever_cls in self.researcher.retrievers:
            # 跳过 MCP 检索器，因为它们不提供可供抓取的 URL
            if is_mcp_retriever(retriever_cls):
                continue
            spec = RetrieverSpec(
                name=retriever_name(retriever_cls),
                import_path=retriever_cls.__module__,
                class_name=retriever_cls.__name__,
                caps=retriever_caps(retriever_cls),
            )
            jobs.append(
                (
                    SearchTool(spec),
                    ToolCall(
                        tool=f"search.{spec.name}",
                        args={
                            "query": query,
                            "query_domains": list(query_domains),
                            "max_results": self.researcher.cfg.max_search_results_per_query,
                        },
                        purpose=str(query)[:80],
                    ),
                    retriever_cls,
                )
            )
        for tool, call, retriever_cls in jobs:
            result = await executor.run(tool, call, ctx)
            bucket = _RETRIEVAL_ERRORS.get()
            if result.status.value == "failed":
                self.logger.error(
                    f"使用 {retriever_cls.__name__} 搜索时出错：{result.error}"
                )
                if bucket is not None:
                    bucket.append(
                        {
                            "type": result.error_type or "Exception",
                            "message": str(result.error)[:200],
                            "status": result.http_status,
                        }
                    )
                continue
            meta = result.meta or {}
            retrieval_error = meta.get("last_error")
            if retrieval_error and bucket is not None:
                bucket.append(retrieval_error)
            prefetched_content.extend(meta.get("prefetched") or [])
            new_search_urls.extend(meta.get("urls") or [])

        # 获取去重后的 URL
        new_search_urls = await self._get_new_urls(new_search_urls)
        random.shuffle(new_search_urls)

        return new_search_urls, prefetched_content

    async def _scrape_data_by_urls(self, sub_query, query_domains: list | None = None):
        """
        对子查询并发调用多个检索器，并抓取结果中的 URL。
        已直接提供全文的检索器（如 PubMed Central）内容会直接透传，
        不再重复抓取。

        Args:
            sub_query (str): 要搜索的子查询。

        Returns:
            list: 抓取内容结果列表。
        """
        if query_domains is None:
            query_domains = []

        new_search_urls, prefetched_content = await self._search_relevant_source_urls(sub_query, query_domains)

        # 记录研究过程
        self._events().progress(
            "researching",
            "🤔 正在多个来源中检索相关信息……\n",
        )

        # 抓取需要拉取的 URL（跳过检索器已提供的内容）
        scraped_content = await self.researcher.scraper_manager.browse_urls(new_search_urls)

        # 合并已提供全文的检索器内容
        scraped_content.extend(prefetched_content)

        if self.researcher.vector_store:
            self.researcher.vector_store.load(scraped_content)

        return scraped_content
