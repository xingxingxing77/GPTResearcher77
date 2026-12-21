"""计划 109：补查阶梯（发现缺口后的五道补救工序）。

本模块收拢工作记忆的开关配置对象，并把五道补查工序收进一个固定顺序的循环。
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Protocol, Sequence

from ..context.model import SubQueryStatus
from ..context.semantic_reuse import (
    SEMANTIC_REUSE_MAX_EVIDENCE,
    SEMANTIC_REUSE_MAX_GAPS,
    SEMANTIC_REUSE_MIN_SIMILARITY,
    SEMANTIC_REUSE_TIMEOUT_S,
)
from ..context.weak_evidence import (
    LLM_REWRITE_MAX_CONCURRENCY,
    LLM_REWRITE_MAX_GAPS,
    LLM_REWRITE_MAX_QUERIES,
    LLM_REWRITE_MAX_TOKENS,
    LLM_REWRITE_TIMEOUT_S,
    LLM_REWRITE_TOTAL_TIMEOUT_S,
    WEAK_EVIDENCE_MAX_SIMILARITY,
    WEAK_EVIDENCE_TIMEOUT_S,
)

# 失败重试与查询变体的预算（第 7.2 节表的代码常量）
RETRY_MAX_SUB_QUERIES = 3
VARIANT_MAX_GAPS = 3
VARIANT_MAX_VARIANTS = 2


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
    """失败重试（占位，任务 3 迁入实现）。"""

    name = "recovery.retry"

    def __init__(self, conductor) -> None:
        self.conductor = conductor

    def enabled(self, settings: WorkingMemorySettings) -> bool:
        return bool(settings.retry)

    async def run(self, rcx: RecoveryContext) -> None:  # pragma: no cover
        raise NotImplementedError


class QueryVariantStage:
    """查询变体（占位，任务 3 迁入实现）。"""

    name = "recovery.variants"

    def __init__(self, conductor) -> None:
        self.conductor = conductor

    def enabled(self, settings: WorkingMemorySettings) -> bool:
        return bool(settings.query_variants)

    async def run(self, rcx: RecoveryContext) -> None:  # pragma: no cover
        raise NotImplementedError


class WeakEvidenceStage:
    """弱证据检出（占位，任务 4 迁入实现）。"""

    name = "recovery.weak_evidence"

    def __init__(self, conductor) -> None:
        self.conductor = conductor

    def enabled(self, settings: WorkingMemorySettings) -> bool:
        return bool(settings.weak_evidence)

    async def run(self, rcx: RecoveryContext) -> None:  # pragma: no cover
        raise NotImplementedError


class SemanticReuseStage:
    """语义复用（占位，任务 5 迁入实现）。"""

    name = "recovery.semantic_reuse"

    def __init__(self, conductor) -> None:
        self.conductor = conductor

    def enabled(self, settings: WorkingMemorySettings) -> bool:
        return bool(settings.semantic)

    async def run(self, rcx: RecoveryContext) -> None:  # pragma: no cover
        raise NotImplementedError


class LlmRewriteStage:
    """模型改写（占位，任务 6 迁入实现）。"""

    name = "recovery.llm_rewrite"

    def __init__(self, conductor) -> None:
        self.conductor = conductor

    def enabled(self, settings: WorkingMemorySettings) -> bool:
        return bool(settings.llm_rewrite)

    async def run(self, rcx: RecoveryContext) -> None:  # pragma: no cover
        raise NotImplementedError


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
