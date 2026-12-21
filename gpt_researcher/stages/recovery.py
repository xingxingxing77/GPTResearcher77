"""计划 109：补查阶梯（发现缺口后的五道补救工序）。

本模块收拢工作记忆的开关配置对象，并把五道补查工序收进一个固定顺序的循环。
"""

from __future__ import annotations

from dataclasses import dataclass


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
