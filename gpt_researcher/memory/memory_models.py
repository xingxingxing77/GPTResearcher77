# -*- coding: utf-8 -*-
"""情景记忆数据模型（供 SQLite 历史存储与 Qdrant 适配器共用，避免循环导入）。"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime

from ..context.context_model import SourceDocument

__all__ = [
    "EpisodicMemoryRecord",
    "RecallResult",
    "RunSnapshot",
    "WriteResult",
]


@dataclass
class EpisodicMemoryRecord:
    """一条情景记忆；embedding 在落库时转为归一化 float32。"""

    id: str
    scope: str
    query: str
    summary: str
    source_urls: list[str]
    embedding: list[float]
    embedding_model: str
    embedding_dim: int
    run_id: str
    summary_hash: str
    created_at: datetime
    last_used_at: datetime | None = None
    use_count: int = 0
    status: str = "active"

    def __post_init__(self) -> None:
        self.source_urls = list(self.source_urls or [])
        if self.embedding_dim != len(self.embedding):
            raise ValueError("embedding_dim 与 embedding 长度不一致")


@dataclass
class RunSnapshot:
    """一次顶层研究的摘要输入；context_text 不含记忆前缀。"""

    run_id: str
    query: str
    sub_queries: list[str]
    context_text: str
    source_urls: list[str]
    report_type: str = ""
    report_source: str = ""

    def __post_init__(self) -> None:
        self.sub_queries = list(self.sub_queries or [])
        self.source_urls = list(self.source_urls or [])
        self.context_text = self.context_text or ""


@dataclass
class RecallResult:
    """一次召回的结果；scores/memory_ids 与 documents 一一对应。"""

    documents: list[SourceDocument] = field(default_factory=list)
    scores: list[float] = field(default_factory=list)
    memory_ids: list[str] = field(default_factory=list)
    dropped: list[tuple[str, str]] = field(default_factory=list)
    tokens: int = 0
    # plan/47：复合题缺口表达——分解出的子问题里，未被交付记忆覆盖的那些。
    gaps: list[str] = field(default_factory=list)


@dataclass
class WriteResult:
    """一次情景记忆写入的结果。"""

    status: str
    memory_id: str | None = None
    summary: str | None = None
    error: str | None = None
