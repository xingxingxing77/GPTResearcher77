"""GPT Researcher 的研究执行工序。

本模块提供 ResearchConductor 类，负责管理与协调研究流程，
包括查询规划、网络搜索与上下文汇聚。
"""

import asyncio
import hashlib
import json
import logging
import os
import random
import re
import time
from contextvars import ContextVar
from datetime import datetime, timezone
from uuid import uuid4

import json_repair

from ..actions.query_processing import (
    _normalize_sub_queries,
    get_search_results,
    plan_research_outline,
)
from ..context.context_model import FacetStatus, Origin, Purpose, SourceDocument
from ..context.evidence_relevance import (
    evidence_relevance_enabled,
    rank_context_text,
)
from ..context.renderer import BACKGROUND_CLOSE, BACKGROUND_OPEN
from ..events import EventKind, get_event_bus_for
from ..tools.adapters.memory import MemoryRecallTool, MemoryWriteTool
from ..tools.adapters.search import SearchTool, outcome_signal_mode
from ..tools.contract import ToolCall, ToolStatus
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
from ..memory.episodic_memory import RunSnapshot
from ..retrieval.multi_source import MultiSourceOrchestrator
from ..utils.enum import ReportSource, ReportType
from ..utils.logging_config import get_task_json_handler
from ..utils.workers import gather_limited
from . import recovery as _recovery
from .fetch_coordinator import fetch_sharing_enabled
from .recovery import WorkingMemorySettings


def _wm_settings(researcher) -> WorkingMemorySettings:
    """取研究者已建好的开关对象；测试里的假研究者没有 run_ctx 时按 cfg 现算。"""
    run_ctx = getattr(researcher, "run_ctx", None)
    wm = getattr(run_ctx, "wm", None)
    if isinstance(wm, WorkingMemorySettings):
        return wm
    return WorkingMemorySettings.from_cfg(getattr(researcher, "cfg", None))


def _max_sub_query_concurrency(researcher) -> int:
    """取子查询并发上限；优先用 RunContext 上已读好的值，测试替身按 cfg 兜底。"""
    run_ctx = getattr(researcher, "run_ctx", None)
    value = getattr(run_ctx, "max_sub_query_concurrency", None)
    if value is None:
        value = getattr(getattr(researcher, "cfg", None), "max_sub_query_concurrency", 8)
    if value is None:
        value = 8
    return int(value)


def research_parallel_enabled(cfg) -> bool:
    """计划 114 整包开关：RESEARCH_PARALLEL=off 时回到五项依次执行。"""
    value = getattr(cfg, "research_parallel", None)
    if value is None:
        value = os.getenv("RESEARCH_PARALLEL", "on")
    return str(value).strip().lower() not in {"off", "false", "0", "no", "disabled"}


def _chunk_key(doc: SourceDocument) -> tuple[int | None, str]:
    """渲染去重键：(来源编号, 片段文字的 md5)；与标题、地址等无关字段无关。"""
    content = getattr(doc, "content", "") or ""
    citation_id = getattr(doc, "citation_id", None)
    return (citation_id, hashlib.md5(content.encode("utf-8")).hexdigest())


# plan/62：按 asyncio 子任务隔离的检索错误桶（None = 未开启工作记忆）
_RETRIEVAL_ERRORS: ContextVar[list[dict] | None] = ContextVar(
    "gptr_retrieval_errors", default=None
)

# plan110：按子查询隔离的检索结局（(检索器名, ToolResult) 列表）
_SEARCH_OUTCOMES: ContextVar[list | None] = ContextVar(
    "gptr_search_outcomes", default=None
)


def _legacy_retriever_signal(retriever_cls) -> bool:
    """plan/110 回滚口径：只有升级前声明 error_signal 的检索器算“能报失败”。"""
    if hasattr(retriever_cls, "legacy_error_signal"):
        return bool(retriever_cls.legacy_error_signal)
    return bool(getattr(retriever_cls, "error_signal", False))


def _summarize_retrieval_error(err: dict) -> str:
    status = err.get("status")
    if status:
        return f"HTTP{status}"
    return str(err.get("type") or "Unknown")[:50]


def _summarize_retriever_result(result) -> str:
    """把一次检索工具结果的硬失败归纳成短串（用于 retrieval_errors）。"""
    meta = getattr(result, "meta", None) or {}
    last_error = meta.get("last_error")
    if isinstance(last_error, dict) and last_error:
        summary = _summarize_retrieval_error(last_error)
        if summary and summary != "Unknown":
            return summary
    if getattr(result, "http_status", None):
        return f"HTTP{result.http_status}"
    error_type = getattr(result, "error_type", "") or ""
    if error_type:
        return str(error_type)[:50]
    error = getattr(result, "error", "") or ""
    if error:
        return str(error)[:50]
    status = getattr(result, "status", None)
    return str(getattr(status, "value", status) or "Exception")[:50]


def _plan_retry_sub_queries(
    sub_queries: list[str], states_by_text: dict, max_retries: int = 3
) -> list[tuple[int, str]]:
    return _recovery._plan_retry_sub_queries(
        sub_queries, states_by_text, max_retries=max_retries
    )


def _strip_variant_query(query: str) -> str:
    return _recovery._strip_variant_query(query)


def _entity_from_core(core_query: str) -> str:
    return _recovery._entity_from_core(core_query)


def _build_query_variants(sub_query: str, core_query: str) -> list[str]:
    return _recovery._build_query_variants(sub_query, core_query)


def _plan_variant_retries(
    sub_queries: list[str],
    states_by_text: dict,
    core_query: str,
    max_gaps: int = 3,
) -> list[tuple[int, str, list[str]]]:
    return _recovery._plan_variant_retries(
        sub_queries, states_by_text, core_query, max_gaps=max_gaps
    )


_FACET_RULES = """只把原始任务拆成最小必需方面，每个方面写成一句可回答的问题。方面只能来自原始任务的文字和它的直接展开；子查询只用于第 2 步的覆盖判断，不得作为方面内容的来源。方面里不得出现原始任务没有提到的具体事物（具体的项目、产品、业务、事件、地点、机构、数字或专有名称）。每个方面只问一件事；原始任务里有并列的多件事，就拆成多条方面。
   【规则 A，具体信息各自成条】原始任务里的每个具体信息需求（数量、时间、名称、来源、名单、条件）必须各自成为一条方面；原始任务同时要求比较、评估、建议或流程时，另加一条专门问这项比较或评估的方面，不得把具体信息合并进去或替换掉。
   【规则 B，问资料状态的问法要展开】原始任务问的是某项信息有没有被资料说清楚或公开（问的是资料的状态，不是事实本身）时，保留这条问法，另拆一条问它指向的具体信息是什么、有哪些；原始任务问的是某件事本身是否成立时，不额外拆。
   【规则 C，不新增具体事物；它高于规则 B】按规则 B 另拆的那条，只能沿用原始任务里已经出现的说法，不得引入新事物；原始任务已经直接写明某项具体信息时，不再为它另拆“具体是什么”。
   每个方面必须自包含：读者不看原任务也能知道在问谁/什么；不要强行套某类模板"""

_PLAN_COVERAGE_PROMPT = (
    """你是研究计划的覆盖检查器。给定原始任务和已生成的子查询，请：
1. """
    + _FACET_RULES
    + """；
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
)

_PLAN_MERGED_PROMPT = """你是研究规划员。给定原始任务，请一次完成三件事。
原始任务：__QUERY__
__REFERENCE_SECTION__

1. 拆方面。
__FACET_RULES__

2. 写搜索查询：为原始任务撰写 __MAX_QUERIES__ 条搜索查询。
每条查询都必须是自然语言短语。不要使用 site:、filetype:、inurl:、intitle:、OR、AND、NOT 等搜索运算符语法——这些运算符并非所有搜索后端都支持，在很多后端上会返回空结果。
如需使用当前日期，请假设今天是 __TODAY__。
查询要覆盖上面拆出的全部方面。__REFERENCE_USAGE__

3. 判断每条查询覆盖了哪些方面。没有被任何查询覆盖的方面不需要补写查询。

只输出 JSON，不要解释：
{
  "facets": [{"text": "<方面问题原文>", "keywords": ["<关键词>"]}],
  "sub_queries": ["<查询 1>", "<查询 2>", "<查询 3>"],
  "coverage": [{"facet_index": 0, "covered_by": [1, 2]}]
}
facet_index 从 0 开始；covered_by 是子查询编号（从 1 开始）；coverage 的条数必须等于方面数。
"""


def build_plan_merged_prompt(
    max_queries: int, today: str, search_results, query: str = ""
) -> str:
    """按计划 115 第 8.2 节拼合并规划提示词。"""
    reference_section = ""
    reference_usage = ""
    if search_results:
        rendered = json.dumps(search_results, ensure_ascii=False)
        reference_section = (
            "参考信息（来自一次初步搜索，只用于把查询写得更具体）：\n"
            f"{rendered}\n"
        )
        reference_usage = (
            "参考信息里提到的时事、最新进展或具体细节，可以用来把查询写得更具体。"
        )
    return (
        _PLAN_MERGED_PROMPT.replace("__QUERY__", str(query or ""))
        .replace("__REFERENCE_SECTION__", reference_section)
        .replace("__FACET_RULES__", _FACET_RULES)
        .replace("__MAX_QUERIES__", str(max_queries))
        .replace("__TODAY__", str(today))
        .replace("__REFERENCE_USAGE__", reference_usage)
    )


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
        self._not_configured_warned: set[str] = set()
        self._last_plan_merged_reason = ""
        self._last_warmup_search_results = []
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

    def _fetch_coordinator(self):
        run_ctx = getattr(self.researcher, "run_ctx", None)
        coordinator = getattr(run_ctx, "fetch", None)
        if coordinator is not None:
            return coordinator
        return getattr(self.researcher, "fetch_coordinator", None)

    def _warn_retriever_not_configured(self, outcomes: list) -> None:
        """全部检索器未配置时发警告；同一检索器一次任务只发一条。"""
        events = self._events()
        warned = getattr(self, "_not_configured_warned", None)
        if warned is None:
            warned = set()
            self._not_configured_warned = warned
        for name, result in outcomes:
            status = getattr(result, "status", None)
            if getattr(status, "value", status) != ToolStatus.NOT_CONFIGURED.value:
                continue
            if name in warned:
                continue
            warned.add(name)
            meta = getattr(result, "meta", None) or {}
            hint = str(meta.get("config_hint") or "")
            suffix = f"（缺 {hint}）" if hint else ""
            events.emit(
                EventKind.WARNING,
                "retriever_not_configured",
                f"检索器 {name} 未配置{suffix}，已跳过",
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
        """把历史背景资料放到最终上下文之前的背景区（不编号、不进 References）。

        2026-12-27：长期记忆摘要与资料缺口说明统一包进 <background_context> 背景区，
        渲染层把它们单独渲染、不占 [n] 编号、不进 sources/References；正文只能把它
        当作背景线索提及。措辞改为中性的“历史背景资料”，不把内部说法写进报告。

        同 URL 去重：记忆摘要所依据的来源地址已经出现在本次上下文里时，不再重复
        注入该记忆块（来源正文已在场，避免同一地址在上下文出现两次）。
        """
        gap_note = ""
        if self._memory_gaps:
            items = "；".join(str(g)[:120] for g in self._memory_gaps[:5])
            gap_note = (
                "资料缺口：以下方面没有可用的历史背景资料："
                f"{items}。\n"
                "回答要求：1) 开头先用一行说明本次能回答哪些部分、哪些方面资料中没有；"
                "2) 对缺失部分给出建议的查证方向（应查哪类官方来源或口径），"
                "但不要编造具体事实。"
            )
        if not self._memory_docs and not gap_note:
            return data
        data_text = ""
        if isinstance(data, list):
            data_text = "\n".join(str(item) for item in data)
        elif isinstance(data, str):
            data_text = data
        memory_docs = []
        for doc in self._memory_docs:
            doc_url = str(getattr(doc, "url", "") or "").strip()
            if doc_url and f"来源：{doc_url}" in data_text:
                continue
            memory_docs.append(doc)
        parts = []
        if memory_docs:
            parts.append(format_context_items(memory_docs))
        if gap_note:
            parts.append(gap_note)
        memory_inner = "\n\n".join(parts)
        if not memory_inner:
            return data
        # 2026-12-27：背景区包标记；渲染层据此把它移出证据区、不编号、不进 References。
        memory_text = (
            f"{BACKGROUND_OPEN}\n{memory_inner}\n{BACKGROUND_CLOSE}"
        )
        if isinstance(data, list):
            return [memory_text, *data]
        if isinstance(data, str):
            return f"{memory_text}\n\n{data}" if data else memory_text
        return data

    async def _rank_evidence_relevance(self, context_text: str) -> str:
        """2026-12-27：本轮网页/文档证据做一次相关度排行（重排分高到低 + 最低纳入标准）。

        只作用于证据区：背景区（<background_context>）保留在最前、不参与排行；
        排序/剔除台账写进任务日志 context.evidence_relevance；耗时走 span 只记录。
        开关 EVIDENCE_RELEVANCE=off 回滚；无重排客户端或解析不干净时原样返回。
        失败回退原序、不剔除，保证不误删证据。
        """
        if not evidence_relevance_enabled(getattr(self.researcher, "cfg", None)):
            return context_text
        rerank = getattr(self.researcher, "evidence_rerank", None)
        if rerank is None:
            rerank = getattr(
                getattr(self.researcher, "episodic_memory", None), "rerank", None
            )
        if rerank is None:
            return context_text
        try:
            async with self._events().span(
                "context.evidence_relevance", parent=self._span_parent()
            ):
                new_text, outcome = await rank_context_text(
                    context_text, self.researcher.query, rerank
                )
        except Exception as exc:  # noqa: BLE001 —— 排行失败不得影响研究交付
            self.logger.warning("证据相关度排行异常，保持原序：%s", exc)
            return context_text
        payload = {
            "source": outcome.source,
            "seconds": outcome.seconds,
            "kept": len(outcome.kept),
            "dropped": outcome.dropped,
            "scores": outcome.scores,
            "error": outcome.error,
        }
        handler = self.json_handler
        if handler is not None:
            try:
                handler.log_event("context.evidence_relevance", payload)
            except Exception:
                pass
        return new_text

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

    async def _warmup_search(self, query, query_domains=None):
        """预热搜索一次（首检索器），供规划作参考并写入搜索缓存。"""
        events = self._events()
        events.emit(
            EventKind.PROGRESS,
            "planning_research",
            f"🌐 正在浏览网络，以进一步了解任务：{query}……",
            verbose_only=False,
        )

        async with events.span("plan.warmup_search", parent=self._span_parent()):
            if research_parallel_enabled(getattr(self.researcher, "cfg", None)):
                first_retriever = self.researcher.retrievers[0]
                spec = RetrieverSpec(
                    name=retriever_name(first_retriever),
                    import_path=first_retriever.__module__,
                    class_name=first_retriever.__name__,
                    caps=retriever_caps(first_retriever),
                )
                run_ctx = self._tool_context(query_domains)
                warmup_result = await SearchTool(spec).run(
                    ToolCall(
                        tool=f"search.{spec.name}",
                        args={
                            "query": query,
                            "query_domains": list(query_domains or []),
                            "max_results": self.researcher.cfg.max_search_results_per_query,
                        },
                        purpose=str(query)[:80],
                    ),
                    run_ctx,
                    store_in_cache=True,
                )
                search_results = warmup_result.raw if warmup_result.raw is not None else []
            else:
                search_results = await get_search_results(
                    query,
                    self.researcher.retrievers[0],
                    query_domains,
                    researcher=self.researcher,
                    max_results=self.researcher.cfg.max_search_results_per_query,
                )
        self._last_warmup_search_results = search_results
        return search_results

    def _emit_planning_progress(self) -> None:
        self._events().emit(
            EventKind.PROGRESS,
            "planning_research",
            "🤔 正在规划研究策略与子任务……",
            verbose_only=False,
        )

    async def _plan_outline_from_results(self, query, search_results, query_domains=None):
        events = self._events()
        retriever_names = [retriever_name(r) for r in self.researcher.retrievers]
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

    async def plan_research(self, query, query_domains=None):
        """做一次首检索器预热搜索，并返回后续逐个检索用的子查询列表。
        Args:
            query: 原始查询
        Returns:
            查询列表
        """
        search_results = await self._warmup_search(query, query_domains)
        self.logger.info(f"已获得初始搜索结果：{len(search_results)} 条")
        self._emit_planning_progress()
        return await self._plan_outline_from_results(query, search_results, query_domains)

    async def _plan_merged(self, query, search_results, max_queries: int):
        """计划 115：一次调用产出方面、子查询与覆盖关系；失败返回 None 并记原因。"""
        cfg = self.researcher.cfg
        today = datetime.now(timezone.utc).strftime("%Y年%m月%d日")
        prompt = build_plan_merged_prompt(
            max_queries=max_queries,
            today=today,
            search_results=search_results,
            query=query,
        )
        started = time.monotonic()
        gateway = getattr(self.researcher, "gateway", None)
        cost_callback = None
        if not isinstance(gateway, ModelGateway):
            gateway = ModelGateway(cfg, events=None)
            cost_callback = getattr(self.researcher, "add_costs", None)
        try:
            async with get_event_bus_for(self.researcher).span(
                "plan.merged", parent=self._span_parent()
            ):
                outcome = await gateway.json(
                    ModelTier.STRATEGIC,
                    [{"role": "user", "content": prompt}],
                    purpose="plan.merged",
                    timeout=_PLAN_COVERAGE_TIMEOUT_S,
                    max_tokens=getattr(cfg, "strategic_token_limit", None),
                    llm_kwargs=getattr(cfg, "llm_kwargs", None),
                    cost_callback=cost_callback,
                )
        except Exception as exc:
            self._last_plan_merged_reason = "model_failed"
            self.logger.warning(
                "合并规划失败，回退两步流程：%s: %s", type(exc).__name__, exc
            )
            return None
        elapsed = round(time.monotonic() - started, 1)

        def _fail(reason: str):
            self._last_plan_merged_reason = reason
            self.logger.warning("合并规划不可用（%s），回退两步流程", reason)
            return None

        if not outcome.ok:
            if outcome.reason == "timeout":
                return _fail("timeout")
            if outcome.reason == "invalid":
                return _fail("parse_failed")
            return _fail("model_failed")
        data = outcome.data
        if not isinstance(data, dict):
            return _fail("parse_failed")
        raw_facets = data.get("facets")
        if not isinstance(raw_facets, list):
            return _fail("parse_failed")
        if not raw_facets:
            return _fail("no_facets")
        raw_queries = data.get("sub_queries")
        if not raw_queries:
            return _fail("no_queries")
        sub_queries = _normalize_sub_queries(raw_queries, "")
        if not sub_queries:
            return _fail("no_queries")
        parsed = _parse_plan_coverage(json.dumps(data, ensure_ascii=False), sub_queries)
        if parsed is None:
            return _fail("parse_failed")
        facets, supplements, reasons, dropped = parsed
        self._last_plan_merged_reason = ""
        self.logger.info(
            "合并规划完成，用时 %.1fs：方面 %d，子查询 %d，补充 %d",
            elapsed,
            len(facets),
            len(sub_queries),
            len(supplements),
        )
        return {
            "facets": facets,
            "sub_queries": sub_queries,
            "supplements": supplements,
            "backfill_reasons": reasons,
            "dropped_facets": dropped,
            "seconds": elapsed,
        }

    def start_memory_recall(self) -> asyncio.Task | None:
        """起后台召回；非顶层或没开记忆时返回 None。"""
        manager = getattr(self.researcher, "episodic_memory", None)
        if manager is None or not self._is_top_level():
            return None
        return asyncio.create_task(self._recall_memory())

    async def research_facet_texts(self, texts: list[str], query_domains) -> dict[str, str]:
        """plan/117：按方面原文补查一次（复用子查询流程，并发上限沿用子查询配置）。"""
        if not texts:
            return {}
        ctx = self.researcher.research_context
        for text in texts:
            ctx.record_sub_query(text)

        async def _one(text: str) -> str:
            try:
                content = await self._process_sub_query(text, [], query_domains or [])
                return content or ""
            except Exception as exc:  # noqa: BLE001 —— 单个方面失败不拖累其它方面
                self.logger.warning("方面补查失败（%s）：%s", text[:40], exc)
                return ""

        gathered = await gather_limited(
            [(lambda text=text: _one(text)) for text in texts],
            _max_sub_query_concurrency(self.researcher),
        )
        return {text: content for text, content in zip(texts, gathered)}

    async def _conduct_research_body(self, recall_task: asyncio.Task | None):
        research_data = []

        events = self._events()
        events.progress(
            "starting_research",
            f"🔍 正在启动研究任务：“{self.researcher.query}”……",
        )
        if getattr(self.researcher, "agent", None):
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

        if recall_task is not None:
            await recall_task
            recall_task = None
        memory_free = self.researcher.research_context.text_view()
        final_context = self._prefix_memory(memory_free)
        # 2026-12-27：本轮检索到的网页/文档做一次相关度排行（重排分高到低 + 最低纳入
        # 标准），只影响证据区，背景区保留在最前；失败回退原序不剔除。
        final_context = await self._rank_evidence_relevance(final_context)
        if final_context != memory_free:
            self.researcher.research_context.set_result(final_context)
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

    async def conduct_research(self):
        """运行 GPT Researcher 执行研究"""
        if self.json_handler:
            self.json_handler.update_content("query", self.researcher.query)

        self.logger.info(f"开始研究查询：{self.researcher.query}")

        # 在研究开始时记录当前启用的检索器
        retriever_names = [retriever_name(r) for r in self.researcher.retrievers]
        self.logger.info(f"启用的检索器：{retriever_names}")

        recall_task = None
        if research_parallel_enabled(getattr(self.researcher, "cfg", None)):
            recall_task = self.start_memory_recall()
        else:
            await self._recall_memory()
        try:
            return await self._conduct_research_body(recall_task)
        finally:
            if recall_task is not None and not recall_task.done():
                recall_task.cancel()
                await asyncio.gather(recall_task, return_exceptions=True)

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

        # 使用带并发上限的 gather 处理各子查询
        context = await gather_limited(
            [
                (lambda sub_query=sub_query: self._process_sub_query_with_vectorstore(sub_query, filter))
                for sub_query in sub_queries
            ],
            _max_sub_query_concurrency(self.researcher),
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

        # MCP 缓存填充与规划同时进行（加锁，并发轮次只填充一次）
        async def _warmup_mcp() -> None:
            async with self._events().span("mcp.warmup", parent=self._span_parent()):
                await self.researcher.multi_source.ensure_cache(query)

        mcp_task = None
        if research_parallel_enabled(getattr(self.researcher, "cfg", None)):
            mcp_task = asyncio.create_task(_warmup_mcp())
        else:
            await _warmup_mcp()

        settings = _wm_settings(self.researcher)
        ledger_enabled = settings.ledger
        plan_coverage_enabled = settings.plan_coverage
        cfg = self.researcher.cfg
        retriever_names = [retriever_name(r) for r in self.researcher.retrievers]
        mcp_only = len(retriever_names) == 1 and (
            "mcp" in retriever_names or "MCPRetriever" in retriever_names
        )
        merged_allowed = (
            ledger_enabled
            and plan_coverage_enabled
            and bool(getattr(cfg, "plan_merged_call", True))
            and not mcp_only
        )

        async def _await_mcp():
            nonlocal mcp_task
            if mcp_task is not None:
                await mcp_task
                mcp_task = None

        try:
            merged = None
            search_results = None
            rc = self.researcher.research_context
            if merged_allowed:
                search_results = await self._warmup_search(query, query_domains)
                self.logger.info(f"已获得初始搜索结果：{len(search_results)} 条")
                self._emit_planning_progress()
                merged = await self._plan_merged(
                    query, search_results, cfg.max_iterations or 3
                )

            if merged is not None:
                await _await_mcp()
                rc.set_facets(merged["facets"])
                rc.record_plan_coverage_meta(
                    source="llm",
                    measured=True,
                    seconds=float(merged.get("seconds", 0.0)),
                    error="",
                    backfill_reasons=merged["backfill_reasons"],
                    dropped_facets=merged["dropped_facets"],
                    supplement_count=len(merged["supplements"]),
                )
                rc.record_plan_source("merged", "")
                sub_queries = list(merged["sub_queries"]) + list(merged["supplements"])
                self.logger.info(f"已生成子查询：{sub_queries}")
            elif merged_allowed:
                await _await_mcp()
                sub_queries = await self._plan_outline_from_results(
                    query, search_results or [], query_domains
                )
                self.logger.info(f"已生成子查询：{sub_queries}")
                rc.record_plan_source("two_step", self._last_plan_merged_reason)
                facets, supplements, cov_meta = await self._check_plan_coverage(
                    query, sub_queries
                )
                rc.set_facets(facets)
                rc.record_plan_coverage_meta(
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
            else:
                sub_queries = await self.plan_research(query, query_domains)
                self.logger.info(f"已生成子查询：{sub_queries}")
                await _await_mcp()
                if ledger_enabled and plan_coverage_enabled:
                    facets, supplements, cov_meta = await self._check_plan_coverage(
                        query, sub_queries
                    )
                    rc.set_facets(facets)
                    rc.record_plan_coverage_meta(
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
        finally:
            if mcp_task is not None:
                if not mcp_task.done():
                    mcp_task.cancel()
                await asyncio.gather(mcp_task, return_exceptions=True)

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
            rcx = _recovery.RecoveryContext(
                sub_queries=sub_queries,
                scraped_data=scraped_data,
                query_domains=query_domains,
                context=context,
                settings=settings,
                core_query=self.researcher.research_context.state.core_query,
            )
            if settings.ledger:
                await _recovery.RecoveryLoop(
                    self, _recovery.default_stages(self)
                ).run(rcx)
            context = rcx.context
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
        rc = self.researcher.research_context
        rcx = _recovery.RecoveryContext(
            sub_queries=sub_queries,
            scraped_data=None,
            query_domains=None,
            context=context,
            settings=_wm_settings(self.researcher),
            core_query=rc.state.core_query,
        )
        async with self._events().span(
            "recovery.weak_evidence", parent=self._span_parent()
        ):
            await _recovery.WeakEvidenceStage(self).run(rcx)
        return rcx.context

    async def _apply_semantic_gap_reuse(
        self,
        sub_queries: list[str],
        context: list[str],
    ) -> list[str]:
        rc = self.researcher.research_context
        rcx = _recovery.RecoveryContext(
            sub_queries=sub_queries,
            scraped_data=None,
            query_domains=None,
            context=context,
            settings=_wm_settings(self.researcher),
            core_query=rc.state.core_query,
        )
        async with self._events().span(
            "recovery.semantic_reuse", parent=self._span_parent()
        ):
            await _recovery.SemanticReuseStage(self).run(rcx)
        return rcx.context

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
        return await _recovery.rewrite_evidence_relevance(self, query, citation_ids)

    def _rollback_rewrite_evidence(self, entry, before_refs: set[int]) -> list[int]:
        return _recovery.rollback_rewrite_evidence(self, entry, before_refs)

    async def _apply_bounded_llm_rewrite(
        self,
        sub_queries: list[str],
        context: list[str],
        scraped_data: list | None = None,
        query_domains: list | None = None,
    ) -> list[str]:
        rc = self.researcher.research_context
        rcx = _recovery.RecoveryContext(
            sub_queries=sub_queries,
            scraped_data=scraped_data,
            query_domains=query_domains,
            context=context,
            settings=_wm_settings(self.researcher),
            core_query=rc.state.core_query,
        )
        async with self._events().span(
            "recovery.llm_rewrite", parent=self._span_parent()
        ):
            await _recovery.LlmRewriteStage(self).run(rcx)
        return rcx.context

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
                await gather_limited(
                    [
                        (
                            lambda sub_query=sub_query: self._process_sub_query(
                                sub_query, scraped_data, query_domains
                            )
                        )
                        for sub_query in sub_queries
                    ],
                    _max_sub_query_concurrency(self.researcher),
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
                    await gather_limited(
                        [
                            (
                                lambda sub_query=sub_query: self._process_sub_query(
                                    sub_query, scraped_data, query_domains
                                )
                            )
                            for sub_query in sub_queries
                        ],
                        _max_sub_query_concurrency(self.researcher),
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
                gathered = await gather_limited(
                    [
                        (
                            lambda index=index: self._process_sub_query(
                                sub_queries[index], scraped_data, query_domains
                            )
                        )
                        for index in indices
                    ],
                    _max_sub_query_concurrency(self.researcher),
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
                await gather_limited(
                    [
                        (
                            lambda sub_query=sub_query: self._process_sub_query(
                                sub_query, scraped_data, query_domains
                            )
                        )
                        for sub_query in sub_queries
                    ],
                    _max_sub_query_concurrency(self.researcher),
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
        outcomes_token = _SEARCH_OUTCOMES.set([]) if ledger_enabled else None
        non_mcp_retrievers = [
            r
            for r in self.researcher.retrievers
            if "mcpretriever" not in r.__name__.lower()
        ]
        legacy_retriever_error_signal = bool(non_mcp_retrievers) and all(
            _legacy_retriever_signal(r) for r in non_mcp_retrievers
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

            raw_sources = list(scraped_data or []) + list(mcp_context)
            scoped = self.researcher.research_context.observe_scoped(raw_sources)
            if (
                fetch_sharing_enabled(getattr(self.researcher, "cfg", None))
                and len(scoped) < len(raw_sources)
            ):
                # 同一批里既有新来源又有别的子查询抓过的共同链接时，整批入账只回新增；
                # 逐条再取一次，把已有账本对象也纳入本子查询的装配与证据。
                scoped = []
                for source in raw_sources:
                    for doc in self.researcher.research_context.observe_scoped([source]):
                        if doc not in scoped:
                            scoped.append(doc)
            if ledger_entry is not None:
                self.researcher.research_context.link_evidence(
                    ledger_entry.query_id, scoped
                )
            assembly = await self.researcher.research_context.recall(
                query_for_search, purpose=Purpose.SUB_QUERY, items=scoped
            )
            run_ctx = getattr(self.researcher, "run_ctx", None)
            rendered_chunks = getattr(run_ctx, "rendered_chunks", None)
            if rendered_chunks is not None:
                items = [
                    item
                    for item in assembly.items
                    if _chunk_key(item) not in rendered_chunks
                ]
                rendered_chunks.update(_chunk_key(item) for item in items)
            else:
                items = list(assembly.items)
            filtered_rendered = bool(assembly.items) and not items
            # 旧 _combine_mcp_and_web_context 对 web_context 做过 strip()，保留该语义
            combined_context = format_context_items(items, top_n=DEFAULT_WEB_MAX_RESULTS).strip()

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
            elif filtered_rendered:
                self.logger.info(f"“{sub_query}”的片段已在前面拼入")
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
                search_outcomes = _SEARCH_OUTCOMES.get() or []
                search_results = [result for _, result in search_outcomes]
                existing_errors = _RETRIEVAL_ERRORS.get() or []
                mode = outcome_signal_mode(getattr(self.researcher, "cfg", None))
                if mode == "legacy":
                    retriever_error_signal = legacy_retriever_error_signal
                    all_not_configured = False
                    errors = [_summarize_retrieval_error(e) for e in existing_errors]
                else:
                    hard = [
                        r
                        for r in search_results
                        if r.status in (
                            ToolStatus.FAILED,
                            ToolStatus.TIMEOUT,
                            ToolStatus.RATE_LIMITED,
                        )
                    ]
                    retriever_error_signal = any(
                        r.status in (ToolStatus.OK, ToolStatus.EMPTY)
                        for r in search_results
                    )
                    all_not_configured = bool(search_results) and all(
                        r.status is ToolStatus.NOT_CONFIGURED
                        for r in search_results
                    )
                    errors = [_summarize_retriever_result(r) for r in hard]
                    for err in existing_errors:
                        summary = _summarize_retrieval_error(err)
                        if summary not in errors:
                            errors.append(summary)
                    if all_not_configured:
                        self._warn_retriever_not_configured(search_outcomes)
                self.researcher.research_context.finish_sub_query(
                    state_key,
                    "done",
                    retrieval_errors=errors,
                    retriever_error_signal=retriever_error_signal,
                    all_not_configured=all_not_configured,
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
        finally:
            if error_token is not None:
                _RETRIEVAL_ERRORS.reset(error_token)
            if outcomes_token is not None:
                _SEARCH_OUTCOMES.reset(outcomes_token)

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
        results = await executor.run_many(
            [(tool, call) for tool, call, _ in jobs], ctx
        )
        for (tool, call, retriever_cls), result in zip(jobs, results):
            outcomes_bucket = _SEARCH_OUTCOMES.get()
            if outcomes_bucket is not None:
                outcomes_bucket.append(
                    (getattr(tool, "name", "").removeprefix("search."), result)
                )
            bucket = _RETRIEVAL_ERRORS.get()
            if result.status.value == "failed":
                self.logger.error(
                    f"使用 {retriever_cls.__name__} 搜索时出错：{result.error}"
                )
                if bucket is not None:
                    last_error = (result.meta or {}).get("last_error")
                    if not last_error:
                        last_error = {
                            "type": result.error_type or "Exception",
                            "message": str(result.error)[:200],
                            "status": result.http_status,
                        }
                    bucket.append(last_error)
                continue
            meta = result.meta or {}
            retrieval_error = meta.get("last_error")
            if retrieval_error and bucket is not None:
                bucket.append(retrieval_error)
            prefetched_content.extend(meta.get("prefetched") or [])
            new_search_urls.extend(meta.get("urls") or [])

        # 获取去重后的 URL；共享开关打开时另记下本子查询搜到的全部链接
        raw_urls = list(new_search_urls)
        owned_urls = await self._get_new_urls(raw_urls)
        if fetch_sharing_enabled(getattr(self.researcher, "cfg", None)):
            surfaced_urls = list(dict.fromkeys(raw_urls))
        else:
            surfaced_urls = list(owned_urls)
        random.shuffle(owned_urls)

        return owned_urls, prefetched_content, surfaced_urls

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

        (
            new_search_urls,
            prefetched_content,
            surfaced_urls,
        ) = await self._search_relevant_source_urls(sub_query, query_domains)

        # 记录研究过程
        self._events().progress(
            "researching",
            "🤔 正在多个来源中检索相关信息……\n",
        )

        # 抓取需要拉取的 URL（跳过检索器已提供的内容）
        if fetch_sharing_enabled(getattr(self.researcher, "cfg", None)):
            coordinator = self._fetch_coordinator()
            urls_to_fetch = list(new_search_urls)
            for url in surfaced_urls:
                if url not in urls_to_fetch:
                    urls_to_fetch.append(url)
            if coordinator is not None and urls_to_fetch:
                scraped_content = []
                for url in urls_to_fetch:
                    item = await coordinator.fetch(url)
                    if item is not None:
                        scraped_content.append(item)
            else:
                scraped_content = await self.researcher.scraper_manager.browse_urls(
                    urls_to_fetch
                )
        else:
            scraped_content = await self.researcher.scraper_manager.browse_urls(
                new_search_urls
            )

        # 合并已提供全文的检索器内容
        scraped_content.extend(prefetched_content)

        if self.researcher.vector_store:
            self.researcher.vector_store.load(scraped_content)

        return scraped_content
