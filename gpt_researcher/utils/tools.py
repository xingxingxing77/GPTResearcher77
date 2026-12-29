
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


def get_available_providers_with_tools() -> List[str]:
    return [
        "openai",
        "anthropic",
        "google_genai",
        "azure_openai",
        "fireworks",
        "groq",
    ]


def supports_tools(provider: str) -> bool:
    return provider in get_available_providers_with_tools()
