import json_repair
from typing import Any, List, Dict

from gpt_researcher.llm_provider.generic.base import ReasoningEfforts


def _normalize_sub_queries(parsed: Any, fallback_query: str) -> List[str]:
    """将 LLM 返回的解析结果规范化为扁平的查询字符串列表。

    ``json_repair.loads`` 可能返回列表、字典（如 ``{"queries": [...]}``
    或单个 ``{"query": "..."}``）、裸字符串，或在模型未返回合法 JSON 时返回 ``None``。
    调用方期望的是 ``list[str]``，否则会在 ``.append`` 或迭代时报错，
    因此在这里做防御性归一化。
    """
    if isinstance(parsed, dict):
        for key in ("queries", "sub_queries", "subQueries", "items"):
            value = parsed.get(key)
            if isinstance(value, list):
                parsed = value
                break
        else:
            # 单查询字典（如 {"query": "..."}）或无法识别的结构。
            single = parsed.get("query")
            parsed = [single] if isinstance(single, str) else []

    if isinstance(parsed, str):
        parsed = [parsed] if parsed.strip() else []

    if not isinstance(parsed, list):
        parsed = []

    queries = [str(item).strip() for item in parsed if str(item).strip()]
    if not queries and fallback_query.strip():
        return [fallback_query.strip()]
    return queries
from ..tools.model_gateway import ModelGateway, ModelTier
from ..prompts import PromptFamily
from ..config import Config
import logging

logger = logging.getLogger(__name__)

async def get_search_results(
    query: str,
    retriever: Any,
    query_domains: List[str] = None,
    researcher=None,
    max_results: int | None = None,
) -> List[Dict[str, Any]]:
    """
    获取给定查询的网络搜索结果。

    Args:
        query: 搜索查询
        retriever: 检索器实例
        query_domains: 可选，限定搜索的域名列表
        researcher: 研究者实例（MCP 检索器需要）
        max_results: 可选，结果数量上限

    Returns:
        搜索结果列表
    """
    import asyncio

    from ..tools.adapters.search import SearchTool
    from ..tools.contract import ToolCall
    from ..tools.executor import RunContext, ToolExecutor
    from ..tools.registry import RetrieverSpec, retriever_caps, retriever_name

    if researcher is not None:
        spec = RetrieverSpec(
            name=retriever_name(retriever),
            import_path=retriever.__module__,
            class_name=retriever.__name__,
            caps=retriever_caps(retriever),
        )
        ctx = RunContext.from_researcher(researcher)
        if query_domains is not None:
            ctx.query_domains = list(query_domains)
        if max_results is not None:
            ctx.max_search_results_per_query = int(max_results)
        executor = getattr(researcher, "tool_executor", None) or ToolExecutor(
            getattr(researcher, "events", None)
        )
        result = await executor.run(
            SearchTool(spec),
            ToolCall(
                tool=f"search.{spec.name}",
                args={"query": query, "query_domains": list(query_domains or []), "max_results": max_results},
            ),
            ctx,
        )
        return result.raw if result.raw is not None else []

    # 没有研究者（外部使用者）：保留旧行为
    if retriever_caps(retriever).needs_run_context:
        search_retriever = retriever(
            query,
            query_domains=query_domains,
            researcher=researcher,
        )
    else:
        search_retriever = retriever(query, query_domains=query_domains)

    search_kwargs = {}
    if max_results is not None:
        search_kwargs["max_results"] = max_results

    # 检索器的搜索是阻塞式 HTTP 调用，用线程池避免阻塞事件循环
    return await asyncio.to_thread(search_retriever.search, **search_kwargs)

async def generate_sub_queries(
    query: str,
    parent_query: str,
    report_type: str,
    context: List[Dict[str, Any]],
    cfg: Config,
    cost_callback: callable = None,
    prompt_family: type[PromptFamily] | PromptFamily = PromptFamily,
    **kwargs
) -> List[str]:
    """
    使用指定的 LLM 模型生成子查询。

    Args:
        query: 原始查询
        parent_query: 父查询
        report_type: 报告类型
        max_iterations: 研究迭代的最大次数
        context: 搜索结果上下文
        cfg: 配置对象
        cost_callback: 成本计算回调
        prompt_family: 提示词家族

    Returns:
        子查询列表
    """
    gen_queries_prompt = prompt_family.generate_search_queries_prompt(
        query,
        parent_query,
        report_type,
        max_iterations=cfg.max_iterations or 3,
        context=context,
    )

    gateway = ModelGateway(cfg, events=None)
    outcome = await gateway.text(
        ModelTier.STRATEGIC,
        [{"role": "user", "content": gen_queries_prompt}],
        purpose="plan.sub_queries",
        attempt=1,
        model=cfg.strategic_llm_model,
        llm_provider=cfg.strategic_llm_provider,
        max_tokens=None,
        llm_kwargs=cfg.llm_kwargs,
        reasoning_effort=ReasoningEfforts.Medium.value,
        cost_callback=cost_callback,
        **kwargs
    )
    if outcome.ok:
        response = outcome.text
    else:
        logger.warning(
            f"战略 LLM 出错：{outcome.error_type or outcome.reason}。"
            f"正使用 max_tokens={cfg.strategic_token_limit} 重试。"
        )
        logger.warning(f"参见 https://github.com/xingxingxing77/GPTResearcher77/issues/1022")
        outcome = await gateway.text(
            ModelTier.STRATEGIC,
            [{"role": "user", "content": gen_queries_prompt}],
            purpose="plan.sub_queries",
            attempt=2,
            model=cfg.strategic_llm_model,
            max_tokens=cfg.strategic_token_limit,
            llm_provider=cfg.strategic_llm_provider,
            llm_kwargs=cfg.llm_kwargs,
            cost_callback=cost_callback,
            **kwargs
        )
        if outcome.ok:
            response = outcome.text
            logger.warning(f"使用 max_tokens={cfg.strategic_token_limit} 重试成功。")
        else:
            logger.warning(f"使用 max_tokens={cfg.strategic_token_limit} 重试失败。")
            logger.warning(
                f"战略 LLM 出错：{outcome.error_type or outcome.reason}。回退到 smart LLM。"
            )
            outcome = await gateway.text(
                ModelTier.SMART,
                [{"role": "user", "content": gen_queries_prompt}],
                purpose="plan.sub_queries",
                attempt=3,
                model=cfg.smart_llm_model,
                temperature=cfg.temperature,
                max_tokens=cfg.smart_token_limit,
                llm_provider=cfg.smart_llm_provider,
                llm_kwargs=cfg.llm_kwargs,
                cost_callback=cost_callback,
                **kwargs
            )
            if not outcome.ok:
                raise RuntimeError(
                    f"未能从 {cfg.smart_llm_provider} API 获取响应"
                )
            response = outcome.text

    return _normalize_sub_queries(json_repair.loads(response), query)

"""
把「规划研究大纲」落到可执行的子查询上：正常路径调用 LLM 生成一组子查询字符串；
若 MCP 是唯一检索器，则跳过大纲生成，直接返回 [query]。
唯一调用方是 ResearchConductor.plan_research，返回值随后被逐个交给 _process_sub_query
（或向量库版本）去检索。
它不产出章节/结构化大纲，名字里的 outline 指的就是这份研究问题清单。
"""
async def plan_research_outline(
    query: str,
    search_results: List[Dict[str, Any]],
    agent_role_prompt: str,
    cfg: Config,
    parent_query: str,
    report_type: str,
    cost_callback: callable = None,
    retriever_names: List[str] = None,
    **kwargs
) -> List[str]:
    """
    生成后续逐个检索用的子查询清单（MCP 为唯一检索器时直接返回原查询；不是结构化大纲）。

    Args:
        query: 原始查询
        search_results: 初始搜索结果
        agent_role_prompt: 智能体角色提示词
        cfg: 配置对象
        parent_query: 父查询
        report_type: 报告类型
        cost_callback: 成本计算回调
        retriever_names: 正在使用的检索器名称

    Returns:
        子查询列表
    """
    # 处理未提供 retriever_names 的情况
    if retriever_names is None:
        retriever_names = []
    
    # 对 MCP 检索器，可能需要跳过子查询生成
    # 判断 MCP 是唯一检索器，还是多个检索器之一
    if retriever_names and ("mcp" in retriever_names or "MCPRetriever" in retriever_names):
        mcp_only = (len(retriever_names) == 1 and 
                   ("mcp" in retriever_names or "MCPRetriever" in retriever_names))
        
        if mcp_only:
            # 若 MCP 是唯一检索器，跳过子查询生成
            logger.info("仅使用 MCP 检索器——跳过子查询生成")
            # 返回原始查询，避免额外的搜索迭代
            return [query]
        else:
            # 若 MCP 只是多个检索器之一，则为其他检索器生成子查询
            logger.info("MCP 与其他检索器共用——为非 MCP 检索器生成子查询")

    # 为研究大纲生成子查询
    sub_queries = await generate_sub_queries(
        query,
        parent_query,
        report_type,
        search_results,
        cfg,
        cost_callback,
        **kwargs
    )

    return sub_queries
