"""计划 107：工具调用层契约（调用、结果、能力说明、命中归一化）。"""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import Enum
from typing import Any, Protocol
from uuid import uuid4

from ..context.model import Origin, SourceDocument


class ToolKind(str, Enum):
    SEARCH = "search"
    FETCH = "fetch"
    MCP = "mcp"
    MEMORY = "memory"
    MODEL = "model"


class ToolStatus(str, Enum):
    OK = "ok"
    EMPTY = "empty"
    FAILED = "failed"
    NOT_CONFIGURED = "not_configured"
    RATE_LIMITED = "rate_limited"
    TIMEOUT = "timeout"


@dataclass(frozen=True)
class Caps:
    needs_run_context: bool = False     # 构造时需要运行上下文（目前只有 MCP 检索器）
    returns_full_content: bool = False  # 结果自带全文，不需要再抓取
    supports_domain_filter: bool = True
    rate_class: str = "default"         # 限流类别：search / fetch / mcp / memory / model
    reports_outcome: bool = False       # 能否报出结局状态（plan110 起全部搜索检索器为 True）


@dataclass
class ToolCall:
    tool: str = ""
    args: dict[str, Any] = field(default_factory=dict)
    purpose: str = ""                   # 为哪个子查询（前 80 字）
    call_id: str = field(default_factory=lambda: uuid4().hex[:12])


@dataclass
class ToolResult:
    status: ToolStatus = ToolStatus.OK
    items: list[SourceDocument] = field(default_factory=list)
    raw: Any = None                     # 原始返回
    error: str = ""
    error_type: str = ""
    http_status: int | None = None
    seconds: float = 0.0
    cost_usd: float = 0.0
    cached: bool = False
    meta: dict[str, Any] = field(default_factory=dict)


class Tool(Protocol):
    name: str
    kind: ToolKind
    caps: Caps

    async def run(self, call: ToolCall, ctx: "RunContext") -> ToolResult: ...


def normalize_hit(hit: dict, *, origin: Origin | None = None) -> SourceDocument:
    """把检索器返回的一条命中归一成 SourceDocument。

    兼容两套键名：链接 href/url，正文 raw_content/content/body（按此顺序取第一个非空）。
    标题取 title/Title；来源类型缺省按网页处理（有 raw_content 时仍按调用方传入的 origin）。
    """
    hit = hit or {}
    url = hit.get("href") or hit.get("url") or hit.get("source") or ""
    title = hit.get("title") or hit.get("Title") or ""
    content = ""
    for key in ("raw_content", "content", "body", "Content"):
        value = hit.get(key)
        if value:
            content = value
            break
    if origin is None:
        source_type = str(hit.get("source_type") or "").lower()
        origin = Origin.MCP if source_type == "mcp" else Origin.WEB
    return SourceDocument(
        url=str(url),
        title=str(title),
        content=str(content),
        origin=origin,
    )


def is_full_content_hit(hit: dict) -> bool:
    """与旧判断一致：有链接、有 raw_content、且长度大于 100。"""
    if not isinstance(hit, dict):
        return False
    url = hit.get("href") or hit.get("url")
    raw_content = hit.get("raw_content")
    return bool(url and raw_content and len(raw_content) > 100)
