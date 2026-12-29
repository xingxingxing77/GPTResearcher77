
from __future__ import annotations

import asyncio
import logging
from typing import Any

from ..events import get_event_bus_for
from ..tools.adapters.search import SearchTool
from ..tools.contract import ToolCall
from ..tools.executor import RunContext, ToolExecutor
from ..tools.registry import RetrieverSpec, is_mcp_retriever, retriever_caps, retriever_name

logger = logging.getLogger("research")

__all__ = ["MultiSourceOrchestrator"]


class MultiSourceOrchestrator:

    def __init__(self, researcher) -> None:
        self.researcher = researcher
        self.logger = logging.getLogger("research")
        self._mcp_results_cache: list[dict] | None = None
        self._mcp_cache_lock = asyncio.Lock()
        self._mcp_query_count = 0


    @staticmethod
    def split_retrievers(retrievers: list) -> tuple[list, list]:
        mcp = [r for r in retrievers if is_mcp_retriever(r)]
        non_mcp = [r for r in retrievers if not is_mcp_retriever(r)]
        return mcp, non_mcp

    def tavily_mcp_redundant(self, mcp_retrievers: list, non_mcp_retrievers: list) -> bool:
        if not mcp_retrievers or not non_mcp_retrievers:
            return False
        has_direct_tavily = any(
            getattr(r, "__name__", "").lower() == "tavilysearch" for r in non_mcp_retrievers
        )
        if not has_direct_tavily:
            return False
        configs = getattr(self.researcher, "mcp_configs", None) or []
        if not configs:
            return False
        def _is_tavily_mcp(cfg: dict) -> bool:
            name = str(cfg.get("name", "")).lower()
            args = " ".join(str(a) for a in (cfg.get("args") or [])).lower()
            command = str(cfg.get("command", "")).lower()
            blob = f"{name} {args} {command}"
            return "tavily" in blob

        return all(isinstance(c, dict) and _is_tavily_mcp(c) for c in configs)


    def get_strategy(self) -> str:
        if hasattr(self.researcher, "mcp_strategy") and self.researcher.mcp_strategy is not None:
            return self.researcher.mcp_strategy
        if hasattr(self.researcher.cfg, "mcp_strategy"):
            return self.researcher.cfg.mcp_strategy
        return "fast"

    async def ensure_cache(self, query: str) -> None:
        mcp_retrievers, _ = self.split_retrievers(self.researcher.retrievers)
        mcp_strategy = self.get_strategy()
        events = get_event_bus_for(self.researcher)

        async with self._mcp_cache_lock:
            if mcp_retrievers and self._mcp_results_cache is None:
                if mcp_strategy == "disabled":
                    self.logger.info("MCP 已按策略禁用，跳过 MCP 研究")
                    events.progress("mcp_disabled", "⚡ 已根据配置禁用 MCP 研究")
                elif mcp_strategy == "fast":
                    self.logger.info("MCP 快速策略：使用原始查询运行一次")
                    events.progress(
                        "mcp_optimization",
                        "🚀 MCP 快速模式：仅对主查询运行一次（性能优先）",
                    )

                    mcp_context = await self.run_for_queries([query], mcp_retrievers)
                    self._mcp_results_cache = mcp_context
                    self.logger.info(f"MCP 结果已缓存：共 {len(mcp_context)} 条上下文")
                elif mcp_strategy == "deep":
                    self.logger.info("MCP 深度策略：将对所有查询运行")
                    events.progress(
                        "mcp_comprehensive",
                        "🔍 MCP 深度模式：将为每个子查询分别运行（全面模式）",
                    )
                else:
                    self.logger.warning(f"未知的 MCP 策略“{mcp_strategy}”，默认使用快速模式")
                    mcp_context = await self.run_for_queries([query], mcp_retrievers)
                    self._mcp_results_cache = mcp_context
                    self.logger.info(f"MCP 结果已缓存：共 {len(mcp_context)} 条上下文")

    async def for_sub_query(self, sub_query: str, mcp_retrievers: list) -> list[dict]:
        if not mcp_retrievers:
            return []
        mcp_strategy = self.get_strategy()
        events = get_event_bus_for(self.researcher)

        if mcp_strategy == "disabled":
            self.logger.info(f"子查询已禁用 MCP：{sub_query}")
            return []
        if mcp_strategy == "fast" and self._mcp_results_cache is not None:
            mcp_context = self._mcp_results_cache.copy()
            events.progress(
                "mcp_cache_reuse",
                f"♻️ 正在复用 {len(mcp_context)} 个来源的缓存 MCP 结果：{sub_query}",
            )
            self.logger.info(f"已为子查询复用 {len(mcp_context)} 条缓存 MCP 结果：{sub_query}")
            return mcp_context
        if mcp_strategy == "deep":
            self.logger.info(f"正在对以下内容运行 MCP 深度研究：{sub_query}")
            events.progress(
                "mcp_comprehensive_run",
                f"🔍 正在对以下内容运行 MCP 深度研究：{sub_query}",
            )
            return await self.run_for_queries([sub_query], mcp_retrievers)

        self.logger.warning("MCP 缓存不可用，回退为按子查询执行")
        events.progress(
            "mcp_fallback",
            f"🔌 MCP 缓存不可用，正在对以下内容运行 MCP 研究：{sub_query}",
        )
        return await self.run_for_queries([sub_query], mcp_retrievers)


    async def run_for_queries(self, queries: list, mcp_retrievers: list) -> list[dict]:
        all_mcp_context: list[dict] = []
        events = get_event_bus_for(self.researcher)

        for i, query in enumerate(queries, 1):
            self.logger.info(f"正在执行 MCP 研究，查询 {i}/{len(queries)}：{query}")

            for retriever in mcp_retrievers:
                try:
                    mcp_results = await self._run_retriever(retriever, query)
                    if mcp_results:
                        for result in mcp_results:
                            content = result.get("body", "")
                            url = result.get("href", "")
                            title = result.get("title", "")

                            if content:
                                all_mcp_context.append(
                                    {
                                        "content": content,
                                        "url": url,
                                        "title": title,
                                        "query": query,
                                        "source_type": "mcp",
                                    }
                                )

                        self.logger.info(f"已为查询添加 {len(mcp_results)} 条 MCP 结果：{query}")

                        events.progress(
                            "mcp_results_cached",
                            f"✅ 已缓存第 {i}/{len(queries)} 个查询的 {len(mcp_results)} 条 MCP 结果",
                        )
                except Exception as e:
                    self.logger.error(f"查询“{query}”的 MCP 研究出错：{e}")
                    events.progress(
                        "mcp_cache_error",
                        f"⚠️ 查询 {i} 的 MCP 研究出错，将继续使用其他来源",
                    )

        return all_mcp_context

    async def _run_retriever(self, retriever, query: str) -> list:
        retriever_label = retriever.__name__
        events = get_event_bus_for(self.researcher)

        self.logger.info(f"正在使用 {retriever_label} 执行 MCP 研究，查询：{query}")

        try:
            events.progress(
                "mcp_retrieval_stage1",
                f"🧠 阶段 1：正在为以下查询挑选最合适的 MCP 工具：{query}",
            )
            spec = RetrieverSpec(
                name=retriever_name(retriever),
                import_path=retriever.__module__,
                class_name=retriever.__name__,
                caps=retriever_caps(retriever),
            )
            ctx = RunContext.from_researcher(self.researcher)
            ctx.query_domains = list(self.researcher.query_domains or [])
            executor = getattr(self.researcher, "tool_executor", None) or ToolExecutor(events)
            outcome = await executor.run(
                SearchTool(spec),
                ToolCall(
                    tool=f"search.{spec.name}",
                    args={
                        "query": query,
                        "query_domains": list(self.researcher.query_domains or []),
                        "max_results": self.researcher.cfg.max_search_results_per_query,
                    },
                    purpose=str(query)[:80],
                ),
                ctx,
            )
            results = outcome.raw if outcome.raw is not None else []

            if results:
                result_count = len(results)
                self.logger.info(f"MCP 研究完成：从 {retriever_label} 获得 {result_count} 条结果")

                events.progress(
                    "mcp_research_complete",
                    f"🎯 MCP 研究已完成：获得 {result_count} 条有效结果",
                )

                return results

            self.logger.info(f"{retriever_label} 的 MCP 研究未返回结果")
            events.progress(
                "mcp_no_results",
                f"ℹ️ 未通过 MCP 找到与以下查询相关的信息：{query}",
            )
            return []

        except Exception as e:
            self.logger.error(f"使用 {retriever_label} 进行 MCP 研究时出错：{str(e)}")
            events.progress(
                "mcp_research_error",
                f"⚠️ MCP 研究出错：{str(e)}，将继续使用其他来源",
            )
            return []

    @property
    def cache_size(self) -> int:
        return len(self._mcp_results_cache) if self._mcp_results_cache else 0
