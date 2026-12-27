"""GPT Researcher 智能体模块。

本模块提供核心的 GPTResearcher 类，负责编排基于大语言模型与网络搜索的
自主研究与报告生成流程。
"""

import asyncio
import json
import logging
import os
import warnings
from typing import Any, Optional

from .actions import (
    add_references,
    choose_agent,
    extract_headers,
    extract_sections,
    get_retrievers,
    get_search_results,
    table_of_contents,
)
from .actions.agent_creator import DEFAULT_AGENT_NAME, DEFAULT_ROLE_PROMPT
from .config import Config
from .context import ContextDeps, ResearchContext
from .events import EventBus, WebSocketSink, get_event_bus, has_task_bus
from .tools.executor import RunContext, ToolExecutor
from .tools.model_gateway import ModelGateway, ModelTier
from .llm_provider import GenericLLMProvider
from .memory import Memory
from .memory.episodic_memory import EpisodicMemoryManager, summarize_run
from .memory.gate_llm import build_memory_gate_call, make_anthropic_gate_call
from .memory.qdrant_store import QdrantEpisodicStore
from .memory.rerank_client import RerankClient
from .prompts import get_prompt_family
from .retrieval.multi_source import MultiSourceOrchestrator
from .stages.browser import BrowserManager
from .stages.deep_research import DeepResearchSkill
from .stages.fetch_coordinator import FetchCoordinator, fetch_sharing_enabled
from .stages.image_generator import ImageGenerator
from .stages.recovery import WorkingMemorySettings
from .stages.research_conductor import ResearchConductor, research_parallel_enabled
from .stages.report_writer import ReportGenerator
from .utils.enum import ReportSource, ReportType, Tone
from .utils.logging_config import get_task_json_handler
from .vector_store import VectorStoreWrapper

logger = logging.getLogger(__name__)


def role_selection_enabled(cfg) -> bool:
    """计划 116 阶段二 A 回滚开关：默认关闭选角色模型调用；ROLE_SELECTION=on 回到每次调用模型选角色。"""
    value = os.getenv("ROLE_SELECTION")
    if value is None:
        value = getattr(cfg, "role_selection", "off")
    return str(value or "off").strip().lower() in {"on", "true", "1", "yes"}


class GPTResearcher:
    """GPT Researcher 主智能体类。

    该类负责编排完整的研究流程，包括网络搜索、内容抓取、上下文管理
    以及基于大语言模型的报告生成。

    Attributes:
        query: 研究查询或问题。
        report_type: 要生成的报告类型。
        cfg: 配置对象。
        context: 累计的研究上下文。
        research_costs: 累计的 API 总成本。
        step_costs: 各步骤成本明细字典。
    """

    def __init__(
        self,
        query: str,
        report_type: str = ReportType.ResearchReport.value,
        report_format: str = "markdown",
        report_source: str = ReportSource.Web.value,
        tone: Tone = Tone.Objective,
        source_urls: list[str] | None = None,
        document_urls: list[str] | None = None,
        complement_source_urls: bool = False,
        query_domains: list[str] | None = None,
        documents=None,
        vector_store=None,
        vector_store_filter=None,
        config_path=None,
        websocket=None,
        agent=None,
        role=None,
        parent_query: str = "",
        subtopics: list | None = None,
        visited_urls: set | None = None,
        verbose: bool = True,
        context=None,
        session_reuse: dict | None = None,
        headers: dict | None = None,
        max_subtopics: int = 5,
        log_handler=None,
        prompt_family: str | None = None,
        mcp_configs: list[dict] | None = None,
        mcp_max_iterations: int | None = None,
        mcp_strategy: str | None = None,
        **kwargs
    ):
        """
        初始化一个 GPT Researcher 实例。

        Args:
            query (str): 研究查询或问题。
            report_type (str): 要生成的报告类型。
            report_format (str): 报告格式（markdown、pdf 等）。
            report_source (str): 报告的信息来源（web、local 等）。
            tone (Tone): 报告语气。
            source_urls (list[str], optional): 用作来源的指定 URL 列表。
            document_urls (list[str], optional): 用作来源的文档 URL 列表。
            complement_source_urls (bool): 是否用网络搜索补充来源 URL。
            query_domains (list[str], optional): 限定搜索范围的域名列表。
            documents: 用于 LangChain 集成的文档对象。
            vector_store: 用于文档检索的向量库。
            vector_store_filter: 向量库查询的过滤条件。
            config_path: 配置文件路径。
            websocket: 用于流式输出的 WebSocket。
            agent: 预先指定的智能体类型。
            role: 预先指定的智能体角色。
            parent_query: 子主题报告对应的父查询。
            subtopics: 待研究的子主题列表。
            visited_urls: 已访问 URL 集合。
            verbose (bool): 是否输出详细日志。
            context: 预先加载的研究上下文。
            headers (dict, optional): 请求和配置使用的附加请求头。
            max_subtopics (int): 生成子主题的最大数量。
            log_handler: 日志事件处理器。
            prompt_family: 使用的提示词家族。
            mcp_configs (list[dict], optional): MCP 服务器配置列表。
                每个字典可包含：
                - name (str): MCP 服务器名称
                - command (str): 启动服务器的命令
                - args (list[str]): 服务器命令的参数
                - tool_name (str): MCP 服务器上要使用的具体工具
                - env (dict): 服务器环境变量
                - connection_url (str): WebSocket 或 HTTP 连接地址
                - connection_type (str): 连接类型（stdio、websocket、http）
                - connection_token (str): 远程连接的身份验证令牌

                示例：
                ```python
                mcp_configs=[{
                    "command": "python",
                    "args": ["my_mcp_server.py"],
                    "name": "search"
                }]
                ```
            mcp_strategy (str, optional): MCP 执行策略，可选值：
                - "fast"（默认）：仅用原始查询执行一次 MCP，性能最佳
                - "deep"：对所有子查询都执行 MCP，尽可能全面
                - "disabled"：完全跳过 MCP，只使用网络检索器
        """
        self.kwargs = kwargs
        self.query = query
        self.report_type = report_type
        self.cfg = Config(config_path)
        self.cfg.set_verbose(verbose)
        self.report_source = report_source if report_source else getattr(self.cfg, 'report_source', None)
        self.report_format = report_format
        self.max_subtopics = max_subtopics
        self.tone = tone if isinstance(tone, Tone) else Tone.Objective
        self.source_urls = source_urls
        self.document_urls = document_urls
        self.complement_source_urls = complement_source_urls
        self.query_domains = query_domains or []
        self.research_sources = []  # 已抓取的来源列表，包含标题、内容和图片
        self.research_images = []  # 已筛选出的研究图片列表
        self.documents = documents
        self.vector_store = VectorStoreWrapper(vector_store) if vector_store else None
        self.vector_store_filter = vector_store_filter
        self.websocket = websocket
        self.agent = agent
        self.role = role
        self.parent_query = parent_query
        self.subtopics = subtopics or []
        self.visited_urls = visited_urls or set()
        self.verbose = verbose
        self._local_event_bus: EventBus | None = None
        self._local_ws_sink = None
        self.events: EventBus = self._resolve_events(websocket, verbose)
        self.headers = headers or {}
        self.research_costs = 0.0
        # 记忆判定的 token 记账（gate/摘要回调传的是 token 数，与美元计价的
        # research_costs 隔离；2026-11-25 冒烟发现混记会虚增研究成本）。
        self.memory_cost_tokens = 0.0
        self.step_costs: dict[str, float] = {}
        self._current_step: str = "general"
        self.log_handler = log_handler
        self.prompt_family = get_prompt_family(prompt_family or self.cfg.prompt_family, self.cfg)

        # 处理传入的 MCP 配置
        self.mcp_configs = mcp_configs
        if mcp_configs:
            self._process_mcp_configs(mcp_configs)

        self.retrievers = get_retrievers(self.headers, self.cfg)
        self.memory = Memory(
            self.cfg.embedding_provider, self.cfg.embedding_model, **self.cfg.embedding_kwargs
        )

        # 上下文账本：全项目唯一的上下文权威（M1 起 context 为其派生视图）。
        # 依赖在 memory 就绪后注入，供 recall 的选择链使用。
        # plan/94：上一轮任务记忆里可复用的证据（由后端按会话解析后传入）。
        self.session_reuse = session_reuse if isinstance(session_reuse, dict) else None
        _json_handler = get_task_json_handler()
        self.research_context = ResearchContext(
            core_query=query,
            role=role,
            deps=ContextDeps(
                cfg=self.cfg,
                memory=self.memory,
                prompt_family=self.prompt_family,
                kwargs=dict(self.kwargs),
                role=role,
                websocket=websocket,
                verbose=verbose,
                events=self.events,
                cost_callback=self.add_costs,
                trace_sink=(
                    (lambda name, data: _json_handler.log_event(name, data))
                    if _json_handler is not None
                    else None
                ),
            ),
        )
        if context:
            self.research_context.set_result(context)

        # 计划 107：运行上下文与工具执行器（在检索器与事件总线就绪后建）
        self.run_ctx = RunContext.from_researcher(self)
        self.run_ctx.wm = WorkingMemorySettings.from_cfg(self.cfg)
        self.tool_executor = ToolExecutor(self.events)
        # 计划 108：模型调用统一入口（events=None 让它按当前任务总线发事件）
        self.gateway = ModelGateway(self.cfg, events=None, cost_callback=self.add_costs)

        self.episodic_memory = None
        if getattr(self.cfg, "memory_enabled", False):
            try:
                self.episodic_memory = EpisodicMemoryManager(
                    store=QdrantEpisodicStore(
                        collection_name=getattr(
                            self.cfg, "memory_collection", "gptr_episodic_v1"
                        ),
                        url=getattr(
                            self.cfg, "memory_qdrant_url", None
                        ),
                        # 2026-11-22 plan/39：云端集群鉴权（env QDRANT_API_KEY，
                        # 本机留空即 None）；url None 时由 store 读 env 默认。
                        api_key=os.environ.get("QDRANT_API_KEY"),
                        vector_size=int(
                            getattr(self.cfg, "memory_vector_size", 1024)
                        ),
                    ),
                    embeddings=self.memory.get_embeddings(),
                    scope=self.cfg.memory_scope,
                    embedding_model=(
                        f"{self.cfg.embedding_provider}:{self.cfg.embedding_model}"
                    ),
                    summarize=lambda snapshot: summarize_run(
                        snapshot, cfg=self.cfg, cost_callback=self.add_costs
                    ),
                    rerank=RerankClient(
                        base_url=getattr(
                            self.cfg, "memory_rerank_url", "http://127.0.0.1:8081"
                        )
                    ),
                    rerank_min_score=getattr(self.cfg, "memory_rerank_min_score", None),
                    year_gate=bool(getattr(self.cfg, "memory_year_gate", False)),
                    llm_gate=bool(getattr(self.cfg, "memory_llm_gate", False)),
                    # 多记忆返回（plan/19）：开关关闭时传 None，召回走原常量（5 条/800 词元）
                    top_k=(
                        int(getattr(self.cfg, "memory_multi_return_top_k", 3))
                        if getattr(self.cfg, "memory_multi_return", False)
                        else None
                    ),
                    token_budget=(
                        int(getattr(self.cfg, "memory_multi_return_token_budget", 2000))
                        if getattr(self.cfg, "memory_multi_return", False)
                        else None
                    ),
                    # 选择器（plan/22）：默认关闭（探针未达预注册判据，回退见 plan/22 修订 2）
                    selector_enabled=bool(getattr(self.cfg, "memory_selector_enabled", False)),
                    partial_fallback=bool(getattr(self.cfg, "memory_partial_fallback", False)),
                    judge_fail_closed=bool(getattr(self.cfg, "memory_judge_fail_closed", False)),
                    judge_passes=int(getattr(self.cfg, "memory_judge_passes", 1)),
                    multifact_coverage=bool(getattr(self.cfg, "memory_multifact_coverage", False)),
                    combination_check=bool(getattr(self.cfg, "memory_combination_check", False)),
                    llm_gate_call=build_memory_gate_call(self.cfg),
                    gate_cfg=self.cfg,
                    cost_callback=self.add_memory_cost_tokens,
                    freeze_usage=bool(getattr(self.cfg, "memory_freeze_usage", False)),
                    # plan/47：复合题缺口表达（分解+覆盖核对）产品默认开；关闭走配置。
                    subq_gaps=bool(getattr(self.cfg, "memory_subq_gaps", True)),
                    trace_sink=(
                        (lambda name, data: _json_handler.log_event(name, data))
                        if _json_handler is not None
                        else None
                    ),
                )
            except Exception as exc:
                logger.warning("情景记忆初始化失败，已禁用：%s", exc)
                if _json_handler is not None:
                    try:
                        _json_handler.log_event(
                            "memory.error",
                            {
                                "stage": "init",
                                "error": str(exc),
                                "error_type": type(exc).__name__,
                            },
                        )
                    except Exception:
                        pass
                self.episodic_memory = None

        # 2026-12-27：本轮网页/文档证据的相关度排行用独立重排客户端（不依赖长期记忆开关）。
        try:
            self.evidence_rerank = RerankClient(
                base_url=getattr(
                    self.cfg, "memory_rerank_url", "http://127.0.0.1:8081"
                )
            )
        except Exception:
            self.evidence_rerank = None

        # 默认编码设为 utf-8
        self.encoding = kwargs.get('encoding', 'utf-8')
        self.kwargs.pop('encoding', None)  # 从 kwargs 中移除 encoding，避免传给 LLM 调用

        # 初始化各组件
        self.research_conductor: ResearchConductor = ResearchConductor(self)
        self.report_generator: ReportGenerator = ReportGenerator(self)
        self.scraper_manager: BrowserManager = BrowserManager(self)
        # 计划 111：一次研究内同一链接只抓一次，所有搜到它的子查询共用结果
        self.fetch_coordinator = FetchCoordinator(
            self._browse_urls,
            events=self.events,
            enabled=fetch_sharing_enabled(self.cfg),
        )
        self.run_ctx.fetch = self.fetch_coordinator
        # 多源（MCP）检索编排：权威持有者是 researcher，conductor 复用同一实例
        self.multi_source: MultiSourceOrchestrator = MultiSourceOrchestrator(self)
        self.deep_researcher: Optional[DeepResearchSkill] = None
        if report_type == ReportType.DeepResearch.value:
            self.deep_researcher = DeepResearchSkill(self)

        # 初始化图片生成器（可选——仅在配置后启用）
        self.image_generator: Optional[ImageGenerator] = ImageGenerator(self)
        self.available_images: list = []  # 已预生成、可直接插入报告的图片
        self._research_id: str = ""  # 本次研究会话的唯一 ID

        # 处理 MCP 策略配置，并兼容旧参数
        self.mcp_strategy = self._resolve_mcp_strategy(mcp_strategy, mcp_max_iterations)

    # ------------------------------------------------------------------
    # context 兼容桥（M1）：
    #   读 = 账本的对外文本视图（类型/内容与旧实现逐字节一致，契约 C4）
    #   写 = 转入账本 set_result()（外部库用户仍可直接赋值，契约 C7）
    # 本仓内部代码禁止再经 setter 赋值，应调用 research_context.set_result()。
    # ------------------------------------------------------------------
    @property
    def context(self):
        """累计的研究上下文（str 或 list，与研究路径相关）。"""
        return self.research_context.context_value

    @context.setter
    def context(self, value):
        warnings.warn(
            "直接赋值 GPTResearcher.context 已废弃，请改用 research_context.set_result() / observe()",
            DeprecationWarning,
            stacklevel=2,
        )
        self.research_context.set_result(value)

    def _generate_research_id(self) -> str:
        """
        生成本次会话的唯一研究 ID。

        Returns:
            本次研究会话的唯一字符串标识符。
        """
        if not self._research_id:
            import hashlib
            import time
            # 用查询内容 + 时间戳生成唯一 ID
            unique_str = f"{self.query}_{time.time()}"
            self._research_id = f"research_{hashlib.md5(unique_str.encode()).hexdigest()[:12]}"
        return self._research_id

    def _resolve_mcp_strategy(self, mcp_strategy: str | None, mcp_max_iterations: int | None) -> str:
        """
        从多个来源解析 MCP 策略，并兼容旧参数。

        优先级：
        1. 参数 mcp_strategy（新方式）
        2. 参数 mcp_max_iterations（向后兼容）
        3. 配置项 MCP_STRATEGY
        4. 默认值 "fast"

        Args:
            mcp_strategy: 新的策略参数
            mcp_max_iterations: 用于向后兼容的旧参数

        Returns:
            str: 解析后的策略（"fast"、"deep" 或 "disabled"）
        """
        # 优先级 1：若提供了 mcp_strategy 参数则直接使用
        if mcp_strategy is not None:
            # 支持新的策略名称
            if mcp_strategy in ["fast", "deep", "disabled"]:
                return mcp_strategy
            # 为向后兼容保留旧的策略名称
            elif mcp_strategy == "optimized":
                import logging
                logging.getLogger(__name__).warning("mcp_strategy 'optimized' 已弃用，请改用 'fast'")
                return "fast"
            elif mcp_strategy == "comprehensive":
                import logging
                logging.getLogger(__name__).warning("mcp_strategy 'comprehensive' 已弃用，请改用 'deep'")
                return "deep"
            else:
                import logging
                logging.getLogger(__name__).warning(f"无效的 mcp_strategy '{mcp_strategy}'，默认使用 'fast'")
                return "fast"

        # 优先级 2：为向后兼容转换 mcp_max_iterations
        if mcp_max_iterations is not None:
            import logging
            logging.getLogger(__name__).warning("mcp_max_iterations 已弃用，请改用 mcp_strategy")

            if mcp_max_iterations == 0:
                return "disabled"
            elif mcp_max_iterations == 1:
                return "fast"
            elif mcp_max_iterations == -1:
                return "deep"
            else:
                # 其他任何数值都按 fast 模式处理
                return "fast"

        # 优先级 3：使用配置项
        if hasattr(self.cfg, 'mcp_strategy'):
            config_strategy = self.cfg.mcp_strategy
            # 支持新的策略名称
            if config_strategy in ["fast", "deep", "disabled"]:
                return config_strategy
            # 为向后兼容保留旧的策略名称
            elif config_strategy == "optimized":
                return "fast"
            elif config_strategy == "comprehensive":
                return "deep"

        # 优先级 4：默认使用 fast
        return "fast"

    def _process_mcp_configs(self, mcp_configs: list[dict]) -> None:
        """
        从配置字典列表中处理 MCP 配置。

        通过直接修改 self.cfg.retrievers 将 MCP 检索器加入启用列表。
        这里刻意不触碰 os.environ，以免其他并发或后续请求受到本次会话
        MCP 配置的影响（修复 issue #1676 —— 进程级环境变量污染）。

        Args:
            mcp_configs (list[dict]): MCP 服务器配置字典列表。
        """
        # 通过 cfg（而非 os.environ）把 MCP 加入检索器，避免环境变量污染。
        if hasattr(self.cfg, 'retrievers') and self.cfg.retrievers:
            current_retrievers = (
                list(self.cfg.retrievers)
                if isinstance(self.cfg.retrievers, list)
                else [r.strip() for r in str(self.cfg.retrievers).split(",") if r.strip()]
            )
            if "mcp" not in current_retrievers:
                current_retrievers.append("mcp")
                self.cfg.retrievers = current_retrievers
        else:
            self.cfg.retrievers = ["mcp"]

        # 保存 mcp_configs，供 MCP 检索器使用
        self.mcp_configs = mcp_configs

    def _resolve_events(self, websocket, verbose: bool) -> EventBus:
        """有任务总线时共用任务总线；没有时：传了 websocket 就建研究者自己的总线，
        没传 websocket 用进程总线（只挂日志订阅者）。"""
        if has_task_bus():
            return get_event_bus()
        if websocket is None:
            return get_event_bus()
        # 直接传 websocket 的外部调用者（含旧的 CustomLogsHandler 用法）：
        # 建研究者自己的总线，把消息发到该连接，保持旧行为。
        from .events import LoggingSink, new_event_bus

        bus = new_event_bus()
        self._local_ws_sink = WebSocketSink(websocket.send_json, verbose=verbose)
        bus.attach(self._local_ws_sink)
        bus.attach(LoggingSink(logging.getLogger("scraper"), verbose=verbose))
        self._local_event_bus = bus
        return bus

    async def _drain_local_events(self) -> None:
        sink = getattr(self, "_local_ws_sink", None)
        if sink is not None:
            await sink.drain()
            sink.flush()

    async def _log_event(self, event_type: str, **kwargs):
        """用于处理日志事件的辅助方法"""
        if self.log_handler:
            try:
                if event_type == "tool":
                    await self.log_handler.on_tool_start(kwargs.get('tool_name', ''), **kwargs)
                elif event_type == "action":
                    await self.log_handler.on_agent_action(kwargs.get('action', ''), **kwargs)
                elif event_type == "research":
                    await self.log_handler.on_research_step(kwargs.get('step', ''), kwargs.get('details', {}))

            except Exception as e:
                import logging
                logging.getLogger('research').error(f"_log_event 出错：{e}", exc_info=True)

    async def _select_role(self, emit_when_done: bool = False):
        """后台选角色任务：把角色选择放进独立协程，便于与研究同时进行。"""
        async with self.events.span("agent.selection", parent=self.parent_query or ""):
            result = await choose_agent(
                query=self.query,
                cfg=self.cfg,
                parent_query=self.parent_query,
                cost_callback=self.add_costs,
                headers=self.headers,
                prompt_family=self.prompt_family,
                **self.kwargs,
            )
        if emit_when_done:
            self.events.progress("agent_generated", result[0])
        return result

    async def conduct_research(self, on_progress=None):
        """执行研究流程。

        该方法编排主研究工作流，包括智能体选择、网络搜索和上下文汇聚。

        Args:
            on_progress: 可选回调，用于深度研究期间的进度更新。

        Returns:
            累计的研究上下文。
        """
        await self._log_event("research", step="start", details={
            "query": self.query,
            "report_type": self.report_type,
            "agent": self.agent,
            "role": self.role
        })

        # 深度研究单独处理
        if self.report_type == ReportType.DeepResearch.value and self.deep_researcher:
            self._current_step = "deep_research"
            return await self._handle_deep_research(on_progress)

        role_task: Optional[asyncio.Task] = None
        if not (self.agent and self.role):
            self._current_step = "agent_selection"
            if role_selection_enabled(self.cfg):
                await self._log_event("action", action="choose_agent")
                if research_parallel_enabled(self.cfg):
                    role_task = asyncio.create_task(
                        self._select_role(emit_when_done=True)
                    )
                else:
                    self.agent, self.role = await self._select_role()
                    await self._log_event("action", action="agent_selected", details={
                        "agent": self.agent,
                        "role": self.role
                    })
            else:
                # 计划 116 阶段二 A：开关 off 时不调用模型，直接用默认角色文字。
                self.agent = self.agent or DEFAULT_AGENT_NAME
                self.role = self.role or DEFAULT_ROLE_PROMPT
                await self._log_event("action", action="agent_selected", details={
                    "agent": self.agent,
                    "role": self.role
                })

        completed = False
        try:
            await self._log_event("research", step="conducting_research", details={
                "agent": self.agent,
                "role": self.role
            })
            self._current_step = "research"
            self.research_context.set_result(await self.research_conductor.conduct_research())

            await self._log_event("research", step="research_completed", details={
                "context_length": len(self.context)
            })

            # 如已启用则预先生成图片（在写报告之前完成，以改善用户体验）
            self.available_images = []
            if self.image_generator and self.image_generator.is_enabled():
                await self._log_event("research", step="planning_images")
                # 将上下文列表转为字符串以便分析
                context_str = "\n\n".join(self.context) if isinstance(self.context, list) else str(self.context)
                async with self.events.span("images.plan", parent=self.parent_query or ""):
                    self.available_images = await self.image_generator.plan_and_generate_images(
                        context=context_str,
                        query=self.query,
                        research_id=self._generate_research_id(),
                    )
                await self._log_event("research", step="images_pre_generated", details={
                    "images_count": len(self.available_images)
                })

            await self._drain_local_events()
            completed = True
        finally:
            if role_task is not None and not completed:
                if not role_task.done():
                    role_task.cancel()
                await asyncio.gather(role_task, return_exceptions=True)

        if role_task is not None:
            self.agent, self.role = await role_task
            await self._log_event("action", action="agent_selected", details={
                "agent": self.agent,
                "role": self.role
            })

        return self.context

    async def _handle_deep_research(self, on_progress=None):
        """处理深度研究的执行与日志记录。

        Args:
            on_progress: 可选回调，用于进度更新。

        Returns:
            深度研究累计得到的研究上下文。
        """
        # 记录深度研究配置
        await self._log_event("research", step="deep_research_initialize", details={
            "type": "deep_research",
            "breadth": self.deep_researcher.breadth,
            "depth": self.deep_researcher.depth,
            "concurrency": self.deep_researcher.concurrency_limit
        })

        # 记录深度研究开始
        await self._log_event("research", step="deep_research_start", details={
            "query": self.query,
            "breadth": self.deep_researcher.breadth,
            "depth": self.deep_researcher.depth,
            "concurrency": self.deep_researcher.concurrency_limit
        })

        # 运行深度研究并获取上下文
        self.research_context.set_result(await self.deep_researcher.run(on_progress=on_progress))

        # 获取研究总成本
        total_costs = self.get_costs()

        # 记录深度研究完成情况及成本
        await self._log_event("research", step="deep_research_complete", details={
            "context_length": len(self.context),
            "visited_urls": len(self.visited_urls),
            "total_costs": total_costs
        })

        # 记录最终成本更新
        await self._log_event("research", step="cost_update", details={
            "cost": total_costs,
            "total_cost": total_costs,
            "research_type": "deep_research"
        })

        # 返回研究上下文
        return self.context

    async def write_report(
        self,
        existing_headers: list = [],
        relevant_written_contents: list = [],
        ext_context=None,
        custom_prompt="",
    ) -> str:
        """撰写研究报告。

        Args:
            existing_headers: 已有标题列表，用于避免重复。
            relevant_written_contents: 之前已写内容的列表，作为上下文参考。
            ext_context: 用于替代内部上下文的外部上下文。
            custom_prompt: 用于引导报告生成的自定义提示词。

        Returns:
            生成的报告字符串。
        """
        # 若存在预生成图片则使用（在前面的 conduct_research 中已生成）
        has_available_images = bool(self.available_images)
        
        self._current_step = "report_writing"
        await self._log_event("research", step="writing_report", details={
            "existing_headers": existing_headers,
            "context_source": "external" if ext_context else "internal",
            "available_images_count": len(self.available_images),
        })

        # 生成报告并嵌入可用图片
        report = await self.report_generator.write_report(
            existing_headers=existing_headers,
            relevant_written_contents=relevant_written_contents,
            ext_context=ext_context or self.context,
            custom_prompt=custom_prompt,
            available_images=self.available_images,  # 传入预生成的图片
        )

        await self._log_event("research", step="report_completed", details={
            "report_length": len(report),
            "images_embedded": len(self.available_images) if has_available_images else 0,
        })
        await self._drain_local_events()
        return report

    async def write_report_conclusion(self, report_body: str) -> str:
        """撰写报告的结论部分。

        Args:
            report_body: 需要总结的报告主体内容。

        Returns:
            生成的结论文本。
        """
        await self._log_event("research", step="writing_conclusion")
        conclusion = await self.report_generator.write_report_conclusion(report_body)
        await self._log_event("research", step="conclusion_completed")
        return conclusion

    async def write_introduction(self) -> str:
        """撰写报告的引言部分。

        Returns:
            生成的引言文本。
        """
        await self._log_event("research", step="writing_introduction")
        intro = await self.report_generator.write_introduction()
        await self._log_event("research", step="introduction_completed")
        return intro

    async def quick_search(
        self,
        query: str,
        query_domains: list[str] = None,
        aggregated_summary: bool = False,
        all_retrievers: bool = False,
    ) -> list[Any] | str:
        """不跑完整研究流程，直接执行一次快捷搜索。

        Args:
            query: 搜索查询。
            query_domains: 可选，限定搜索范围的域名列表。
            aggregated_summary: 是否返回搜索结果的聚合摘要。
            all_retrievers: 为 True 时并发调用所有已配置的检索器并合并结果
                （按 URL 去重）。默认为 False，即仅使用主检索器以保持向后兼容。

        Returns:
            搜索结果列表或综合后的摘要字符串。
        """
        if all_retrievers and len(self.retrievers) > 1:
            search_results = await self._search_all_retrievers(query, query_domains)
        else:
            search_results = await get_search_results(
                query, self.retrievers[0], query_domains=query_domains, researcher=self
            )

        if not aggregated_summary:
            return search_results

        # 整理结果用于生成摘要。搜索检索器返回的记录以 "href"（URL）
        # 和 "body"（内容）为键；同时兼容备用键，使传入已规范化记录的
        # 调用方也能正常工作。
        context = ""
        for i, result in enumerate(search_results, 1):
            title = result.get("title", "")
            body = result.get("body") or result.get("content", "")
            url = result.get("href") or result.get("url", "")
            context += f"[{i}] {title}: {body} ({url})\n\n"

        prompt = self.prompt_family.generate_quick_summary_prompt(query, context)

        outcome = await self.gateway.text(
            ModelTier.SMART,
            [{"role": "user", "content": prompt}],
            purpose="search.quick_summary",
            model=self.cfg.smart_llm_model,
            llm_provider=self.cfg.smart_llm_provider,
            max_tokens=self.cfg.smart_token_limit,
            llm_kwargs=self.cfg.llm_kwargs,
        )
        if not outcome.ok:
            raise RuntimeError(f"未能从 {self.cfg.smart_llm_provider} API 获取响应")
        return outcome.text

    async def _search_all_retrievers(
        self, query: str, query_domains: list[str] = None
    ) -> list[dict[str, Any]]:
        """并发调用所有已配置的检索器并合并结果。

        结果按 URL 去重（同时检查不同检索器使用的 ``url`` 和 ``href`` 键）。
        抛异常的检索器会被跳过，避免单个失败的提供商中断整个搜索。

        Args:
            query: 搜索查询。
            query_domains: 可选，限定搜索范围的域名列表。

        Returns:
            合并并去重后的搜索结果列表。
        """
        tasks = [
            get_search_results(query, retriever, query_domains=query_domains, researcher=self)
            for retriever in self.retrievers
        ]
        results = await asyncio.gather(*tasks, return_exceptions=True)

        merged: list[dict[str, Any]] = []
        seen_urls: set[str] = set()
        for result in results:
            if isinstance(result, Exception) or not result:
                continue
            for item in result:
                url = item.get("url") or item.get("href") or ""
                if url and url in seen_urls:
                    continue
                if url:
                    seen_urls.add(url)
                merged.append(item)
        return merged

    async def get_subtopics(self):
        """为研究查询生成子主题。

        Returns:
            生成的子主题列表。
        """
        return await self.report_generator.get_subtopics()

    async def get_draft_section_titles(self, current_subtopic: str) -> list[str]:
        """为某个子主题生成草稿章节标题。

        Args:
            current_subtopic: 需要生成章节的子主题。

        Returns:
            章节标题字符串列表。
        """
        return await self.report_generator.get_draft_section_titles(current_subtopic)

    async def get_similar_written_contents_by_draft_section_titles(
        self,
        current_subtopic: str,
        draft_section_titles: list[str],
        written_contents: list[dict],
        max_results: int = 10
    ) -> list[str]:
        """根据章节标题查找相似的历史已写内容。

        Args:
            current_subtopic: 当前正在撰写的子主题。
            draft_section_titles: 草稿章节标题列表。
            written_contents: 待检索的历史已写内容。
            max_results: 返回结果的最大数量。

        Returns:
            相似内容字符串列表。
        """
        return await self.research_context.similar_written_contents(
            current_subtopic,
            draft_section_titles,
            written_contents,
            max_results
        )

    # 工具方法
    def get_research_images(self, top_k: int = 10) -> list[dict[str, Any]]:
        """获取研究过程中收集的前若干张图片。

        Args:
            top_k: 返回图片的最大数量。

        Returns:
            图片字典列表。
        """
        return self.research_images[:top_k]

    def add_research_images(self, images: list[dict[str, Any]]) -> None:
        """向研究图片集合中添加图片。

        Args:
            images: 要添加的图片字典列表。
        """
        self.research_images.extend(images)

    def get_research_sources(self) -> list[dict[str, Any]]:
        """获取研究过程中收集的全部来源。

        Returns:
            包含标题、内容和图片的来源字典列表。
        """
        return self.research_sources

    def add_research_sources(self, sources: list[dict[str, Any]]) -> None:
        """向来源集合中添加来源。

        Args:
            sources: 要添加的来源字典列表。
        """
        self.research_sources.extend(sources)

    async def _browse_urls(self, urls: list[str]) -> list[dict]:
        """抓取协调器用的抓取入口：按调用时取当前 scraper_manager.browse_urls。"""
        return await self.scraper_manager.browse_urls(urls)

    def add_references(self, report_markdown: str, visited_urls: set) -> str:
        """为 markdown 报告添加参考文献章节。

        Args:
            report_markdown: markdown 报告文本。
            visited_urls: 作为参考文献的 URL 集合。

        Returns:
            追加了参考文献的报告。
        """
        return add_references(report_markdown, visited_urls)

    def extract_headers(self, markdown_text: str) -> list[dict]:
        """从 markdown 文本中提取标题。

        Args:
            markdown_text: 待解析的 markdown 文本。

        Returns:
            标题字典列表。
        """
        return extract_headers(markdown_text)

    def extract_sections(self, markdown_text: str) -> list[dict]:
        """从 markdown 文本中提取章节。

        Args:
            markdown_text: 待解析的 markdown 文本。

        Returns:
            章节字典列表。
        """
        return extract_sections(markdown_text)

    def table_of_contents(self, markdown_text: str) -> str:
        """为 markdown 文本生成目录。

        Args:
            markdown_text: 需要生成目录的 markdown 文本。

        Returns:
            markdown 字符串形式的目录。
        """
        return table_of_contents(markdown_text)

    def get_source_urls(self) -> list:
        """获取所有已访问的来源 URL。

        Returns:
            已访问 URL 字符串列表。
        """
        return list(self.visited_urls)

    def get_research_context(self) -> list:
        """获取累计的研究上下文。

        Returns:
            研究过程中收集的上下文条目列表。
        """
        return self.context

    def export_task_memory(
        self,
        research_id: str = "",
        session_id: str = "",
        parent_research_id: str = "",
    ) -> dict:
        """plan/93/94：导出本次任务的紧凑记忆快照（纯数据，零模型调用）。"""
        return self.research_context.export_task_memory(
            research_id=research_id,
            session_id=session_id,
            parent_research_id=parent_research_id,
        )

    def get_costs(self) -> float:
        """获取累计的 API 总成本。

        Returns:
            以美元计的总成本。
        """
        return self.research_costs

    def get_step_costs(self) -> dict[str, float]:
        """获取各研究步骤的 API 成本明细。

        Returns:
            步骤名称到其美元成本的字典。
        """
        return dict(self.step_costs)

    def set_verbose(self, verbose: bool) -> None:
        """设置详细输出模式。

        Args:
            verbose: 是否启用详细输出。
        """
        self.verbose = verbose

    def add_costs(self, cost: float) -> None:
        """累加 API 成本。

        成本会计入由 ``_current_step`` 指定的当前步骤。

        Args:
            cost: 以美元计的成本金额。

        Raises:
            ValueError: 当 cost 不是数字时。
        """
        if not isinstance(cost, (float, int)):
            raise ValueError("成本必须是整数或浮点数")
        self.research_costs += cost
        step = self._current_step
        self.step_costs[step] = self.step_costs.get(step, 0.0) + cost
        if self.log_handler:
            self._log_event("research", step="cost_update", details={
                "cost": cost,
                "total_cost": self.research_costs,
                "step_name": step,
            })

    def add_memory_cost_tokens(self, tokens: float) -> None:
        """记忆判定/摘要回调：入参是 token 数（不是美元），单独记账。"""
        self.memory_cost_tokens += float(tokens)
