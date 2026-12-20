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
旧版统一入口（兼容封装）：函数名与参数不变，内部按旧默认值调 ModelGateway.text()。
成功时返回正文；失败时抛 RuntimeError（与改动前一致）。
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
    if model is None:
        raise ValueError("model 不能为 None")
    if max_tokens is not None and max_tokens > 200_000:
        raise ValueError(
            f"max_tokens={max_tokens} 超过当前任何可用模型的最大输出上限"
            "（截至 2025 年底为 128k）。"
            "请检查 FAST_TOKEN_LIMIT / SMART_TOKEN_LIMIT / "
            "STRATEGIC_TOKEN_LIMIT 环境变量是否拼写有误。"
        )
    from ..tools.model_gateway import ModelGateway, ModelTier

    gateway = ModelGateway(None, events=None, cost_callback=None)
    outcome = await gateway.text(
        ModelTier.SMART,
        messages,
        purpose="legacy",
        max_tokens=max_tokens,
        temperature=temperature,
        stream=stream,
        websocket=websocket,
        reasoning_effort=reasoning_effort,
        model=model,
        llm_provider=llm_provider,
        llm_kwargs=llm_kwargs,
        cost_callback=cost_callback,
        **kwargs,
    )
    if outcome.ok:
        return outcome.text
    logging.error(f"未能从 {llm_provider} API 获取响应")
    raise RuntimeError(f"未能从 {llm_provider} API 获取响应")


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
