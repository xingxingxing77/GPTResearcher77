"""上下文数据模型（M1）。

纯数据定义：零 I/O、零外部依赖（仅标准库）。全链路的唯一通货：
检索、抓取、MCP、压缩、筛选、渲染全部经由本模块的类型交接。

契约（见 plan/11-上下文管理重构执行计划.md §4）：
    C1  SourceDocument.content 永为 str；origin 必填
    C3  citation_id 由账本分配、单调递增、会话内稳定
"""

from __future__ import annotations

import hashlib
from dataclasses import dataclass, field
from datetime import datetime
from enum import Enum


class Origin(str, Enum):
    """上下文条目的来源类型。"""

    WEB = "web"
    MCP = "mcp"
    LOCAL = "local"
    AZURE = "azure"
    VECTORSTORE = "vectorstore"
    PREFETCHED = "prefetched"
    LEARNING = "learning"
    MEMORY = "memory"


class Purpose(str, Enum):
    """装配目的：决定选择链权重与渲染分区（M3/M4 消费）。"""

    SUB_QUERY = "sub_query"
    REPORT = "report"
    INTRODUCTION = "introduction"
    CONCLUSION = "conclusion"
    SUBTOPICS = "subtopics"
    SUMMARY = "summary"


@dataclass
class SourceDocument:
    """一条结构化上下文来源。

    Attributes:
        url: 来源地址；无地址的条目（如 MCP 纯文本）允许为空串。
        title: 来源标题，无则空串。
        content: 正文文本；永不为 None（契约 C1）。
        origin: 来源类型，必填。
        fetched_at: 抓取/入账时间。
        citation_id: 引用编号，由账本在入账时分配（入账前为 None）。
    """

    url: str
    title: str
    content: str
    origin: Origin
    fetched_at: datetime = field(default_factory=datetime.now)
    citation_id: int | None = None

    def __post_init__(self) -> None:
        # 契约 C1：三个文本字段永不为 None（在数据类边界防守，
        # 不依赖每个入口都记得归一化）
        self.url = self.url or ""
        self.title = self.title or ""
        self.content = self.content or ""

    def dedup_key(self) -> tuple[str, str]:
        """幂等键：(url, content 指纹)。同键重复入账视为同一来源（契约 C2）。"""
        content_hash = (
            hashlib.md5(self.content.encode("utf-8")).hexdigest() if self.content else ""
        )
        return (self.url, content_hash)


@dataclass
class Learning:
    """深度研究提炼的一条要点，可带来源引用。"""

    text: str
    citation_url: str = ""


@dataclass
class SubQueryStatus:
    """任务状态中的子查询条目（状态可流转：pending → running → done/failed）。"""

    query_id: int
    text: str
    status: str = "pending"
    evidence_refs: list[int] = field(default_factory=list)
    attempts: int = 0
    fail_reason: str = ""
    # 检索失败信号摘要（如 HTTP500 / Timeout）；由 conductor 从检索器透传
    retrieval_errors: list[str] = field(default_factory=list)
    # done 且有证据但相关性过低时的原因标记（plan/97）：weak_evidence；
    # 其余 done 且无证据时的原因标记：retrieval_error / no_evidence /
    # not_configured / unknown / processing_error（P1 补查只允许
    # retrieval_error 触发；plan110 新增 not_configured：全部检索器未配置）。
    zero_reason: str = ""
    # plan/65 r2：P1.5 变体检索时实际用过的查询（审计是否删坏内容词）
    variant_queries: list[str] = field(default_factory=list)
    # plan/95/97：缺口恢复方式（ledger_semantic / llm_rewrite；空＝未恢复）。
    recovered_by: str = ""


@dataclass
class EvidenceRef:
    """任务级证据台账的一条记录（只存元数据，不复制正文）。

    citation_id 复用 SourceDocument.citation_id（账本入账时单调分配），
    query_ids 记录哪些子查询看到过这条证据（含首次）。
    """

    citation_id: int
    url: str
    content_hash: str
    first_query_id: int
    query_ids: list[int] = field(default_factory=list)


@dataclass
class FacetStatus:
    """plan/65：原查询的一个必需方面及其计划覆盖情况。

    status 是计划层状态（uncovered / covered / supplemented）；
    evidence_status 是检索后的证据层状态（unknown / covered / missing），
    两者分开记账，避免"计划覆盖"冒充"已有证据"（plan/65 r2 §3.1）。
    """

    facet_id: int
    text: str
    keywords: list[str] = field(default_factory=list)
    covered_by: list[int] = field(default_factory=list)
    status: str = "uncovered"  # uncovered / covered / supplemented
    supplement_queries: list[str] = field(default_factory=list)
    evidence_refs: list[int] = field(default_factory=list)
    evidence_status: str = "unknown"  # unknown / covered / missing
    variant_attempted: bool = False
    reason: str = ""  # llm_empty / check_failed / parse_failed / linked_original /
    #                  truncated / cap / no_candidate / facets_cap / keywords_cap
    # plan/69：报告写完后的一次"答了没有"核对（答案层，与计划层/证据层分开记账）。
    # unknown / answered / missing；整次核对没做或没完成时全部保持 unknown。
    answer_status: str = "unknown"
    answer_quote: str = ""  # 判"已答"的方面存模型摘的报告原句
    # plan/70 修法二：模型原样摘句（校验过没过都存；不进报告、不进声明）与确认层级
    # （l1＝统一写法后精确子串；l2/l3 未实现，留作扩展；没确认为空）。
    answer_quote_raw: str = ""
    answer_verified_by: str = ""
    # plan/70 修法一：声明门结果（True/False；未判定为 None）与实际印出的方面文字。
    declaration_in_query: bool | None = None
    declaration_text: str = ""
    # plan/80：模型对方面原文拆出的信息位；空列表表示没有完成 slot 核对。
    slots: list[dict] = field(default_factory=list)
    # plan/88：信息位是否通过校验（valid / none）；none 表示没有可用事实，声明只能诚实说“未能确认”。
    facts_source: str = ""
    # plan/90：报告明确说“没有”的具体事项（item/quote），不进事实覆盖率分母。
    report_absences: list[dict] = field(default_factory=list)
    # plan/82：覆盖不全时记下的未覆盖片段（方面原文里的片段）；只有部分回答的方面才有。
    uncovered_segments: list[str] = field(default_factory=list)


@dataclass
class TaskState:
    """结构化任务状态（文章所述 To-Do 层）。

    契约 C5：learnings / open_questions 只增不改；sub_queries 的 status
    允许按 To-Do 语义流转，其余字段追加式。
    """

    core_query: str = ""
    role: str | None = None
    constraints: list[str] = field(default_factory=list)
    sub_queries: list[SubQueryStatus] = field(default_factory=list)
    learnings: list[Learning] = field(default_factory=list)
    open_questions: list[str] = field(default_factory=list)
    evidence: list[EvidenceRef] = field(default_factory=list)
    facets: list[FacetStatus] = field(default_factory=list)
    # plan/65 r2：覆盖检查账本（三态：llm / fallback / off；未测量不得报 0%）
    plan_coverage_source: str = "off"  # llm / fallback / off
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
    # plan/115：规划路径记录（merged / two_step）与回退原因
    plan_source: str = ""
    plan_source_reason: str = ""
    # plan/117：答案缺口闭环记录
    closure_meta: dict | None = None
    # plan/69：答案覆盖检查账本（四态：llm / fallback / skipped / off；未核对不得报 0%）
    answer_coverage_source: str = "off"  # llm / fallback / skipped / off
    answer_coverage_measured: bool = False
    answer_coverage_seconds: float = 0.0
    answer_coverage_error: str = ""
    # plan/82：覆盖不全时的有界补齐记账（是否发起、耗时、错误名、方面数、并入条数）。
    answer_coverage_retry_attempted: bool = False
    answer_coverage_retry_seconds: float = 0.0
    answer_coverage_retry_error: str = ""
    answer_coverage_retry_facets: int = 0
    answer_coverage_retry_accepted: int = 0
    # plan/70：声明门账本（四态：llm / fallback / skipped / off）
    declaration_gate_source: str = "off"
    declaration_gate_seconds: float = 0.0
    declaration_gate_error: str = ""


@dataclass
class Assembly:
    """一次 recall() 的装配结果（M3 起由选择链产出）。

    Attributes:
        items: 按优先级排序、携带 citation_id 的来源（契约 C15）。
        purpose: 装配目的。
        dropped: 被选择链/打包器丢弃的 (citation_id, 原因) 记录。
        total_tokens: 装配结果的 token 数（M2 打包器填充）。
    """

    items: list[SourceDocument] = field(default_factory=list)
    purpose: Purpose = Purpose.REPORT
    dropped: list[tuple[int | None, str]] = field(default_factory=list)
    total_tokens: int = 0
