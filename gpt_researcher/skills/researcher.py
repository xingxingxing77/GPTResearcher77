"""GPT Researcher 的研究执行技能。

本模块提供 ResearchConductor 类，负责管理与协调研究流程，
包括查询规划、网络搜索与上下文汇聚。
"""

import asyncio
import logging
import os
import random

from ..actions.agent_creator import choose_agent
from ..actions.query_processing import get_search_results, plan_research_outline
from ..actions.utils import stream_output
from ..document import DocumentLoader, LangChainDocumentLoader, OnlineDocumentLoader
from ..utils.enum import ReportSource, ReportType
from ..utils.logging_config import get_json_handler


class ResearchConductor:
    """管理与协调研究流程。

    该类负责主要研究工作流，包括规划研究查询、执行网络搜索、
    管理 MCP 检索器，以及从各类来源汇聚上下文。

    Attributes:
        researcher: 所属的 GPTResearcher 实例。
        logger: 用于记录研究事件的 logger。
        json_handler: JSON 日志处理器。
    """

    def __init__(self, researcher):
        """初始化 ResearchConductor。

        Args:
            researcher: 拥有该执行器的 GPTResearcher 实例。
        """
        self.researcher = researcher
        self.logger = logging.getLogger('research')
        self.json_handler = get_json_handler()
        # 为 MCP 结果添加缓存，避免重复调用
        self._mcp_results_cache = None
        # 在并发研究时保护缓存写入
        self._mcp_cache_lock = asyncio.Lock()
        # 记录 MCP 查询次数，用于平衡模式
        self._mcp_query_count = 0

    async def plan_research(self, query, query_domains=None):
        """获取查询对应的子查询
        Args:
            query: 原始查询
        Returns:
            查询列表
        """
        await stream_output(
            "logs",
            "planning_research",
            f"🌐 Browsing the web to learn more about the task: {query}...",
            self.researcher.websocket,
        )

        search_results = await get_search_results(
            query,
            self.researcher.retrievers[0],
            query_domains,
            researcher=self.researcher,
            max_results=self.researcher.cfg.max_search_results_per_query,
        )
        self.logger.info(f"Initial search results obtained: {len(search_results)} results")

        await stream_output(
            "logs",
            "planning_research",
            f"🤔 Planning the research strategy and subtasks...",
            self.researcher.websocket,
        )

        retriever_names = [r.__name__ for r in self.researcher.retrievers]
        # 去掉重复日志——该信息将统一在 conduct_research 中记录一次

        # 生成大纲，同时传入原始查询，预热搜索结果，角色提示词，配置
        outline = await plan_research_outline(
            query=query,
            search_results=search_results,
            agent_role_prompt=self.researcher.role,
            cfg=self.researcher.cfg,
            parent_query=self.researcher.parent_query,
            report_type=self.researcher.report_type,
            # 调用花费记账
            cost_callback=self.researcher.add_costs,
            # 检索器类名列表
            retriever_names=retriever_names,  # Pass retriever names for MCP optimization
            **self.researcher.kwargs
        )
        self.logger.info(f"Research outline planned: {outline}")
        return outline

    async def conduct_research(self):
        """运行 GPT Researcher 执行研究"""
        if self.json_handler:
            self.json_handler.update_content("query", self.researcher.query)
        
        self.logger.info(f"Starting research for query: {self.researcher.query}")
        
        # 在研究开始时记录当前启用的检索器
        retriever_names = [r.__name__ for r in self.researcher.retrievers]
        self.logger.info(f"Active retrievers: {retriever_names}")
        
        # 注意：这里刻意不清空 visited_urls。它可能由父研究者共享
        # （例如详细报告会把已积累的 URL 传给每个子主题研究者），
        # 以免已经抓取过的 URL 被重复拉取。
        research_data = []

        if self.researcher.verbose:
            await stream_output(
                "logs",
                "starting_research",
                f"🔍 Starting the research task for '{self.researcher.query}'...",
                self.researcher.websocket,
            )
            await stream_output(
                "logs",
                "agent_generated",
                self.researcher.agent,
                self.researcher.websocket
            )

        # 若尚未确定，则选择智能体与角色
        if not (self.researcher.agent and self.researcher.role):
            self.researcher.agent, self.researcher.role = await choose_agent(
                query=self.researcher.query,
                cfg=self.researcher.cfg,
                parent_query=self.researcher.parent_query,
                cost_callback=self.researcher.add_costs,
                headers=self.researcher.headers,
                prompt_family=self.researcher.prompt_family
            )
                
        # 检查是否配置了 MCP 检索器
        has_mcp_retriever = any("mcpretriever" in r.__name__.lower() for r in self.researcher.retrievers)
        if has_mcp_retriever:
            self.logger.info("MCP retrievers configured and will be used with standard research flow")

        # 根据来源类型执行研究
        if self.researcher.source_urls:
            self.logger.info("Using provided source URLs")
            research_data = await self._get_context_by_urls(self.researcher.source_urls)
            if research_data and len(research_data) == 0 and self.researcher.verbose:
                await stream_output(
                    "logs",
                    "answering_from_memory",
                    f"🧐 I was unable to find relevant context in the provided sources...",
                    self.researcher.websocket,
                )
            if self.researcher.complement_source_urls:
                self.logger.info("Complementing with web search")
                additional_research = await self._get_context_by_web_search(self.researcher.query, [], self.researcher.query_domains)
                research_data += ' '.join(additional_research)
        elif self.researcher.report_source == ReportSource.Web.value:
            self.logger.info("Using web search with all configured retrievers")
            research_data = await self._get_context_by_web_search(self.researcher.query, [], self.researcher.query_domains)
        elif self.researcher.report_source == ReportSource.Local.value:
            self.logger.info("Using local search")
            document_data = await DocumentLoader(self.researcher.cfg.doc_path).load()
            self.logger.info(f"Loaded {len(document_data)} documents")
            if self.researcher.vector_store:
                self.researcher.vector_store.load(document_data)

            research_data = await self._get_context_by_web_search(self.researcher.query, document_data, self.researcher.query_domains)
        # 混合搜索：同时包含本地文档与网络来源
        elif self.researcher.report_source == ReportSource.Hybrid.value:
            if self.researcher.document_urls:
                document_data = await OnlineDocumentLoader(self.researcher.document_urls).load()
            else:
                document_data = await DocumentLoader(self.researcher.cfg.doc_path).load()
            if self.researcher.vector_store:
                self.researcher.vector_store.load(document_data)
            # 本地文档与网络两条链路互相独立，因此并发执行；
            # visited_urls 仍会在两者间去重。
            docs_context, web_context = await asyncio.gather(
                self._get_context_by_web_search(self.researcher.query, document_data, self.researcher.query_domains),
                self._get_context_by_web_search(self.researcher.query, [], self.researcher.query_domains),
            )
            research_data = self.researcher.prompt_family.join_local_web_documents(docs_context, web_context)
        elif self.researcher.report_source == ReportSource.Azure.value:
            from ..document.azure_document_loader import AzureDocumentLoader
            azure_loader = AzureDocumentLoader(
                container_name=os.getenv("AZURE_CONTAINER_NAME"),
                connection_string=os.getenv("AZURE_CONNECTION_STRING")
            )
            azure_files = await azure_loader.load()
            document_data = await DocumentLoader(azure_files).load()  # Reuse existing loader
            research_data = await self._get_context_by_web_search(self.researcher.query, document_data)
            
        elif self.researcher.report_source == ReportSource.LangChainDocuments.value:
            langchain_documents_data = await LangChainDocumentLoader(
                self.researcher.documents
            ).load()
            if self.researcher.vector_store:
                self.researcher.vector_store.load(langchain_documents_data)
            research_data = await self._get_context_by_web_search(
                self.researcher.query, langchain_documents_data, self.researcher.query_domains
            )
        elif self.researcher.report_source == ReportSource.LangChainVectorStore.value:
            research_data = await self._get_context_by_vectorstore(self.researcher.query, self.researcher.vector_store_filter)

        # 对来源进行排序与筛选
        self.researcher.context = research_data
        if self.researcher.cfg.curate_sources:
            self.logger.info("Curating sources")
            curated = await self.researcher.source_curator.curate_sources(research_data)
            # curate_sources() 返回带 Title/Content/Source 键的 List[dict]。
            # 统一转为 str，避免下游代码（如 "\n".join、.split()、len()）
            # 因 researcher.context 不是字符串而报错。
            if isinstance(curated, list):
                self.researcher.context = "\n\n".join(
                    "Title: {title}\nContent: {content}\nSource: {source}".format(
                        title=s.get("Title", ""),
                        content=s.get("Content", ""),
                        source=s.get("Source", ""),
                    ) if isinstance(s, dict) else str(s)
                    for s in curated
                )
            else:
                self.researcher.context = curated

        if self.researcher.verbose:
            await stream_output(
                "logs",
                "research_step_finalized",
                f"Finalized research step.\n💸 Total Research Costs: ${self.researcher.get_costs()}",
                self.researcher.websocket,
            )
            if self.json_handler:
                self.json_handler.update_content("costs", self.researcher.get_costs())
                self.json_handler.update_content("context", self.researcher.context)

        self.logger.info(f"Research completed. Context size: {len(str(self.researcher.context))}")
        return self.researcher.context

    async def _get_context_by_urls(self, urls):
        """抓取并压缩给定 URL 的上下文"""
        self.logger.info(f"Getting context from URLs: {urls}")
        
        new_search_urls = await self._get_new_urls(urls)
        self.logger.info(f"New URLs to process: {new_search_urls}")

        scraped_content = await self.researcher.scraper_manager.browse_urls(new_search_urls)
        self.logger.info(f"Scraped content from {len(scraped_content)} URLs")

        if self.researcher.vector_store:
            self.researcher.vector_store.load(scraped_content)

        context = await self.researcher.context_manager.get_similar_content_by_query(
            self.researcher.query, scraped_content
        )
        return context

    # 其他方法可参照此方式补充日志……

    async def _get_context_by_vectorstore(self, query, filter: dict | None = None):
        """
        通过向量库检索生成研究任务的上下文
        Returns:
            context: 上下文列表
        """
        self.logger.info(f"Starting vectorstore search for query: {query}")
        context = []
        # 生成子查询（包含原始查询）
        sub_queries = await self.plan_research(query)
        # 若非子研究者，则把原始查询也加入研究，以获得更好结果
        if self.researcher.report_type != "subtopic_report":
            sub_queries.append(query)

        if self.researcher.verbose:
            await stream_output(
                "logs",
                "subqueries",
                f"🗂️  I will conduct my research based on the following queries: {sub_queries}...",
                self.researcher.websocket,
                True,
                sub_queries,
            )

        # 使用 asyncio.gather 异步处理各子查询
        context = await asyncio.gather(
            *[
                self._process_sub_query_with_vectorstore(sub_query, filter)
                for sub_query in sub_queries
            ]
        )
        return context

    async def _get_context_by_web_search(self, query, scraped_data: list | None = None, query_domains: list | None = None):
        """
        通过搜索查询并抓取结果来生成研究任务的上下文
        Returns:
            context: 上下文列表
        """
        self.logger.info(f"Starting web search for query: {query}")
        
        if scraped_data is None:
            scraped_data = []
        if query_domains is None:
            query_domains = []

        # **可配置的 MCP 优化：控制 MCP 策略**
        mcp_retrievers = [r for r in self.researcher.retrievers if "mcpretriever" in r.__name__.lower()]
        
        # 获取 MCP 策略配置
        mcp_strategy = self._get_mcp_strategy()
        
        # 加锁，使并发的研究轮次（如混合模式）只填充一次
        # MCP 缓存，而不是同时跑两次相同的 MCP 研究。
        async with self._mcp_cache_lock:
            if mcp_retrievers and self._mcp_results_cache is None:
                if mcp_strategy == "disabled":
                    # MCP 已禁用——完全跳过 MCP 研究
                    self.logger.info("MCP disabled by strategy, skipping MCP research")
                    if self.researcher.verbose:
                        await stream_output(
                            "logs",
                            "mcp_disabled",
                            f"⚡ MCP research disabled by configuration",
                            self.researcher.websocket,
                        )
                elif mcp_strategy == "fast":
                    # 快速：用原始查询执行一次 MCP
                    self.logger.info("MCP fast strategy: Running once with original query")
                    if self.researcher.verbose:
                        await stream_output(
                            "logs",
                            "mcp_optimization",
                            f"🚀 MCP Fast: Running once for main query (performance mode)",
                            self.researcher.websocket,
                        )

                    # 用原始查询执行一次 MCP 研究
                    mcp_context = await self._execute_mcp_research_for_queries([query], mcp_retrievers)
                    self._mcp_results_cache = mcp_context
                    self.logger.info(f"MCP results cached: {len(mcp_context)} total context entries")
                elif mcp_strategy == "deep":
                    # 深度：对所有查询都执行 MCP（原有行为）——交给逐查询执行
                    self.logger.info("MCP deep strategy: Will run for all queries")
                    if self.researcher.verbose:
                        await stream_output(
                            "logs",
                            "mcp_comprehensive",
                            f"🔍 MCP Deep: Will run for each sub-query (thorough mode)",
                            self.researcher.websocket,
                        )
                    # 不缓存——让每个子查询单独执行 MCP
                else:
                    # 未知策略——默认按快速模式处理
                    self.logger.warning(f"Unknown MCP strategy '{mcp_strategy}', defaulting to fast")
                    mcp_context = await self._execute_mcp_research_for_queries([query], mcp_retrievers)
                    self._mcp_results_cache = mcp_context
                    self.logger.info(f"MCP results cached: {len(mcp_context)} total context entries")

        # 生成子查询（包含原始查询）
        sub_queries = await self.plan_research(query, query_domains)
        self.logger.info(f"Generated sub-queries: {sub_queries}")
        
        # 若非子研究者，则把原始查询也加入研究，以获得更好结果
        if self.researcher.report_type != "subtopic_report":
            sub_queries.append(query)

        if self.researcher.verbose:
            await stream_output(
                "logs",
                "subqueries",
                f"🗂️ I will conduct my research based on the following queries: {sub_queries}...",
                self.researcher.websocket,
                True,
                sub_queries,
            )

        # 使用 asyncio.gather 异步处理各子查询
        try:
            context = await asyncio.gather(
                *[
                    self._process_sub_query(sub_query, scraped_data, query_domains)
                    for sub_query in sub_queries
                ]
            )
            self.logger.info(f"Gathered context from {len(context)} sub-queries")
            # 过滤空结果并拼接上下文
            context = [c for c in context if c]
            if context:
                combined_context = " ".join(context)
                self.logger.info(f"Combined context size: {len(combined_context)}")
                return combined_context
            return []
        except Exception as e:
            self.logger.error(f"Error during web search: {e}", exc_info=True)
            return []

    def _get_mcp_strategy(self) -> str:
        """
        获取 MCP 策略配置。
        
        优先级：
        1. 实例级设置（self.researcher.mcp_strategy）
        2. 配置文件设置（self.researcher.cfg.mcp_strategy）
        3. 默认值（"fast"）
        
        Returns:
            str: MCP 策略
                "disabled" = 完全跳过 MCP
                "fast" = 仅用原始查询执行一次 MCP（默认）
                "deep" = 对所有子查询都执行 MCP
        """
        # 先检查实例级设置
        if hasattr(self.researcher, 'mcp_strategy') and self.researcher.mcp_strategy is not None:
            return self.researcher.mcp_strategy
        
        # 检查配置项
        if hasattr(self.researcher.cfg, 'mcp_strategy'):
            return self.researcher.cfg.mcp_strategy
        
        # 默认使用快速模式
        return "fast"

    async def _execute_mcp_research_for_queries(self, queries: list, mcp_retrievers: list) -> list:
        """
        对一组查询执行 MCP 研究。
        
        Args:
            queries: 需要研究的查询列表
            mcp_retrievers: MCP 检索器类列表
        
        Returns:
            list: 所有查询合并后的 MCP 上下文条目
        """
        all_mcp_context = []
        
        for i, query in enumerate(queries, 1):
            self.logger.info(f"Executing MCP research for query {i}/{len(queries)}: {query}")
            
            for retriever in mcp_retrievers:
                try:
                    mcp_results = await self._execute_mcp_research(retriever, query)
                    if mcp_results:
                        for result in mcp_results:
                            content = result.get("body", "")
                            url = result.get("href", "")
                            title = result.get("title", "")
                            
                            if content:
                                context_entry = {
                                    "content": content,
                                    "url": url,
                                    "title": title,
                                    "query": query,
                                    "source_type": "mcp"
                                }
                                all_mcp_context.append(context_entry)
                        
                        self.logger.info(f"Added {len(mcp_results)} MCP results for query: {query}")
                        
                        if self.researcher.verbose:
                            await stream_output(
                                "logs",
                                "mcp_results_cached",
                                f"✅ Cached {len(mcp_results)} MCP results from query {i}/{len(queries)}",
                                self.researcher.websocket,
                            )
                except Exception as e:
                    self.logger.error(f"Error in MCP research for query '{query}': {e}")
                    if self.researcher.verbose:
                        await stream_output(
                            "logs",
                            "mcp_cache_error",
                            f"⚠️ MCP research error for query {i}, continuing with other sources",
                            self.researcher.websocket,
                        )
        
        return all_mcp_context

    def _tavily_mcp_redundant_with_direct(self, mcp_retrievers, non_mcp_retrievers) -> bool:
        """当直接使用 Tavily 时，判断 MCP 是否只会重复查询 Tavily。

        前端的 Tavily Web Search MCP 预设与 `TavilySearch` 命中同一个 API，
        两者同时运行时会多花 LLM 工具选择成本，却拿不到新数据（#1875）。
        """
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
        # 若配置的 MCP 服务器全为 Tavily MCP 包，则视为冗余。
        def _is_tavily_mcp(cfg: dict) -> bool:
            name = str(cfg.get("name", "")).lower()
            args = " ".join(str(a) for a in (cfg.get("args") or [])).lower()
            command = str(cfg.get("command", "")).lower()
            blob = f"{name} {args} {command}"
            return "tavily" in blob

        return all(isinstance(c, dict) and _is_tavily_mcp(c) for c in configs)


    async def _process_sub_query(self, sub_query: str, scraped_data: list = [], query_domains: list = []):
        """接收一个子查询，据此抓取 URL 并汇总上下文。"""
        if self.json_handler:
            self.json_handler.log_event("sub_query", {
                "query": sub_query,
                "scraped_data_size": len(scraped_data)
            })
        
        if self.researcher.verbose:
            await stream_output(
                "logs",
                "running_subquery_research",
                f"\n🔍 Running research for '{sub_query}'...",
                self.researcher.websocket,
            )

        try:
            # 识别 MCP 检索器
            mcp_retrievers = [r for r in self.researcher.retrievers if "mcpretriever" in r.__name__.lower()]
            non_mcp_retrievers = [r for r in self.researcher.retrievers if "mcpretriever" not in r.__name__.lower()]

            # 在默认 RETRIEVER=tavily 时，避免双 Tavily 路径（直接检索器 + tavily-mcp）。
            if self._tavily_mcp_redundant_with_direct(mcp_retrievers, non_mcp_retrievers):
                self.logger.warning(
                    "Skipping LLM MCP Tavily path because TavilySearch is already configured as a direct retriever; set RETRIEVER without tavily or use non-Tavily MCP servers to keep MCP."
                )
                if self.researcher.verbose:
                    await stream_output(
                        "logs",
                        "mcp_tavily_deduped",
                        "⚠️ Skipping Tavily MCP (redundant with direct Tavily retriever) to avoid double API cost",
                        self.researcher.websocket,
                    )
                mcp_retrievers = []
            
            # 初始化上下文相关组件
            mcp_context = []
            web_context = ""
            
            # 获取 MCP 策略配置
            mcp_strategy = self._get_mcp_strategy()
            
            # **可配置的 MCP 处理流程**
            if mcp_retrievers:
                if mcp_strategy == "disabled":
                    # MCP 已禁用——完全跳过
                    self.logger.info(f"MCP disabled for sub-query: {sub_query}")
                elif mcp_strategy == "fast" and self._mcp_results_cache is not None:
                    # 快速：使用缓存结果
                    mcp_context = self._mcp_results_cache.copy()
                    
                    if self.researcher.verbose:
                        await stream_output(
                            "logs",
                            "mcp_cache_reuse",
                            f"♻️ Reusing cached MCP results ({len(mcp_context)} sources) for: {sub_query}",
                            self.researcher.websocket,
                        )
                    
                    self.logger.info(f"Reused {len(mcp_context)} cached MCP results for sub-query: {sub_query}")
                elif mcp_strategy == "deep":
                    # 深度：对每个子查询都执行 MCP
                    self.logger.info(f"Running deep MCP research for: {sub_query}")
                    if self.researcher.verbose:
                        await stream_output(
                            "logs",
                            "mcp_comprehensive_run",
                            f"🔍 Running deep MCP research for: {sub_query}",
                            self.researcher.websocket,
                        )
                    
                    mcp_context = await self._execute_mcp_research_for_queries([sub_query], mcp_retrievers)
                else:
                    # 回退：无缓存且非深度模式时，为该查询执行 MCP
                    self.logger.warning("MCP cache not available, falling back to per-sub-query execution")
                    if self.researcher.verbose:
                        await stream_output(
                            "logs",
                            "mcp_fallback",
                            f"🔌 MCP cache unavailable, running MCP research for: {sub_query}",
                            self.researcher.websocket,
                        )
                    
                    mcp_context = await self._execute_mcp_research_for_queries([sub_query], mcp_retrievers)
            
            # 使用非 MCP 检索器获取网络搜索上下文（若未提供抓取数据）
            if not scraped_data:
                scraped_data = await self._scrape_data_by_urls(sub_query, query_domains)
                self.logger.info(f"Scraped data size: {len(scraped_data)}")

            # 基于抓取数据获取相似内容
            if scraped_data:
                web_context = await self.researcher.context_manager.get_similar_content_by_query(sub_query, scraped_data)
                self.logger.info(f"Web content found for sub-query: {len(str(web_context)) if web_context else 0} chars")

            # 将 MCP 上下文与网络上下文智能合并
            combined_context = self._combine_mcp_and_web_context(mcp_context, web_context, sub_query)
            
            # 记录上下文合并结果
            if combined_context:
                context_length = len(str(combined_context))
                self.logger.info(f"Combined context for '{sub_query}': {context_length} chars")
                
                if self.researcher.verbose:
                    mcp_count = len(mcp_context)
                    web_available = bool(web_context)
                    cache_used = self._mcp_results_cache is not None and mcp_retrievers and mcp_strategy != "deep"
                    cache_status = " (cached)" if cache_used else ""
                    await stream_output(
                        "logs",
                        "context_combined",
                        f"📚 Combined research context: {mcp_count} MCP sources{cache_status}, {'web content' if web_available else 'no web content'}",
                        self.researcher.websocket,
                    )
            else:
                self.logger.warning(f"No combined context found for sub-query: {sub_query}")
                if self.researcher.verbose:
                    await stream_output(
                        "logs",
                        "subquery_context_not_found",
                        f"🤷 No content found for '{sub_query}'...",
                        self.researcher.websocket,
                    )
            
            if combined_context and self.json_handler:
                self.json_handler.log_event("content_found", {
                    "sub_query": sub_query,
                    "content_size": len(str(combined_context)),
                    "mcp_sources": len(mcp_context),
                    "web_content": bool(web_context)
                })
                
            return combined_context
            
        except Exception as e:
            self.logger.error(f"Error processing sub-query {sub_query}: {e}", exc_info=True)
            if self.researcher.verbose:
                await stream_output(
                    "logs",
                    "subquery_error",
                    f"❌ Error processing '{sub_query}': {str(e)}",
                    self.researcher.websocket,
                )
            return ""

    async def _execute_mcp_research(self, retriever, query):
        """
        使用新的两阶段方式执行 MCP 研究。
        
        Args:
            retriever: MCP 检索器类
            query: 搜索查询
        
        Returns:
            list: MCP 研究结果
        """
        retriever_name = retriever.__name__
        
        self.logger.info(f"Executing MCP research with {retriever_name} for query: {query}")
        
        try:
            # 使用正确参数实例化 MCP 检索器
            # 传入 researcher 实例（self.researcher），其中包含 cfg 与 mcp_configs
            retriever_instance = retriever(
                query=query, 
                headers=self.researcher.headers,
                query_domains=self.researcher.query_domains,
                websocket=self.researcher.websocket,
                researcher=self.researcher  # Pass the entire researcher instance
            )
            
            if self.researcher.verbose:
                await stream_output(
                    "logs",
                    "mcp_retrieval_stage1",
                    f"🧠 Stage 1: Selecting optimal MCP tools for: {query}",
                    self.researcher.websocket,
                )
            
            # 执行两阶段 MCP 搜索
            results = retriever_instance.search(
                max_results=self.researcher.cfg.max_search_results_per_query
            )
            
            if results:
                result_count = len(results)
                self.logger.info(f"MCP research completed: {result_count} results from {retriever_name}")
                
                if self.researcher.verbose:
                    await stream_output(
                        "logs",
                        "mcp_research_complete",
                        f"🎯 MCP research completed: {result_count} intelligent results obtained",
                        self.researcher.websocket,
                    )
                
                return results
            else:
                self.logger.info(f"No results returned from MCP research with {retriever_name}")
                if self.researcher.verbose:
                    await stream_output(
                        "logs",
                        "mcp_no_results",
                        f"ℹ️ No relevant information found via MCP for: {query}",
                        self.researcher.websocket,
                    )
                return []
                
        except Exception as e:
            self.logger.error(f"Error in MCP research with {retriever_name}: {str(e)}")
            if self.researcher.verbose:
                await stream_output(
                    "logs",
                    "mcp_research_error",
                    f"⚠️ MCP research error: {str(e)} - continuing with other sources",
                    self.researcher.websocket,
                )
            return []

    def _combine_mcp_and_web_context(self, mcp_context: list, web_context: str, sub_query: str) -> str:
        """
        智能合并 MCP 与网络研究上下文。
        
        Args:
            mcp_context: MCP 上下文条目列表
            web_context: 网络研究上下文字符串  
            sub_query: 当前处理的子查询
            
        Returns:
            str: 合并后的上下文字符串
        """
        combined_parts = []
        
        # 若有网络上下文，优先加入
        if web_context and web_context.strip():
            combined_parts.append(web_context.strip())
            self.logger.debug(f"Added web context: {len(web_context)} chars")
        
        # 按要求格式加入 MCP 上下文
        if mcp_context:
            mcp_formatted = []
            
            for i, item in enumerate(mcp_context):
                content = item.get("content", "")
                url = item.get("url", "")
                title = item.get("title", f"MCP 结果 {i+1}")
                
                if content and content.strip():
                    # 构造格式良好的上下文条目
                    if url and url != f"mcp://llm_analysis":
                        citation = f"\n\n*Source: {title} ({url})*"
                    else:
                        citation = f"\n\n*Source: {title}*"
                    
                    formatted_content = f"{content.strip()}{citation}"
                    mcp_formatted.append(formatted_content)
            
            if mcp_formatted:
                # 用清晰的分隔符拼接 MCP 结果
                mcp_section = "\n\n---\n\n".join(mcp_formatted)
                combined_parts.append(mcp_section)
                self.logger.debug(f"Added {len(mcp_context)} MCP context entries")
        
        # 合并所有部分
        if combined_parts:
            final_context = "\n\n".join(combined_parts)
            self.logger.info(f"Combined context for '{sub_query}': {len(final_context)} total chars")
            return final_context
        else:
            self.logger.warning(f"No context to combine for sub-query: {sub_query}")
            return ""

    async def _process_sub_query_with_vectorstore(self, sub_query: str, filter: dict | None = None):
        """接收一个子查询，并从用户提供的向量库中汇总上下文

        Args:
            sub_query (str): 从原始查询生成的子查询

        Returns:
            str: 从搜索中得到的上下文
        """
        if self.researcher.verbose:
            await stream_output(
                "logs",
                "running_subquery_with_vectorstore_research",
                f"\n🔍 Running research for '{sub_query}'...",
                self.researcher.websocket,
            )

        context = await self.researcher.context_manager.get_similar_content_by_query_with_vectorstore(sub_query, filter)

        return context

    async def _get_new_urls(self, url_set_input):
        """从给定 URL 集合中获取新 URL。
        Args: url_set_input (set[str]): 要从中获取新 URL 的集合
        Returns: list[str]: 该集合中新增的 URL
        """

        new_urls = []
        for url in url_set_input:
            if url not in self.researcher.visited_urls:
                self.researcher.visited_urls.add(url)
                new_urls.append(url)
                if self.researcher.verbose:
                    await stream_output(
                        "logs",
                        "added_source_url",
                        f"✅ 已将来源 URL 加入研究：{url}\n",
                        self.researcher.websocket,
                        True,
                        url,
                    )

        return new_urls


    # 遍历所有检索器，把搜索结果分流成"已预取内容的 URL"和"待抓取的 URL"两类，最终返回去重、打乱后的待抓取 URL 列表和预取内容列表。
    async def _search_relevant_source_urls(self, query, query_domains: list | None = None):

        # 待抓取的 URL 列表
        new_search_urls = []
        # 已预取完整内容的列表
        prefetched_content = []
        if query_domains is None:
            query_domains = []

        # 遍历当前设置的检索器
        # 这样在检索器被临时修改时该方法仍可用
        for retriever_class in self.researcher.retrievers:
            # 跳过 MCP 检索器，因为它们不提供可供抓取的 URL
            if "mcpretriever" in retriever_class.__name__.lower():
                continue

            try:
                # 用子查询实例化检索器
                retriever = retriever_class(query, query_domains=query_domains)

                # 使用当前检索器执行搜索
                search_results = await asyncio.to_thread(
                    retriever.search, max_results=self.researcher.cfg.max_search_results_per_query
                )

                if not search_results:
                    continue

                # 区分已带内容的结果与需要抓取的结果
                for result in search_results:
                    url = result.get("href") or result.get("url")
                    raw_content = result.get("raw_content")
                    if url and raw_content and len(raw_content) > 100:
                        # 只有 raw_content 才说明检索器已获取完整页面。
                        # 对多数网页检索器而言 body 只是摘要级文本，仍需要抓取。
                        prefetched_content.append({
                            "url": url,
                            "raw_content": raw_content,
                        })
                        self.researcher.add_research_sources([{"url": url}])
                    elif url:
                        new_search_urls.append(url)
            except Exception as e:
                self.logger.error(f"使用 {retriever_class.__name__} 搜索时出错：{e}")

        # 获取去重后的 URL
        new_search_urls = await self._get_new_urls(new_search_urls)
        random.shuffle(new_search_urls)

        return new_search_urls, prefetched_content

    async def _scrape_data_by_urls(self, sub_query, query_domains: list | None = None):
        """
        对子查询并发调用多个检索器，并抓取结果中的 URL。
        已直接提供全文的检索器（如 PubMed Central）内容会直接透传，
        不再重复抓取。

        Args:
            sub_query (str): 要搜索的子查询。

        Returns:
            list: 抓取内容结果列表。
        """
        if query_domains is None:
            query_domains = []

        new_search_urls, prefetched_content = await self._search_relevant_source_urls(sub_query, query_domains)

        # 若开启详细模式，则记录研究过程
        if self.researcher.verbose:
            await stream_output(
                "logs",
                "researching",
                f"🤔 正在多个来源中检索相关信息……\n",
                self.researcher.websocket,
            )

        # 抓取需要拉取的 URL（跳过检索器已提供的内容）
        scraped_content = await self.researcher.scraper_manager.browse_urls(new_search_urls)

        # 合并已提供全文的检索器内容
        scraped_content.extend(prefetched_content)

        if self.researcher.vector_store:
            self.researcher.vector_store.load(scraped_content)

        return scraped_content

    async def _search(self, retriever, query):
        """
        使用指定的检索器执行搜索。
        
        Args:
            retriever: 要使用的检索器类
            query: 搜索查询
            
        Returns:
            list: 搜索结果
        """
        retriever_name = retriever.__name__
        is_mcp_retriever = "mcpretriever" in retriever_name.lower()
        
        self.logger.info(f"正在用 {retriever_name} 搜索查询：{query}")
        
        try:
            # 实例化检索器
            retriever_instance = retriever(
                query=query, 
                headers=self.researcher.headers,
                query_domains=self.researcher.query_domains,
                websocket=self.researcher.websocket if is_mcp_retriever else None,
                researcher=self.researcher if is_mcp_retriever else None
            )
            
            # 使用 MCP 检索器时记录其服务器配置
            if is_mcp_retriever and self.researcher.verbose:
                await stream_output(
                    "logs",
                    "mcp_retrieval",
                    f"🔌 正在向 MCP 服务器查询：{query}",
                    self.researcher.websocket,
                )
            
            # 执行搜索
            if hasattr(retriever_instance, 'search'):
                results = retriever_instance.search(
                    max_results=self.researcher.cfg.max_search_results_per_query
                )
                
                # 记录结果信息
                if results:
                    result_count = len(results)
                    self.logger.info(f"从 {retriever_name} 获得 {result_count} 条结果")
                    
                    # MCP 检索器的特殊日志
                    if is_mcp_retriever:
                        if self.researcher.verbose:
                            await stream_output(
                                "logs",
                                "mcp_results",
                                f"✓ 从 MCP 服务器检索到 {result_count} 条结果",
                                self.researcher.websocket,
                            )
                        
                        # 记录结果细节
                        for i, result in enumerate(results[:3]):  # 记录前 3 条结果
                            title = result.get("title", "无标题")
                            url = result.get("href", "无 URL")
                            content_length = len(result.get("body", "")) if result.get("body") else 0
                            self.logger.info(f"MCP 结果 {i+1}：'{title}'（来自 {url}，{content_length} 字符）")
                            
                        if result_count > 3:
                            self.logger.info(f"…… 另有 {result_count - 3} 条 MCP 结果")
                else:
                    self.logger.info(f"{retriever_name} 未返回任何结果")
                    if is_mcp_retriever and self.researcher.verbose:
                        await stream_output(
                            "logs",
                            "mcp_no_results",
                            f"ℹ️ 未从 MCP 服务器找到与该查询相关的信息：{query}",
                            self.researcher.websocket,
                        )
                
                return results
            else:
                self.logger.error(f"检索器 {retriever_name} 没有 search 方法")
                return []
        except Exception as e:
            self.logger.error(f"使用 {retriever_name} 搜索时出错：{str(e)}")
            if is_mcp_retriever and self.researcher.verbose:
                await stream_output(
                    "logs",
                    "mcp_error",
                    f"❌ 从 MCP 服务器检索信息时出错：{str(e)}",
                    self.researcher.websocket,
                )
            return []
            
    async def _extract_content(self, results):
        """
        使用浏览器管理器从搜索结果中提取内容。
        
        Args:
            results: 搜索结果
            
        Returns:
            list: 提取到的内容
        """
        self.logger.info(f"正在从 {len(results)} 条搜索结果中提取内容")
        
        # 从搜索结果中取出 URL
        urls = []
        for result in results:
            if isinstance(result, dict) and "href" in result:
                urls.append(result["href"])
        
        # 未找到 URL 则直接跳过
        if not urls:
            return []
            
        # 确保不重复访问已访问过的 URL
        new_urls = [url for url in urls if url not in self.researcher.visited_urls]
        
        # 没有新 URL 则返回空
        if not new_urls:
            return []
            
        # 抓取这些 URL 的内容
        scraped_content = await self.researcher.scraper_manager.browse_urls(new_urls)
        
        # 将 URL 加入 visited_urls
        self.researcher.visited_urls.update(new_urls)
        
        return scraped_content
        
    async def _summarize_content(self, query, content):
        """
        对提取到的内容生成摘要。
        
        Args:
            query: 搜索查询
            content: 提取到的内容
            
        Returns:
            str: 摘要后的内容
        """
        self.logger.info(f"正在为查询生成内容摘要：{query}")
        
        # 无内容则跳过
        if not content:
            return ""
            
        # 使用上下文管理器对内容生成摘要
        summary = await self.researcher.context_manager.get_similar_content_by_query(
            query, content
        )
        
        return summary
        
    async def _update_search_progress(self, current, total):
        """
        更新搜索进度。
        
        Args:
            current: 已处理的子查询数量
            total: 子查询总数
        """
        if self.researcher.verbose and self.researcher.websocket:
            progress = int((current / total) * 100)
            await stream_output(
                "logs",
                "research_progress",
                f"📊 研究进度：{progress}%",
                self.researcher.websocket,
                True,
                {
                    "current": current,
                    "total": total,
                    "progress": progress
                }
            )

