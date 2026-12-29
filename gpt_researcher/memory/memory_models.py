# -*- coding: utf-8 -*-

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

    documents: list[SourceDocument] = field(default_factory=list)
    scores: list[float] = field(default_factory=list)
    memory_ids: list[str] = field(default_factory=list)
    dropped: list[tuple[str, str]] = field(default_factory=list)
    tokens: int = 0
    gaps: list[str] = field(default_factory=list)


@dataclass
class WriteResult:

    status: str
    memory_id: str | None = None
    summary: str | None = None
    error: str | None = None
