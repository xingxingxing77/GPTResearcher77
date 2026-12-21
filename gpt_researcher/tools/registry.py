"""计划 107：检索器注册表（名称、导入路径、类名、能力说明的唯一来源）。"""

from __future__ import annotations

import importlib
from dataclasses import dataclass
from typing import Any

from .contract import Caps

_MCP_CAPS = Caps(needs_run_context=True, rate_class="mcp", reports_outcome=True)
_FULL_CONTENT_CAPS = Caps(returns_full_content=True, reports_outcome=True)
_CUSTOM_CAPS = Caps(returns_full_content=True, reports_outcome=True)
_DEFAULT_CAPS = Caps(reports_outcome=True)


@dataclass(frozen=True)
class RetrieverSpec:
    name: str            # "tavily"
    import_path: str     # "gpt_researcher.retrievers.tavily.tavily_search"
    class_name: str      # "TavilySearch"
    caps: Caps = Caps()


def _spec(name: str, module: str, class_name: str, caps: Caps = _DEFAULT_CAPS) -> RetrieverSpec:
    return RetrieverSpec(
        name=name,
        import_path=f"gpt_researcher.retrievers.{module}",
        class_name=class_name,
        caps=caps,
    )


_SPECS: tuple[RetrieverSpec, ...] = (
    _spec("arxiv", "arxiv.arxiv", "ArxivSearch"),
    _spec("bing", "bing.bing", "BingSearch"),
    _spec("bocha", "bocha.bocha", "BoChaSearch"),
    _spec("brave", "brave.brave", "BraveSearch"),
    _spec("crw", "crw.crw", "CRWRetriever"),
    _spec("custom", "custom.custom", "CustomRetriever", _CUSTOM_CAPS),
    _spec("duckduckgo", "duckduckgo.duckduckgo", "Duckduckgo"),
    _spec("exa", "exa.exa", "ExaSearch"),
    _spec("getxapi", "getxapi.getxapi", "GetXAPISearch"),
    _spec("google", "google.google", "GoogleSearch"),
    _spec("groundroute", "groundroute.groundroute", "GroundRouteSearch"),
    _spec("mcp", "mcp.retriever", "MCPRetriever", _MCP_CAPS),
    _spec("openalex", "openalex.openalex", "OpenAlexSearch"),
    _spec("pubmed_central", "pubmed_central.pubmed_central", "PubMedCentralSearch", _FULL_CONTENT_CAPS),
    _spec("searchapi", "searchapi.searchapi", "SearchApiSearch"),
    _spec("searx", "searx.searx", "SearxSearch"),
    _spec("semantic_scholar", "semantic_scholar.semantic_scholar", "SemanticScholarSearch"),
    _spec("serpapi", "serpapi.serpapi", "SerpApiSearch"),
    _spec("serper", "serper.serper", "SerperSearch"),
    _spec("tavily", "tavily.tavily_search", "TavilySearch"),
    _spec("xquik", "xquik.xquik", "XquikSearch"),
)

SEARCH_RETRIEVERS: dict[str, RetrieverSpec] = {spec.name: spec for spec in _SPECS}
_CLASS_CACHE: dict[str, type | None] = {}
_CAPS_BY_CLASS: dict[type, Caps] = {}


def retriever_class(spec: RetrieverSpec | str) -> type | None:
    """惰性导入并缓存检索器类；名称未知返回 None。"""
    if isinstance(spec, RetrieverSpec):
        name = spec.name
        item = spec
        cache_key = f"{spec.import_path}:{spec.class_name}"
    else:
        name = str(spec or "")
        item = SEARCH_RETRIEVERS.get(name)
        if item is None:
            return None
        cache_key = name
    if cache_key in _CLASS_CACHE:
        return _CLASS_CACHE[cache_key]
    try:
        module = importlib.import_module(item.import_path)
        cls = getattr(module, item.class_name)
    except Exception:  # noqa: BLE001 —— 导入失败（缺依赖等）按未知处理
        cls = None
    _CLASS_CACHE[cache_key] = cls
    if cls is not None:
        _CAPS_BY_CLASS[cls] = item.caps
    return cls


def _spec_for(cls_or_name: Any) -> RetrieverSpec | None:
    if isinstance(cls_or_name, str):
        return SEARCH_RETRIEVERS.get(cls_or_name)
    if isinstance(cls_or_name, RetrieverSpec):
        return cls_or_name
    if isinstance(cls_or_name, type):
        for spec in _SPECS:
            if retriever_class(spec) is cls_or_name:
                return spec
    return None


def retriever_caps(cls_or_name: Any) -> Caps:
    """按类、类名或规格取能力说明；未知返回默认值。"""
    spec = _spec_for(cls_or_name)
    return spec.caps if spec is not None else Caps()


def retriever_name(cls: Any) -> str:
    """按类身份反查名称；查不到返回类名小写。"""
    spec = _spec_for(cls)
    if spec is not None:
        return spec.name
    return getattr(cls, "__name__", str(cls)).lower()


def is_mcp_retriever(cls_or_name: Any) -> bool:
    """是否 MCP 检索器：按类身份或注册名判断，不看类名里是否含某个词。"""
    if isinstance(cls_or_name, str):
        return cls_or_name == "mcp"
    if isinstance(cls_or_name, type):
        spec = _spec_for(cls_or_name)
        if spec is not None:
            return spec.name == "mcp"
        return cls_or_name.__name__ == "MCPRetriever"
    return False


def search_retriever_names() -> list[str]:
    return sorted(SEARCH_RETRIEVERS)
