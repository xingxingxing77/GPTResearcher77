"""计划 108：模型调用统一入口（额度、重试、计费、结构化解析、事件都在这里做一次）。"""

from __future__ import annotations

import asyncio
import logging
import os
import time
from dataclasses import dataclass
from enum import Enum
from typing import Any, Callable

import json_repair
from pydantic import BaseModel

from ..events import EventBus, EventKind, get_event_bus
from ..llm_provider.generic.base import (
    NO_SUPPORT_TEMPERATURE_MODELS,
    SUPPORT_REASONING_EFFORT_MODELS,
    ReasoningEfforts,
)
from ..utils.costs import calculate_llm_cost

logger = logging.getLogger(__name__)

_TIER_DEFAULT = object()


async def _sleep(seconds: float) -> None:
    """重试等待（单独留一个函数，测试可替换成空操作）。"""
    await asyncio.sleep(seconds)


class ModelTier(str, Enum):
    FAST = "fast"
    SMART = "smart"
    STRATEGIC = "strategic"


@dataclass
class ModelOutcome:
    text: str = ""
    ok: bool = False
    reason: str = ""            # "" | "empty" | "timeout" | "error" | "invalid"
    error_type: str = ""
    data: Any = None            # json() 用：校验后的对象；失败为 None
    seconds: float = 0.0
    cost_usd: float = 0.0
    prompt_tokens: int = 0
    completion_tokens: int = 0
    attempts: int = 0
    model: str = ""
    provider: str = ""

    def text_or(self, default: str = "") -> str:
        return self.text if self.ok else default


def get_llm(llm_provider: str, **kwargs):
    """取提供商实例（转发到 utils.llm.get_llm，保持旧测试的替换点有效）。"""
    from ..utils import llm as llm_module

    return llm_module.get_llm(llm_provider, **kwargs)


def _tier_config(cfg: Any, tier: ModelTier) -> tuple[str | None, str | None, Any]:
    if cfg is None:
        return None, None, None
    prefix = tier.value
    model = getattr(cfg, f"{prefix}_llm_model", None)
    provider = getattr(cfg, f"{prefix}_llm_provider", None)
    token_limit = getattr(cfg, f"{prefix}_token_limit", None)
    return model, provider, token_limit


def _usage_tokens(provider: Any) -> tuple[int, int]:
    usage = getattr(provider, "last_usage_metadata", None) or {}
    response_meta = getattr(provider, "last_response_metadata", None) or {}
    if not usage and isinstance(response_meta, dict):
        usage = response_meta.get("usage") or response_meta.get("token_usage") or {}
    if not isinstance(usage, dict):
        return 0, 0
    prompt = usage.get("input_tokens", usage.get("prompt_tokens", 0)) or 0
    completion = usage.get("output_tokens", usage.get("completion_tokens", 0)) or 0
    try:
        return int(prompt), int(completion)
    except Exception:  # noqa: BLE001
        return 0, 0


def _to_langchain_messages(messages: list) -> list:
    """把对话字典转成 LangChain 消息（工具循环第二轮需要 assistant 的 tool_calls 与 tool 消息）。"""
    from langchain_core.messages import AIMessage, HumanMessage, SystemMessage, ToolMessage

    converted = []
    for msg in messages or []:
        if not isinstance(msg, dict):
            converted.append(msg)
            continue
        role = str(msg.get("role") or "user")
        content = msg.get("content")
        if content is None:
            content = ""
        if role == "system":
            converted.append(SystemMessage(content=content))
        elif role == "assistant":
            raw_calls = msg.get("tool_calls") or []
            if raw_calls:
                calls = []
                for tc in raw_calls:
                    if not isinstance(tc, dict):
                        continue
                    calls.append(
                        {
                            "id": str(tc.get("id") or ""),
                            "name": str(tc.get("name") or ""),
                            "args": tc.get("args") if isinstance(tc.get("args"), dict) else {},
                        }
                    )
                converted.append(AIMessage(content=content, tool_calls=calls))
            else:
                converted.append(AIMessage(content=content))
        elif role in ("tool", "function"):
            tool_call_id = msg.get("tool_call_id") or msg.get("call_id") or msg.get("id") or ""
            converted.append(ToolMessage(content=content, tool_call_id=str(tool_call_id)))
        else:
            converted.append(HumanMessage(content=content))
    return converted


def _extract_tool_calls(response: Any) -> list[dict]:
    calls = []
    for tc in getattr(response, "tool_calls", None) or []:
        if isinstance(tc, dict):
            args = tc.get("args")
            calls.append(
                {
                    "id": str(tc.get("id") or ""),
                    "name": str(tc.get("name") or ""),
                    "args": args if isinstance(args, dict) else {},
                }
            )
        else:
            args = getattr(tc, "args", None)
            calls.append(
                {
                    "id": str(getattr(tc, "id", "") or ""),
                    "name": str(getattr(tc, "name", "") or ""),
                    "args": args if isinstance(args, dict) else {},
                }
            )
    return calls


class ModelGateway:
    def __init__(
        self,
        cfg,
        *,
        events: EventBus | None = None,
        cost_callback: Callable[[float], None] | None = None,
    ) -> None:
        self.cfg = cfg
        self.events = events
        self.cost_callback = cost_callback

    def bind_cost(self, cost_callback: Callable[[float], None] | None) -> None:
        self.cost_callback = cost_callback

    def _bus(self) -> EventBus:
        return self.events if self.events is not None else get_event_bus()

    async def text(
        self,
        tier: ModelTier | str,
        messages: list[dict],
        *,
        purpose: str,
        step: str = "",
        max_tokens: Any = _TIER_DEFAULT,
        temperature: float | None = 0.4,
        stream: bool = False,
        websocket: Any | None = None,
        timeout: float | None = None,
        max_attempts: int | None = None,
        reasoning_effort: str | None = ReasoningEfforts.Medium.value,
        model: str | None = None,
        llm_provider: str | None = None,
        llm_kwargs: dict[str, Any] | None = None,
        cost_callback: Callable[[float], None] | None = None,
        attempt: int | None = None,
        **kwargs,
    ) -> ModelOutcome:
        tier = tier if isinstance(tier, ModelTier) else ModelTier(str(tier))
        cfg_model, cfg_provider, cfg_limit = _tier_config(self.cfg, tier)
        chosen_model = model or cfg_model
        chosen_provider = llm_provider if llm_provider is not None else cfg_provider
        if max_tokens is _TIER_DEFAULT:
            max_tokens = cfg_limit
        if llm_kwargs is None:
            llm_kwargs = getattr(self.cfg, "llm_kwargs", None) if self.cfg is not None else None
        if chosen_model is None:
            return ModelOutcome(
                ok=False,
                reason="error",
                error_type="ValueError",
                model="",
                provider=str(chosen_provider or ""),
            )
        if max_tokens is not None and max_tokens > 200_000:
            return ModelOutcome(
                ok=False,
                reason="error",
                error_type="ValueError",
                model=str(chosen_model),
                provider=str(chosen_provider or ""),
            )

        provider_kwargs: dict[str, Any] = {"model": chosen_model}
        if llm_kwargs:
            provider_kwargs.update(llm_kwargs)
        if chosen_model in SUPPORT_REASONING_EFFORT_MODELS:
            provider_kwargs["reasoning_effort"] = reasoning_effort
        if chosen_model not in NO_SUPPORT_TEMPERATURE_MODELS:
            provider_kwargs["temperature"] = temperature
        else:
            provider_kwargs["temperature"] = None
        if str(chosen_model).lower().startswith(("glm-5", "glm5")):
            max_tokens = max(int(max_tokens or 0), 65536)
        provider_kwargs["max_tokens"] = max_tokens
        if chosen_provider == "openai":
            base_url = os.environ.get("OPENAI_BASE_URL", None)
            if base_url:
                provider_kwargs["openai_api_base"] = base_url

        bus = self._bus()
        started = time.monotonic()
        call_data: dict[str, Any] = {
            "tier": tier.value,
            "purpose": purpose,
            "model": chosen_model,
            "stream": bool(stream),
            "prompt_chars": sum(len(str(m.get("content", ""))) for m in messages),
        }
        if attempt is not None:
            call_data["attempt"] = attempt
        bus.emit(EventKind.MODEL_CALL, purpose, data=call_data)
        attempts_allowed = (
            int(max_attempts)
            if max_attempts is not None
            else (1 if (stream and websocket is not None) else 10)
        )

        async def _run() -> ModelOutcome:
            try:
                provider = get_llm(chosen_provider, **provider_kwargs)
            except Exception as exc:  # noqa: BLE001
                return ModelOutcome(
                    ok=False,
                    reason="error",
                    error_type=type(exc).__name__,
                    attempts=0,
                    model=str(chosen_model),
                    provider=str(chosen_provider or ""),
                )
            last_exception: Exception | None = None
            last_reason = "error"
            for attempt in range(1, attempts_allowed + 1):
                try:
                    response = await provider.get_chat_response(
                        messages, stream, websocket, **kwargs
                    )
                except Exception as exc:  # noqa: BLE001
                    last_exception = exc
                    last_reason = "error"
                    logger.warning(
                        "LLM 请求失败（第 %d/%d 次尝试）：%s", attempt, attempts_allowed, exc
                    )
                    if attempt < attempts_allowed:
                        await _sleep(min(2 ** (attempt - 1), 8))
                        continue
                    break
                if not response or not response.strip():
                    last_exception = RuntimeError("LLM 提供商返回了空响应")
                    last_reason = "empty"
                    meta = getattr(provider, "last_response_metadata", None)
                    logger.warning(
                        "LLM 返回空响应（第 %d/%d 次尝试）：model=%s prompt_chars=%s metadata=%s",
                        attempt,
                        attempts_allowed,
                        chosen_model,
                        sum(len(str(m.get("content", ""))) for m in messages),
                        str(meta)[:300],
                    )
                    if attempt < attempts_allowed:
                        await _sleep(min(2 ** (attempt - 1), 8))
                        continue
                    break
                cost_usd = 0.0
                if cost_callback or self.cost_callback:
                    llm_costs = calculate_llm_cost(
                        llm_provider=chosen_provider,
                        model=chosen_model,
                        input_content=str(messages),
                        output_content=response,
                        response_metadata=getattr(provider, "last_response_metadata", None),
                        usage_metadata=getattr(provider, "last_usage_metadata", None),
                        request_options=provider_kwargs,
                    )
                    cost_usd = float(llm_costs or 0.0)
                    if cost_callback:
                        cost_callback(llm_costs)
                    if self.cost_callback:
                        self.cost_callback(llm_costs)
                prompt_tokens, completion_tokens = _usage_tokens(provider)
                return ModelOutcome(
                    text=response,
                    ok=True,
                    reason="",
                    seconds=round(time.monotonic() - started, 4),
                    cost_usd=cost_usd,
                    prompt_tokens=prompt_tokens,
                    completion_tokens=completion_tokens,
                    attempts=attempt,
                    model=str(chosen_model),
                    provider=str(chosen_provider or ""),
                )
            return ModelOutcome(
                ok=False,
                reason=last_reason,
                error_type=type(last_exception).__name__ if last_exception else "RuntimeError",
                attempts=attempts_allowed,
                model=str(chosen_model),
                provider=str(chosen_provider or ""),
            )

        try:
            if timeout is not None:
                outcome = await asyncio.wait_for(_run(), timeout=timeout)
            else:
                outcome = await _run()
        except asyncio.TimeoutError:
            outcome = ModelOutcome(
                ok=False,
                reason="timeout",
                error_type="TimeoutError",
                attempts=0,
                model=str(chosen_model),
                provider=str(chosen_provider or ""),
            )
        outcome.seconds = outcome.seconds or round(time.monotonic() - started, 4)
        result_data: dict[str, Any] = {
            "purpose": purpose,
            "seconds": outcome.seconds,
            "ok": outcome.ok,
            "reason": outcome.reason,
            "attempts": outcome.attempts,
            "cost_usd": outcome.cost_usd,
            "prompt_tokens": outcome.prompt_tokens,
            "completion_tokens": outcome.completion_tokens,
            "error_type": outcome.error_type,
        }
        if attempt is not None:
            result_data["attempt"] = attempt
        bus.emit(EventKind.MODEL_RESULT, purpose, data=result_data)
        return outcome

    async def tools(
        self,
        tier: ModelTier | str,
        messages: list,
        *,
        tools: Any,
        purpose: str,
        tool_choice: Any | None = None,
        max_tokens: Any = _TIER_DEFAULT,
        temperature: float | None = None,
        step: str = "",
        timeout: float | None = None,
        max_attempts: int | None = None,
        model: str | None = None,
        llm_provider: str | None = None,
        llm_kwargs: dict[str, Any] | None = None,
        cost_callback: Callable[[float], None] | None = None,
        attempt: int | None = None,
        **kwargs,
    ) -> ModelOutcome:
        """带工具的模型调用：返回正文与工具调用列表；永不抛异常，计费与事件同 text()。"""
        tier = tier if isinstance(tier, ModelTier) else ModelTier(str(tier))
        cfg_model, cfg_provider, cfg_limit = _tier_config(self.cfg, tier)
        if max_tokens is _TIER_DEFAULT:
            max_tokens = cfg_limit
        chosen_model = model or cfg_model
        chosen_provider = llm_provider if llm_provider is not None else cfg_provider
        if llm_kwargs is None:
            llm_kwargs = getattr(self.cfg, "llm_kwargs", None) if self.cfg is not None else None
        if chosen_model is None:
            return ModelOutcome(
                ok=False,
                reason="error",
                error_type="ValueError",
                model="",
                provider=str(chosen_provider or ""),
            )
        if max_tokens is not None and max_tokens > 200_000:
            return ModelOutcome(
                ok=False,
                reason="error",
                error_type="ValueError",
                model=str(chosen_model),
                provider=str(chosen_provider or ""),
            )

        provider_kwargs: dict[str, Any] = {"model": chosen_model}
        if llm_kwargs:
            provider_kwargs.update(llm_kwargs)
        if chosen_model not in NO_SUPPORT_TEMPERATURE_MODELS and temperature is not None:
            provider_kwargs["temperature"] = temperature
        if max_tokens is not None:
            if str(chosen_model).lower().startswith(("glm-5", "glm5")):
                max_tokens = max(int(max_tokens), 65536)
            provider_kwargs["max_tokens"] = max_tokens
        if chosen_provider == "openai":
            base_url = os.environ.get("OPENAI_BASE_URL", None)
            if base_url:
                provider_kwargs["openai_api_base"] = base_url

        bus = self._bus()
        started = time.monotonic()
        call_data: dict[str, Any] = {
            "tier": tier.value,
            "purpose": purpose,
            "model": chosen_model,
            "stream": False,
            "prompt_chars": sum(len(str(m.get("content", ""))) for m in messages),
        }
        if attempt is not None:
            call_data["attempt"] = attempt
        bus.emit(EventKind.MODEL_CALL, purpose, data=call_data)
        attempts_allowed = int(max_attempts) if max_attempts is not None else 10

        async def _run() -> ModelOutcome:
            try:
                provider = get_llm(chosen_provider, **provider_kwargs)
            except Exception as exc:  # noqa: BLE001
                return ModelOutcome(
                    ok=False,
                    reason="error",
                    error_type=type(exc).__name__,
                    attempts=0,
                    model=str(chosen_model),
                    provider=str(chosen_provider or ""),
                )
            last_exception: Exception | None = None
            last_reason = "error"
            for attempt_no in range(1, attempts_allowed + 1):
                try:
                    lc_messages = _to_langchain_messages(messages)
                    reset = getattr(provider, "_reset_last_response_metadata", None)
                    if callable(reset):
                        reset()
                    llm = getattr(provider, "llm", None)
                    if llm is None:
                        raise AttributeError("模型提供商不支持工具绑定")
                    if tools:
                        if tool_choice is not None:
                            bound = llm.bind_tools(tools, tool_choice=tool_choice)
                        else:
                            bound = llm.bind_tools(tools)
                    else:
                        bound = llm
                    response = await bound.ainvoke(lc_messages)
                    capture = getattr(provider, "_capture_response_metadata", None)
                    if callable(capture):
                        capture(response)
                except Exception as exc:  # noqa: BLE001
                    last_exception = exc
                    last_reason = "error"
                    logger.warning(
                        "带工具 LLM 请求失败（第 %d/%d 次尝试）：%s",
                        attempt_no,
                        attempts_allowed,
                        exc,
                    )
                    if attempt_no < attempts_allowed:
                        await _sleep(min(2 ** (attempt_no - 1), 8))
                        continue
                    break
                content = getattr(response, "content", "")
                if not isinstance(content, str):
                    content = str(content or "")
                tool_calls = _extract_tool_calls(response)
                if not content.strip() and not tool_calls:
                    last_exception = RuntimeError("LLM 提供商返回了空响应")
                    last_reason = "empty"
                    logger.warning(
                        "带工具 LLM 返回空响应（第 %d/%d 次尝试）：model=%s prompt_chars=%s",
                        attempt_no,
                        attempts_allowed,
                        chosen_model,
                        sum(len(str(m.get("content", ""))) for m in messages),
                    )
                    if attempt_no < attempts_allowed:
                        await _sleep(min(2 ** (attempt_no - 1), 8))
                        continue
                    break
                cost_usd = 0.0
                if cost_callback or self.cost_callback:
                    llm_costs = calculate_llm_cost(
                        llm_provider=chosen_provider,
                        model=chosen_model,
                        input_content=str(messages),
                        output_content=content or str(tool_calls),
                        response_metadata=getattr(provider, "last_response_metadata", None),
                        usage_metadata=getattr(provider, "last_usage_metadata", None),
                        request_options=provider_kwargs,
                    )
                    cost_usd = float(llm_costs or 0.0)
                    if cost_callback:
                        cost_callback(llm_costs)
                    if self.cost_callback:
                        self.cost_callback(llm_costs)
                prompt_tokens, completion_tokens = _usage_tokens(provider)
                return ModelOutcome(
                    text=content,
                    ok=True,
                    reason="",
                    seconds=round(time.monotonic() - started, 4),
                    cost_usd=cost_usd,
                    prompt_tokens=prompt_tokens,
                    completion_tokens=completion_tokens,
                    attempts=attempt_no,
                    model=str(chosen_model),
                    provider=str(chosen_provider or ""),
                    data={"text": content, "tool_calls": tool_calls},
                )
            return ModelOutcome(
                ok=False,
                reason=last_reason,
                error_type=type(last_exception).__name__ if last_exception else "RuntimeError",
                attempts=attempts_allowed,
                model=str(chosen_model),
                provider=str(chosen_provider or ""),
            )

        try:
            if timeout is not None:
                outcome = await asyncio.wait_for(_run(), timeout=timeout)
            else:
                outcome = await _run()
        except asyncio.TimeoutError:
            outcome = ModelOutcome(
                ok=False,
                reason="timeout",
                error_type="TimeoutError",
                attempts=0,
                model=str(chosen_model),
                provider=str(chosen_provider or ""),
            )
        outcome.seconds = outcome.seconds or round(time.monotonic() - started, 4)
        result_data: dict[str, Any] = {
            "purpose": purpose,
            "seconds": outcome.seconds,
            "ok": outcome.ok,
            "reason": outcome.reason,
            "attempts": outcome.attempts,
            "cost_usd": outcome.cost_usd,
            "prompt_tokens": outcome.prompt_tokens,
            "completion_tokens": outcome.completion_tokens,
            "error_type": outcome.error_type,
        }
        if attempt is not None:
            result_data["attempt"] = attempt
        bus.emit(EventKind.MODEL_RESULT, purpose, data=result_data)
        return outcome

    async def json(
        self,
        tier: ModelTier | str,
        messages: list[dict],
        *,
        purpose: str,
        schema: type[BaseModel] | None = None,
        step: str = "",
        max_tokens: Any = _TIER_DEFAULT,
        temperature: float = 0.2,
        timeout: float | None = None,
        max_attempts: int | None = None,
        model: str | None = None,
        llm_provider: str | None = None,
        llm_kwargs: dict[str, Any] | None = None,
        cost_callback: Callable[[float], None] | None = None,
        **kwargs,
    ) -> ModelOutcome:
        outcome = await self.text(
            tier,
            messages,
            purpose=purpose,
            step=step,
            max_tokens=max_tokens,
            temperature=temperature,
            timeout=timeout,
            max_attempts=max_attempts,
            model=model,
            llm_provider=llm_provider,
            llm_kwargs=llm_kwargs,
            cost_callback=cost_callback,
            **kwargs,
        )
        if not outcome.ok:
            return outcome
        try:
            parsed = json_repair.loads(outcome.text)
            if schema is not None:
                if isinstance(parsed, str):
                    parsed = json_repair.loads(parsed)
                parsed = schema.model_validate(parsed)
        except Exception as exc:  # noqa: BLE001
            outcome.ok = False
            outcome.reason = "invalid"
            outcome.error_type = type(exc).__name__
            outcome.data = None
            return outcome
        outcome.data = parsed
        return outcome
