"""计划 107：工具调用层契约（调用、结果、能力说明、命中归一化）。"""

from __future__ import annotations

import logging
from dataclasses import dataclass, field
from enum import Enum
from typing import Any, Protocol
from uuid import uuid4

from ..context.context_model import Origin, SourceDocument

logger = logging.getLogger(__name__)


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


def normalize_tool_payload(tool_name: str, result: Any) -> list[dict]:
    """将 MCP 工具结果整理为搜索结果格式（原样搬自 mcp/research.py 的 _process_tool_result）。"""
    search_results = []
    
    try:
        # 1) 优先处理带 structured_content/content 的 MCP 结果封装
        if isinstance(result, dict) and ("structured_content" in result or "content" in result):
            search_results = []
            # 存在 structured_content 时优先使用
            structured = result.get("structured_content")
            if isinstance(structured, dict):
                items = structured.get("results")
                if isinstance(items, list):
                    for i, item in enumerate(items):
                        if isinstance(item, dict):
                            search_results.append({
                                "title": item.get("title", f"Result from {tool_name} #{i+1}"),
                                "href": item.get("href", item.get("url", f"mcp://{tool_name}/{i}")),
                                "body": item.get("body", item.get("content", str(item)))
                            })
                # 若没有 items 数组但 structured 是字典，则按单条处理
                elif isinstance(structured, dict):
                    search_results.append({
                        "title": structured.get("title", f"Result from {tool_name}"),
                        "href": structured.get("href", structured.get("url", f"mcp://{tool_name}")),
                        "body": structured.get("body", structured.get("content", str(structured)))
                    })
            # 没有结果时回退到 content（MCP 规范：{type: text, text: ...} 列表）
            if not search_results:
                content_field = result.get("content")
                if isinstance(content_field, list):
                    texts = []
                    for part in content_field:
                        if isinstance(part, dict):
                            if part.get("type") == "text" and isinstance(part.get("text"), str):
                                texts.append(part["text"])
                            elif "text" in part:
                                texts.append(str(part.get("text")))
                            else:
                                # 无法识别的片段，转为字符串
                                texts.append(str(part))
                        else:
                            texts.append(str(part))
                    body_text = "\n\n".join([t for t in texts if t])
                elif isinstance(content_field, str):
                    body_text = content_field
                else:
                    body_text = str(result)
                search_results.append({
                    "title": f"Result from {tool_name}",
                    "href": f"mcp://{tool_name}",
                    "body": body_text,
                })
            return search_results

        # 2) 若结果本身是列表，则逐项处理
        if isinstance(result, list):
            # 结果已是列表，逐项处理
            for i, item in enumerate(result):
                if isinstance(item, dict):
                    # 含必需字段时直接使用
                    if "title" in item and ("content" in item or "body" in item):
                        search_result = {
                            "title": item.get("title", ""),
                            "href": item.get("href", item.get("url", f"mcp://{tool_name}/{i}")),
                            "body": item.get("body", item.get("content", str(item))),
                        }
                        search_results.append(search_result)
                    else:
                        # 用通用标题构造一条搜索结果
                        search_result = {
                            "title": f"Result from {tool_name}",
                            "href": f"mcp://{tool_name}/{i}",
                            "body": str(item),
                        }
                        search_results.append(search_result)
        # 3) 若结果是字典（非 MCP 封装），作为单条搜索结果
        elif isinstance(result, dict):
            # 结果是字典时，作为单条搜索结果
            search_result = {
                "title": result.get("title", f"Result from {tool_name}"),
                "href": result.get("href", result.get("url", f"mcp://{tool_name}")),
                "body": result.get("body", result.get("content", str(result))),
            }
            search_results.append(search_result)
        else:
            # 其他类型统一转为字符串，作为单条搜索结果
            search_result = {
                "title": f"Result from {tool_name}",
                "href": f"mcp://{tool_name}",
                "body": str(result),
            }
            search_results.append(search_result)
            
    except Exception as e:
        logger.error(f"处理来自 {tool_name} 的工具结果时出错：{e}")
        # 回退：构造一条基础结果
        search_result = {
            "title": f"Result from {tool_name}",
            "href": f"mcp://{tool_name}",
            "body": str(result),
        }
        search_results.append(search_result)
    
    return search_results
