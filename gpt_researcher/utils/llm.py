"""GPT Researcher 的 LLM 工具。

本模块提供通过统一接口与各类 LLM 提供商交互的工具函数。
"""
from __future__ import annotations

import logging
import os
import time
from typing import Any
import asyncio

from langchain_core.output_parsers import PydanticOutputParser
from langchain_core.prompts import PromptTemplate

from gpt_researcher.llm_provider.generic.base import (
    NO_SUPPORT_TEMPERATURE_MODELS,
    SUPPORT_REASONING_EFFORT_MODELS,
    ReasoningEfforts,
)

from ..events import EventKind, get_event_bus
from ..prompts import PromptFamily
from .costs import calculate_llm_cost
from .validators import Subtopics


def get_llm(llm_provider: str, **kwargs):
    """获取一个 LLM 提供商实例。

    Args:
        llm_provider: LLM 提供商名称（如 'openai'、'anthropic'）。
        **kwargs: 传给提供商的其他关键字参数。

    Returns:
        为指定提供商配置好的 GenericLLMProvider 实例。
    """
    from gpt_researcher.llm_provider import GenericLLMProvider
    return GenericLLMProvider.from_provider(llm_provider, **kwargs)


"""
所有 LLM 调用的统一入口：按 llm_provider 选择提供商，以流式或一次性方式取回文本，
成功时通过 cost_callback 回传本次调用的成本。
失败或返回空串会自动重试（流式且有 websocket 时只试 1 次，否则最多 10 次），
重试耗尽后抛 RuntimeError，而不是返回空字符串。
它并不只走 OpenAI 接口，OpenAI 只是众多 provider 之一。
"""
async def create_chat_completion(
        messages: list[dict[str, str]],
        model: str | None = None,
        temperature: float | None = 0.4,
        max_tokens: int | None = 4000,
        llm_provider: str | None = None,
        stream: bool = False,
        websocket: Any | None = None,
        llm_kwargs: dict[str, Any] | None = None,
        cost_callback: callable = None,
        reasoning_effort: str | None = ReasoningEfforts.Medium.value,
        **kwargs
) -> str:
    """调用指定 LLM 提供商完成一次聊天补全，并回传本次成本。
    Args:
        messages (list[dict[str, str]]): 发给聊天补全的消息。
        model (str, optional): 使用的模型，默认为 None。
        temperature (float, optional): 温度参数，默认为 0.4。
        max_tokens (int, optional): 最大 token 数，默认为 4000。
        llm_provider (str, optional): 使用的 LLM 提供商。
        stream (bool): 是否流式返回，默认为 False。
        webocket (WebSocket): 当前请求使用的 WebSocket，
        llm_kwargs (dict[str, Any], optional): 其他 LLM 关键字参数，默认为 None。
        cost_callback: 用于更新成本的回调函数。
        reasoning_effort (str, optional): OpenAI 推理模型的推理强度，默认为 'low'。
        **kwargs: 其他关键字参数。
    Returns:
        str: 聊天补全返回的响应。
    """
    # 校验输入
    if model is None:
        raise ValueError("model 不能为 None")
    # 对荒谬取值（例如环境变量写错）做兜底校验。每个模型实际的
    # 输出上限由上游提供商强制执行。
    if max_tokens is not None and max_tokens > 200_000:
        raise ValueError(
            f"max_tokens={max_tokens} 超过当前任何可用模型的最大输出上限"
            "（截至 2025 年底为 128k）。"
            "请检查 FAST_TOKEN_LIMIT / SMART_TOKEN_LIMIT / "
            "STRATEGIC_TOKEN_LIMIT 环境变量是否拼写有误。"
        )

    # 从支持的提供商中获取实例
    provider_kwargs = {'model': model}

    if llm_kwargs:
        provider_kwargs.update(llm_kwargs)

    if model in SUPPORT_REASONING_EFFORT_MODELS:
        provider_kwargs['reasoning_effort'] = reasoning_effort

    if model not in NO_SUPPORT_TEMPERATURE_MODELS:
        provider_kwargs['temperature'] = temperature
    else:
        # 这些模型强制使用默认温度，但输出上限依然生效
        # （langchain-openai 会把 max_tokens 映射为 API 的
        # max_completion_tokens）。注意对于推理模型，该上限
        # 也包含推理 token，因此预算需要额外留余量。
        provider_kwargs['temperature'] = None
    # 思考型 GLM：思考与回答共享输出额度，任何调用点传小额度都会被思考吃光导致
    # 正文为空（finish_reason=length，2026-11-15 端到端冒烟诊断实证）。按用户指令
    # "max_tokens 放开，不要进行限制"，对 glm-5.x 统一抬底到 65536（ARK 端点实测
    # 接受 65536、拒绝 200000）。
    if str(model).lower().startswith(("glm-5", "glm5")):
        max_tokens = max(int(max_tokens or 0), 65536)
    provider_kwargs['max_tokens'] = max_tokens

    if llm_provider == "openai":
        base_url = os.environ.get("OPENAI_BASE_URL", None)
        if base_url:
            provider_kwargs['openai_api_base'] = base_url

    provider = get_llm(llm_provider, **provider_kwargs)
    response = ""
    # 创建响应
    max_attempts = 1 if (stream and websocket is not None) else 10
    last_exception: Exception | None = None
    events = get_event_bus()
    started = time.monotonic()
    cost_usd = 0.0
    events.emit(
        EventKind.MODEL_CALL,
        "model",
        data={"model": model, "stream": bool(stream)},
    )
    async with events.span("model", model=model, stream=bool(stream)):
        for attempt in range(1, max_attempts + 1):
            try:
                response = await provider.get_chat_response(
                    messages, stream, websocket, **kwargs
                )
            except Exception as exc:
                last_exception = exc
                logging.getLogger(__name__).warning(
                    f"LLM 请求失败（第 {attempt}/{max_attempts} 次尝试）：{exc}"
                )
                if attempt < max_attempts:
                    await asyncio.sleep(min(2 ** (attempt - 1), 8))
                    continue
                break

            if not response or not response.strip():
                last_exception = RuntimeError("LLM 提供商返回了空响应")
                # 空响应诊断：打出模型、提示词规模与响应元数据，便于定位思考型模型
                # 的输出上限/内容审核/上下文超限等问题（2026-11-15 端到端冒烟引入）
                meta = getattr(provider, "last_response_metadata", None)
                logging.getLogger(__name__).warning(
                    "LLM 返回空响应（第 %d/%d 次尝试）：model=%s prompt_chars=%s metadata=%s",
                    attempt,
                    max_attempts,
                    model,
                    sum(len(str(m.get("content", ""))) for m in messages),
                    str(meta)[:300],
                )
                if attempt < max_attempts:
                    await asyncio.sleep(min(2 ** (attempt - 1), 8))
                    continue
                break

            if cost_callback:
                llm_costs = calculate_llm_cost(
                    llm_provider=llm_provider,
                    model=model,
                    input_content=str(messages),
                    output_content=response,
                    response_metadata=provider.last_response_metadata,
                    usage_metadata=provider.last_usage_metadata,
                    request_options=provider_kwargs,
                )
                cost_usd = float(llm_costs or 0.0)
                cost_callback(llm_costs)

            events.emit(
                EventKind.MODEL_RESULT,
                "model",
                data={
                    "seconds": round(time.monotonic() - started, 4),
                    "ok": True,
                    "cost_usd": cost_usd,
                    "attempts": attempt,
                },
            )
            return response

        events.emit(
            EventKind.MODEL_RESULT,
            "model",
            data={
                "seconds": round(time.monotonic() - started, 4),
                "ok": False,
                "cost_usd": cost_usd,
                "attempts": max_attempts,
                "error": type(last_exception).__name__ if last_exception else "RuntimeError",
            },
        )
        logging.error(f"未能从 {llm_provider} API 获取响应")
        raise RuntimeError(f"未能从 {llm_provider} API 获取响应") from last_exception


"""
让 LLM 把研究主题拆成子主题，并用 Pydantic 的 Subtopics 模型做结构化校验；
正常返回 Subtopics 对象（调用方通过 .subtopics 取列表），不是普通 list。
调用链是 GPTResearcher.get_subtopics → ReportGenerator.get_subtopics，
详细报告再据此逐个生成子主题报告。
任何异常都会原样退回传入的 subtopics 兜底值（类型可能退化为 list），
调用方不能假设返回值一定有 .subtopics 属性。
"""
async def construct_subtopics(
    task: str,
    data: str,
    config,
    subtopics: list = [],
    prompt_family: type[PromptFamily] | PromptFamily = PromptFamily,
    **kwargs
) -> list:
    """
    让 LLM 生成并结构化校验子主题，返回 Subtopics 对象；失败时原样退回传入的 subtopics。

    Args:
        task (str): 主任务或主题。
        data (str): 用于提供上下文的附加数据。
        config: 配置设置。
        subtopics (list, optional): 已有的子主题，默认为 []。
        prompt_family (PromptFamily): 提示词家族
        **kwargs: 其他关键字参数。

    Returns:
        Subtopics: 解析后的子主题模型；异常时原样返回传入的 subtopics。
    """
    try:
        parser = PydanticOutputParser(pydantic_object=Subtopics)

        prompt = PromptTemplate(
            template=prompt_family.generate_subtopics_prompt(),
            input_variables=["task", "data", "subtopics", "max_subtopics"],
            partial_variables={
                "format_instructions": parser.get_format_instructions()},
        )

        provider_kwargs = {'model': config.smart_llm_model}

        if config.llm_kwargs:
            provider_kwargs.update(config.llm_kwargs)

        if config.smart_llm_model in SUPPORT_REASONING_EFFORT_MODELS:
            provider_kwargs['reasoning_effort'] = ReasoningEfforts.High.value
        else:
            provider_kwargs['temperature'] = config.temperature
        provider_kwargs['max_tokens'] = config.smart_token_limit

        provider = get_llm(config.smart_llm_provider, **provider_kwargs)

        model = provider.llm

        chain = prompt | model | parser

        output = await chain.ainvoke({
            "task": task,
            "data": data,
            "subtopics": subtopics,
            "max_subtopics": config.max_subtopics
        }, **kwargs)

        return output

    except Exception as e:
        logging.getLogger(__name__).error(
            "解析子主题时发生异常：%s", e, exc_info=True
        )
        return subtopics
