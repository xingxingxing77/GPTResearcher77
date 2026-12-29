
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
    needs_run_context: bool = False
    returns_full_content: bool = False
    supports_domain_filter: bool = True
    rate_class: str = "default"
    reports_outcome: bool = False


@dataclass
class ToolCall:
    tool: str = ""
    args: dict[str, Any] = field(default_factory=dict)
    purpose: str = ""
    call_id: str = field(default_factory=lambda: uuid4().hex[:12])


@dataclass
class ToolResult:
    status: ToolStatus = ToolStatus.OK
    items: list[SourceDocument] = field(default_factory=list)
    raw: Any = None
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
    if not isinstance(hit, dict):
        return False
    url = hit.get("href") or hit.get("url")
    raw_content = hit.get("raw_content")
    return bool(url and raw_content and len(raw_content) > 100)


def normalize_tool_payload(tool_name: str, result: Any) -> list[dict]:
    search_results = []
    
    try:
        if isinstance(result, dict) and ("structured_content" in result or "content" in result):
            search_results = []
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
                elif isinstance(structured, dict):
                    search_results.append({
                        "title": structured.get("title", f"Result from {tool_name}"),
                        "href": structured.get("href", structured.get("url", f"mcp://{tool_name}")),
                        "body": structured.get("body", structured.get("content", str(structured)))
                    })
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

        if isinstance(result, list):
            for i, item in enumerate(result):
                if isinstance(item, dict):
                    if "title" in item and ("content" in item or "body" in item):
                        search_result = {
                            "title": item.get("title", ""),
                            "href": item.get("href", item.get("url", f"mcp://{tool_name}/{i}")),
                            "body": item.get("body", item.get("content", str(item))),
                        }
                        search_results.append(search_result)
                    else:
                        search_result = {
                            "title": f"Result from {tool_name}",
                            "href": f"mcp://{tool_name}/{i}",
                            "body": str(item),
                        }
                        search_results.append(search_result)
        elif isinstance(result, dict):
            search_result = {
                "title": result.get("title", f"Result from {tool_name}"),
                "href": result.get("href", result.get("url", f"mcp://{tool_name}")),
                "body": result.get("body", result.get("content", str(result))),
            }
            search_results.append(search_result)
        else:
            search_result = {
                "title": f"Result from {tool_name}",
                "href": f"mcp://{tool_name}",
                "body": str(result),
            }
            search_results.append(search_result)
            
    except Exception as e:
        logger.error(f"处理来自 {tool_name} 的工具结果时出错：{e}")
        search_result = {
            "title": f"Result from {tool_name}",
            "href": f"mcp://{tool_name}",
            "body": str(result),
        }
        search_results.append(search_result)
    
    return search_results
