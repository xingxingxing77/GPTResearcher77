"""计划 112：统一的工具循环（追问与 MCP 共用一份实现）。"""

from __future__ import annotations

import inspect
from dataclasses import dataclass, field
from typing import Any, Callable, Protocol, Sequence

from pydantic import BaseModel

from .contract import Caps, ToolCall, ToolKind, ToolResult, ToolStatus
from .executor import RunContext, ToolExecutor
from .model_gateway import ModelGateway, ModelOutcome, ModelTier


class LoopTool(Protocol):
    name: str
    description: str
    args_schema: type[BaseModel]

    async def run(self, call: ToolCall, ctx: RunContext) -> ToolResult: ...


class FunctionLoopTool:
    """把一个同步或异步函数包成循环工具。fn 接收参数字典，返回值放在 ToolResult.raw。"""

    def __init__(
        self,
        name: str,
        description: str,
        args_schema: type[BaseModel],
        fn: Callable[[dict], Any],
        *,
        kind: ToolKind,
        model_text: Callable[[Any], str] | None = None,
    ) -> None:
        self.name = name
        self.description = description or ""
        self.args_schema = args_schema
        self.fn = fn
        self.kind = kind
        self.caps = Caps()
        self.model_text = model_text or str

    async def run(self, call: ToolCall, ctx: RunContext) -> ToolResult:
        value = self.fn(dict(call.args or {}))
        if inspect.isawaitable(value):
            value = await value
        return ToolResult(status=ToolStatus.OK, raw=value)


@dataclass
class ToolRound:
    calls: list[dict]
    results: list[ToolResult]


@dataclass
class ToolLoopResult:
    text: str
    rounds: list[ToolRound] = field(default_factory=list)
    model_outcomes: list[ModelOutcome] = field(default_factory=list)
    total_cost_usd: float = 0.0
    stop_reason: str = ""  # "final" | "max_rounds" | "model_failed"


def _tool_schema(tool: LoopTool) -> dict:
    schema_cls = getattr(tool, "args_schema", None)
    if hasattr(schema_cls, "model_json_schema"):
        parameters = schema_cls.model_json_schema()
        parameters = {
            key: value
            for key, value in parameters.items()
            if key not in ("title", "description")
        }
    elif isinstance(schema_cls, dict):
        parameters = dict(schema_cls)
    else:
        parameters = {"type": "object", "properties": {}}
    return {
        "type": "function",
        "function": {
            "name": tool.name,
            "description": getattr(tool, "description", "") or "",
            "parameters": parameters,
        },
    }


def _human_error(tool_name: str, error: str, status: ToolStatus) -> str:
    text = str(error or "")
    lowered = text.lower()
    if status is ToolStatus.TIMEOUT or "timeout" in lowered or "timed out" in lowered:
        return f"工具 '{tool_name}' 执行超时。操作耗时过长，请重试或检查网络连接。"
    if "connection" in lowered or "network" in lowered:
        return f"工具 '{tool_name}' 因网络问题失败。请检查网络连接后重试。"
    if "permission" in lowered or "access" in lowered:
        return f"工具 '{tool_name}' 因权限不足而失败。请检查 API key 或访问凭证。"
    return f"工具 '{tool_name}' 发生错误：{text}。更多细节请查看日志。"


def result_text_for_model(tool: Any, result: ToolResult) -> str:
    """把一次工具结果转成给模型看的文字：正常走工具自带的 model_text，失败给人话说明。"""
    if result.status is ToolStatus.OK:
        converter = getattr(tool, "model_text", None)
        if callable(converter):
            try:
                return str(converter(result.raw))
            except Exception:  # noqa: BLE001
                return "" if result.raw is None else str(result.raw)
        return "" if result.raw is None else str(result.raw)
    name = getattr(tool, "name", "") or ""
    return _human_error(name or "unknown", result.error or result.status.value, result.status)


async def run_tool_loop(
    gateway: ModelGateway,
    executor: ToolExecutor,
    ctx: RunContext,
    *,
    messages: list,
    tools: Sequence[LoopTool],
    max_rounds: int,
    purpose: str,
    tier: ModelTier | str = ModelTier.SMART,
    temperature: float | None = None,
    max_tokens: int | None = None,
    finalize_without_tools: bool = True,
) -> ToolLoopResult:
    tool_list = list(tools)
    tool_map = {tool.name: tool for tool in tool_list}
    schemas = [_tool_schema(tool) for tool in tool_list]

    history = [dict(m) if isinstance(m, dict) else m for m in (messages or [])]
    rounds: list[ToolRound] = []
    outcomes: list[ModelOutcome] = []
    total_cost = 0.0

    while True:
        outcome = await gateway.tools(
            tier,
            history,
            tools=schemas,
            purpose=purpose,
            temperature=temperature,
            max_tokens=max_tokens,
        )
        outcomes.append(outcome)
        total_cost += float(outcome.cost_usd or 0.0)
        if not outcome.ok:
            return ToolLoopResult(
                text="",
                rounds=rounds,
                model_outcomes=outcomes,
                total_cost_usd=total_cost,
                stop_reason="model_failed",
            )

        data = outcome.data if isinstance(outcome.data, dict) else {}
        text = data.get("text")
        if text is None:
            text = outcome.text
        text = str(text or "")
        calls = data.get("tool_calls") or []
        if not calls:
            return ToolLoopResult(
                text=text,
                rounds=rounds,
                model_outcomes=outcomes,
                total_cost_usd=total_cost,
                stop_reason="final",
            )

        call_records: list[dict] = []
        results: list[ToolResult] = []
        call_tools: list[Any] = []
        for raw_call in calls:
            if not isinstance(raw_call, dict):
                continue
            name = str(raw_call.get("name") or "")
            args = raw_call.get("args") if isinstance(raw_call.get("args"), dict) else {}
            raw_id = str(raw_call.get("id") or "")
            if raw_id:
                call = ToolCall(tool=name, args=dict(args), call_id=raw_id)
            else:
                call = ToolCall(tool=name, args=dict(args))
            tool = tool_map.get(name)
            if tool is None:
                result = ToolResult(
                    status=ToolStatus.FAILED,
                    error=f"未找到名为 '{name}' 的工具",
                    error_type="ToolNotFound",
                )
            else:
                result = await executor.run(tool, call, ctx)
            call_records.append({"id": call.call_id, "name": name, "args": dict(args)})
            results.append(result)
            call_tools.append(tool)

        if not call_records:
            return ToolLoopResult(
                text=text,
                rounds=rounds,
                model_outcomes=outcomes,
                total_cost_usd=total_cost,
                stop_reason="final",
            )

        history.append({"role": "assistant", "content": text, "tool_calls": call_records})
        for record, tool, result in zip(call_records, call_tools, results):
            history.append(
                {
                    "role": "tool",
                    "tool_call_id": record["id"],
                    "name": record["name"],
                    "content": result_text_for_model(tool, result),
                }
            )
        rounds.append(ToolRound(calls=call_records, results=results))

        if len(rounds) >= max_rounds:
            if not finalize_without_tools:
                return ToolLoopResult(
                    text="",
                    rounds=rounds,
                    model_outcomes=outcomes,
                    total_cost_usd=total_cost,
                    stop_reason="max_rounds",
                )
            final = await gateway.text(
                tier,
                history,
                purpose=purpose,
                temperature=temperature,
                max_tokens=max_tokens,
            )
            outcomes.append(final)
            total_cost += float(final.cost_usd or 0.0)
            if not final.ok:
                return ToolLoopResult(
                    text="",
                    rounds=rounds,
                    model_outcomes=outcomes,
                    total_cost_usd=total_cost,
                    stop_reason="model_failed",
                )
            return ToolLoopResult(
                text=final.text,
                rounds=rounds,
                model_outcomes=outcomes,
                total_cost_usd=total_cost,
                stop_reason="max_rounds",
            )
