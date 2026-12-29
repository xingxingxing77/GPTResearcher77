
from __future__ import annotations

import hashlib
from dataclasses import dataclass, field
from datetime import datetime
from enum import Enum


class Origin(str, Enum):

    WEB = "web"
    MCP = "mcp"
    LOCAL = "local"
    AZURE = "azure"
    VECTORSTORE = "vectorstore"
    PREFETCHED = "prefetched"
    LEARNING = "learning"
    MEMORY = "memory"


class Purpose(str, Enum):

    SUB_QUERY = "sub_query"
    REPORT = "report"
    INTRODUCTION = "introduction"
    CONCLUSION = "conclusion"
    SUBTOPICS = "subtopics"
    SUMMARY = "summary"


@dataclass
class SourceDocument:

    url: str
    title: str
    content: str
    origin: Origin
    fetched_at: datetime = field(default_factory=datetime.now)
    citation_id: int | None = None

    def __post_init__(self) -> None:
        self.url = self.url or ""
        self.title = self.title or ""
        self.content = self.content or ""

    def dedup_key(self) -> tuple[str, str]:
        content_hash = (
            hashlib.md5(self.content.encode("utf-8")).hexdigest() if self.content else ""
        )
        return (self.url, content_hash)


@dataclass
class Learning:

    text: str
    citation_url: str = ""


@dataclass
class SubQueryStatus:

    query_id: int
    text: str
    status: str = "pending"
    evidence_refs: list[int] = field(default_factory=list)
    attempts: int = 0
    fail_reason: str = ""
    retrieval_errors: list[str] = field(default_factory=list)
    zero_reason: str = ""
    variant_queries: list[str] = field(default_factory=list)
    recovered_by: str = ""


@dataclass
class EvidenceRef:

    citation_id: int
    url: str
    content_hash: str
    first_query_id: int
    query_ids: list[int] = field(default_factory=list)


@dataclass
class FacetStatus:

    facet_id: int
    text: str
    keywords: list[str] = field(default_factory=list)
    covered_by: list[int] = field(default_factory=list)
    status: str = "uncovered"
    supplement_queries: list[str] = field(default_factory=list)
    evidence_refs: list[int] = field(default_factory=list)
    evidence_status: str = "unknown"
    variant_attempted: bool = False
    reason: str = ""
    answer_status: str = "unknown"
    answer_quote: str = ""
    answer_quote_raw: str = ""
    answer_verified_by: str = ""
    declaration_in_query: bool | None = None
    declaration_text: str = ""
    slots: list[dict] = field(default_factory=list)
    facts_source: str = ""
    report_absences: list[dict] = field(default_factory=list)
    uncovered_segments: list[str] = field(default_factory=list)


@dataclass
class TaskState:

    core_query: str = ""
    role: str | None = None
    constraints: list[str] = field(default_factory=list)
    sub_queries: list[SubQueryStatus] = field(default_factory=list)
    learnings: list[Learning] = field(default_factory=list)
    open_questions: list[str] = field(default_factory=list)
    evidence: list[EvidenceRef] = field(default_factory=list)
    facets: list[FacetStatus] = field(default_factory=list)
    plan_coverage_source: str = "off"
    plan_coverage_measured: bool = False
    plan_coverage_seconds: float = 0.0
    plan_coverage_error: str = ""
    backfill_count: int = 0
    backfill_reasons: list[str] = field(default_factory=list)
    supplement_count: int = 0
    supplemented_facets: int = 0
    supplement_recovered_facets: int = 0
    supplement_variant_attempted: int = 0
    supplement_empty: int = 0
    dropped_facets: int = 0
    plan_source: str = ""
    plan_source_reason: str = ""
    closure_meta: dict | None = None
    answer_coverage_source: str = "off"
    answer_coverage_measured: bool = False
    answer_coverage_seconds: float = 0.0
    answer_coverage_error: str = ""
    answer_coverage_retry_attempted: bool = False
    answer_coverage_retry_seconds: float = 0.0
    answer_coverage_retry_error: str = ""
    answer_coverage_retry_facets: int = 0
    answer_coverage_retry_accepted: int = 0
    declaration_gate_source: str = "off"
    declaration_gate_seconds: float = 0.0
    declaration_gate_error: str = ""


@dataclass
class Assembly:

    items: list[SourceDocument] = field(default_factory=list)
    purpose: Purpose = Purpose.REPORT
    dropped: list[tuple[int | None, str]] = field(default_factory=list)
    total_tokens: int = 0
