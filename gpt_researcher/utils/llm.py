"""GPT Researcher 的 LLM 工具。

本模块提供通过统一接口与各类 LLM 提供商交互的工具函数。
"""
from __future__ import annotations

import logging
import os
from typing import Any
import asyncio

from langchain_core.output_parsers import PydanticOutputParser
from langchain_core.prompts import PromptTemplate

from gpt_researcher.llm_provider.generic.base import (
    NO_SUPPORT_TEMPERATURE_MODELS,
    SUPPORT_REASONING_EFFORT_MODELS,
    ReasoningEfforts,
)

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
    """通过 OpenAI 接口创建聊天补全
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

        if not response:
            last_exception = RuntimeError("LLM 提供商返回了空响应")
            logging.getLogger(__name__).warning(
                f"LLM 返回空响应（第 {attempt}/{max_attempts} 次尝试）"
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
            cost_callback(llm_costs)

        return response

    logging.error(f"未能从 {llm_provider} API 获取响应")
    raise RuntimeError(f"未能从 {llm_provider} API 获取响应") from last_exception


async def construct_subtopics(
    task: str,
    data: str,
    config,
    subtopics: list = [],
    prompt_family: type[PromptFamily] | PromptFamily = PromptFamily,
    **kwargs
) -> list:
    """
    基于给定任务和数据构造子主题。

    Args:
        task (str): 主任务或主题。
        data (str): 用于提供上下文的附加数据。
        config: 配置设置。
        subtopics (list, optional): 已有的子主题，默认为 []。
        prompt_family (PromptFamily): 提示词家族
        **kwargs: 其他关键字参数。

    Returns:
        list: 构造出的子主题列表。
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
