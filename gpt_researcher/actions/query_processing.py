import json_repair
from typing import Any, List, Dict

from gpt_researcher.llm_provider.generic.base import ReasoningEfforts


def _normalize_sub_queries(parsed: Any, fallback_query: str) -> List[str]:
    if isinstance(parsed, dict):
        for key in ("queries", "sub_queries", "subQueries", "items"):
            value = parsed.get(key)
            if isinstance(value, list):
                parsed = value
                break
        else:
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
    if retriever_names is None:
        retriever_names = []
    
    if retriever_names and ("mcp" in retriever_names or "MCPRetriever" in retriever_names):
        mcp_only = (len(retriever_names) == 1 and 
                   ("mcp" in retriever_names or "MCPRetriever" in retriever_names))
        
        if mcp_only:
            logger.info("仅使用 MCP 检索器——跳过子查询生成")
            return [query]
        else:
            logger.info("MCP 与其他检索器共用——为非 MCP 检索器生成子查询")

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
