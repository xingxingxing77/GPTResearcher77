"""
GPT Researcher 的工具调用 LLM 工具

本模块基于统一的工具循环（计划 112），提供与提供商无关的工具调用能力。
"""

import inspect
import logging
from types import SimpleNamespace
from typing import Any, Dict, List, Tuple, Callable, Optional

from pydantic import BaseModel, ConfigDict, create_model

from .llm import create_chat_completion
from ..tools.contract import ToolKind
from ..tools.executor import RunContext, ToolExecutor
from ..tools.model_gateway import ModelGateway, ModelTier
from ..tools.tool_loop import (
    FunctionLoopTool,
    result_text_for_model,
    run_tool_loop,
)

logger = logging.getLogger(__name__)

SEARCH_TOOL_NAME = "search_tool"
SEARCH_TOOL_DESCRIPTION = "当需要当前上下文之外的最新事件或网络信息时，执行网络搜索"


class _SearchToolArgs(BaseModel):
    model_config = ConfigDict(title=SEARCH_TOOL_NAME)
    query: str


def _format_search_result(raw: Any, query: str = "") -> str:
    """把 quick_search 的原始返回整理成给模型看的文字（与原 search_tool 一致）。"""
    if raw and isinstance(raw, dict) and "results" in raw:
        lines = [f"搜索查询 '{query}' 的结果：\n\n"]
        for result in (raw.get("results") or [])[:5]:
            if not isinstance(result, dict):
                continue
            content = str(result.get("content", "") or "")[:300]
            lines.append(f"标题：{result.get('title', '')}\n")
            lines.append(f"内容：{content}……\n")
            lines.append(f"URL：{result.get('url', '')}\n\n")
        return "".join(lines)
    return f"未找到与 {query} 相关的搜索结果"


def _args_model_from_schema(name: str, parameter_schema: Optional[Dict] = None):
    if isinstance(parameter_schema, type) and issubclass(parameter_schema, BaseModel):
        return parameter_schema
    schema = parameter_schema if isinstance(parameter_schema, dict) else {}
    properties = schema.get("properties") if isinstance(schema.get("properties"), dict) else {}
    required = set(schema.get("required") or [])
    type_map = {
        "string": str,
        "integer": int,
        "number": float,
        "boolean": bool,
        "array": list,
        "object": dict,
    }
    fields: Dict[str, Any] = {}
    for key, spec in properties.items():
        spec = spec if isinstance(spec, dict) else {}
        python_type = type_map.get(str(spec.get("type") or ""), Any)
        default = ... if key in required else None
        fields[key] = (python_type, default)
    model_name = f"{name or 'custom'}_args"
    return create_model(model_name, **fields)


def _as_loop_tool(tool: Any) -> Any:
    """兼容旧调用方传入的 LangChain 工具；已是循环工具（异步 run）则原样返回。"""
    if inspect.iscoroutinefunction(getattr(tool, "run", None)) and hasattr(tool, "args_schema"):
        return tool
    name = getattr(tool, "name", "tool")
    description = getattr(tool, "description", "") or ""
    args_schema = getattr(tool, "args_schema", None)
    if not (isinstance(args_schema, type) and issubclass(args_schema, BaseModel)):
        if isinstance(args_schema, dict):
            args_schema = _args_model_from_schema(name, args_schema)
        else:
            raw_args = getattr(tool, "args", None)
            args_schema = _args_model_from_schema(name, raw_args if isinstance(raw_args, dict) else {})

    async def _invoke(args: dict):
        if hasattr(tool, "ainvoke"):
            return await tool.ainvoke(args)
        if hasattr(tool, "invoke"):
            return tool.invoke(args)
        result = tool(**args)
        if inspect.isawaitable(result):
            return await result
        return result

    return FunctionLoopTool(
        name,
        description,
        args_schema,
        _invoke,
        kind=ToolKind.SEARCH,
        model_text=str,
    )


async def create_chat_completion_with_tools(
    messages: List[Dict[str, str]],
    tools: List[Callable],
    model: str | None = None,
    temperature: float | None = 0.4,
    max_tokens: int | None = 4000,
    llm_provider: str | None = None,
    llm_kwargs: Dict[str, Any] | None = None,
    cost_callback: Callable = None,
    websocket: Any | None = None,
    on_tool_result: Callable[[str, dict, Any], None] | None = None,
    **kwargs
) -> Tuple[str, List[Dict[str, Any]]]:
    """
    创建支持跨所有 LLM 提供商的工具调用聊天补全（一轮工具调用 + 一次最终补全）。

    Args:
        messages: 包含 role 和 content 的聊天消息列表
        tools: 工具列表（循环工具或旧的 LangChain 工具）
        model: 要使用的模型（来自配置）
        temperature: 生成温度
        max_tokens: 生成的最大 token 数
        llm_provider: LLM 提供商名称（来自配置）
        llm_kwargs: 其他 LLM 关键字参数
        cost_callback: 成本统计回调函数
        websocket: 可选的流式输出 websocket
        on_tool_result: 每执行完一个工具调用时的回调 (工具名, 参数, 原始返回)
        **kwargs: 其他参数

    Returns:
        (response_content, tool_calls_metadata) 元组
    """
    loop_tools = []
    for tool in tools or []:
        try:
            loop_tools.append(_as_loop_tool(tool))
        except Exception as exc:  # noqa: BLE001
            logger.warning("跳过无法识别的工具：%s", exc)

    cfg = SimpleNamespace(
        smart_llm_model=model,
        smart_llm_provider=llm_provider,
        smart_token_limit=max_tokens,
        llm_kwargs=dict(llm_kwargs or {}),
    )
    gateway = ModelGateway(cfg, events=None, cost_callback=cost_callback)
    ctx = RunContext(cfg=cfg, websocket=websocket)
    try:
        round_result = await run_tool_loop(
            gateway,
            ToolExecutor(),
            ctx,
            messages=messages,
            tools=loop_tools,
            max_rounds=1,
            purpose="chat.answer",
            tier=ModelTier.SMART,
            temperature=temperature,
            max_tokens=max_tokens,
            finalize_without_tools=True,
        )
    except Exception as exc:  # noqa: BLE001
        logger.error(
            "工具调用聊天补全时出错：%s: %s",
            type(exc).__name__,
            exc,
            exc_info=True,
        )
        round_result = None

    if round_result is None or round_result.stop_reason == "model_failed":
        logger.info("回退到不带工具的普通聊天补全")
        response = await create_chat_completion(
            model=model,
            messages=messages,
            temperature=temperature,
            max_tokens=max_tokens,
            llm_provider=llm_provider,
            llm_kwargs=llm_kwargs,
            cost_callback=cost_callback,
            websocket=websocket,
            **kwargs
        )
        return response, []

    tool_map = {tool.name: tool for tool in loop_tools}
    tool_calls_metadata: List[Dict[str, Any]] = []
    for round_ in round_result.rounds:
        for call, result in zip(round_.calls, round_.results):
            tool_name = call.get("name", "unknown")
            tool_args = call.get("args", {})
            call_id = call.get("id", "")
            raw = result.raw
            model_result = result_text_for_model(tool_map.get(tool_name), result)
            if on_tool_result is not None:
                try:
                    on_tool_result(tool_name, tool_args, raw)
                except Exception as exc:  # noqa: BLE001
                    logger.warning("on_tool_result 回调出错：%s", exc)
            preview = (
                model_result[:200] + "..." if len(model_result) > 200 else model_result
            )
            tool_calls_metadata.append({
                "tool": tool_name,
                "args": tool_args,
                "call_id": call_id,
                "result": preview,
            })

    return round_result.text or "", tool_calls_metadata


def create_search_tool(search_function: Callable[[str], Dict]) -> Callable:
    """
    创建一个标准化的搜索工具，供开启工具调用的聊天补全使用。

    Args:
        search_function: 接收查询字符串并返回搜索结果的函数

    Returns:
        FunctionLoopTool：名称为 search_tool，说明与参数结构保持原样
    """
    state = {"query": ""}

    def _search(args: dict):
        query = str((args or {}).get("query") or "")
        state["query"] = query
        try:
            return search_function(query)
        except Exception as exc:  # noqa: BLE001
            logger.error(
                "搜索工具出错：%s: %s",
                type(exc).__name__,
                exc,
                exc_info=True,
            )
            return {"error": str(exc), "results": []}

    return FunctionLoopTool(
        SEARCH_TOOL_NAME,
        SEARCH_TOOL_DESCRIPTION,
        _SearchToolArgs,
        _search,
        kind=ToolKind.SEARCH,
        model_text=lambda raw: _format_search_result(raw, state["query"]),
    )


def create_custom_tool(
    name: str,
    description: str,
    function: Callable,
    parameter_schema: Optional[Dict] = None
) -> Callable:
    """
    创建一个自定义工具，供开启工具调用的聊天补全使用。

    Args:
        name: 工具名称
        description: 工具功能描述
        function: 实际执行的函数
        parameter_schema: 可选的函数参数 schema

    Returns:
        FunctionLoopTool：带名称、说明、参数结构与执行函数
    """
    args_schema = _args_model_from_schema(name, parameter_schema)

    def _call(args: dict):
        try:
            result = function(**(args or {}))
            return result if result is not None else "工具执行成功"
        except Exception as exc:  # noqa: BLE001
            logger.error(
                "自定义工具 '%s' 出错：%s: %s",
                name,
                type(exc).__name__,
                exc,
                exc_info=True,
            )
            raise

    return FunctionLoopTool(
        name,
        description,
        args_schema,
        _call,
        kind=ToolKind.SEARCH,
        model_text=str,
    )


# 常见工具模式的工具函数
def get_available_providers_with_tools() -> List[str]:
    """
    获取支持工具调用的 LLM 提供商列表。

    Returns:
        支持函数调用的提供商名称列表
    """
    return [
        "openai",
        "anthropic",
        "google_genai",
        "azure_openai",
        "fireworks",
        "groq",
    ]


def supports_tools(provider: str) -> bool:
    """
    检查给定提供商是否支持工具调用。

    Args:
        provider: LLM 提供商名称

    Returns:
        提供商支持工具调用时返回 True，否则返回 False
    """
    return provider in get_available_providers_with_tools()
