"""LLM API 成本估算工具。"""

from __future__ import annotations

import logging
from collections.abc import Mapping
from typing import Any

import tiktoken

# 参见 OpenAI 价格页：https://openai.com/api/pricing/
ENCODING_MODEL = "o200k_base"
INPUT_COST_PER_TOKEN = 0.000005
OUTPUT_COST_PER_TOKEN = 0.000015
IMAGE_INFERENCE_COST = 0.003825
EMBEDDING_COST = 0.02 / 1000000  # 按新版 ada-3-small 估算

logger = logging.getLogger(__name__)

# (匹配模式, 输入 $/MTok, 输出 $/MTok) —— 首个匹配优先，因此更具体的
# 模式（如 "-mini"）必须排在其基础模型之前。
# 价格截至 2026 年 7 月：https://openai.com/api/pricing/
OPENAI_MODEL_PRICING = (
    (("gpt-5.5-pro",), 30.0, 180.0),
    (("gpt-5.5",), 5.0, 30.0),
    (("gpt-5.4-pro",), 30.0, 180.0),
    (("gpt-5.4-mini",), 0.75, 4.5),
    (("gpt-5.4-nano",), 0.2, 1.25),
    (("gpt-5.4",), 2.5, 15.0),
    (("gpt-5-mini",), 0.25, 2.0),
    (("gpt-5-nano",), 0.05, 0.4),
    (("gpt-5",), 1.25, 10.0),
    (("gpt-4.1-mini",), 0.4, 1.6),
    (("gpt-4.1-nano",), 0.1, 0.4),
    (("gpt-4.1",), 2.0, 8.0),
    (("gpt-4o-mini",), 0.15, 0.6),
    (("gpt-4o",), 2.5, 10.0),
    (("o4-mini",), 1.1, 4.4),
    (("o3-mini",), 1.1, 4.4),
    (("o3",), 2.0, 8.0),
)

ANTHROPIC_MODEL_PRICING = (
    (("claude-opus-4-7",), 5.0, 25.0),
    (("claude-opus-4-6",), 5.0, 25.0),
    (("claude-opus-4-5", "claude-4-opus"), 5.0, 25.0),
    (("claude-opus-4-1",), 15.0, 75.0),
    (("claude-opus-4",), 15.0, 75.0),
    (("claude-sonnet-4-6",), 3.0, 15.0),
    (("claude-sonnet-4-5", "claude-4-sonnet"), 3.0, 15.0),
    (("claude-sonnet-4",), 3.0, 15.0),
    (("claude-haiku-4-5",), 1.0, 5.0),
    (("claude-3-5-haiku",), 0.8, 4.0),
)

ANTHROPIC_US_INFERENCE_GEO_MODELS = (
    "claude-opus-4-7",
    "claude-opus-4-6",
    "claude-sonnet-4-6",
)


def estimate_llm_cost(input_content: str, output_content: str) -> float:
    """根据输入与输出内容估算一次 LLM API 调用的成本。

    成本估算基于 OpenAI 的定价，其他模型可能不同。

    Args:
        input_content: 发给 LLM 的输入文本。
        output_content: LLM 返回的输出文本。

    Returns:
        估算的美元成本。
    """
    encoding = tiktoken.get_encoding(ENCODING_MODEL)
    input_tokens = encoding.encode(input_content)
    output_tokens = encoding.encode(output_content)
    input_costs = len(input_tokens) * INPUT_COST_PER_TOKEN
    output_costs = len(output_tokens) * OUTPUT_COST_PER_TOKEN
    return input_costs + output_costs


def _mapping_to_dict(value: Mapping[str, Any] | Any | None) -> dict[str, Any]:
    if value is None:
        return {}
    if isinstance(value, Mapping):
        return dict(value)
    if hasattr(value, "model_dump"):
        return dict(value.model_dump())
    return {}


def _resolve_anthropic_model_name(
    model: str | None,
    response_metadata: Mapping[str, Any] | None = None,
) -> str:
    metadata = _mapping_to_dict(response_metadata)
    return str(
        metadata.get("model")
        or metadata.get("model_name")
        or model
        or ""
    ).lower()


def _extract_anthropic_usage(
    response_metadata: Mapping[str, Any] | None = None,
    usage_metadata: Mapping[str, Any] | Any | None = None,
) -> dict[str, int] | None:
    metadata = _mapping_to_dict(response_metadata)
    usage = _mapping_to_dict(metadata.get("usage"))

    if usage:
        input_tokens = usage.get("input_tokens")
        output_tokens = usage.get("output_tokens")
        if input_tokens is not None and output_tokens is not None:
            return {
                "input_tokens": int(input_tokens),
                "output_tokens": int(output_tokens),
            }

    usage = _mapping_to_dict(usage_metadata)
    input_tokens = usage.get("input_tokens")
    output_tokens = usage.get("output_tokens")
    if input_tokens is None or output_tokens is None:
        return None

    return {
        "input_tokens": int(input_tokens),
        "output_tokens": int(output_tokens),
    }


def _get_anthropic_pricing(model_name: str) -> tuple[float, float] | None:
    normalized_model_name = model_name.lower()
    for patterns, input_price_per_mtok, output_price_per_mtok in ANTHROPIC_MODEL_PRICING:
        if any(pattern in normalized_model_name for pattern in patterns):
            return input_price_per_mtok, output_price_per_mtok
    return None


def _get_anthropic_pricing_multiplier(
    model_name: str,
    request_options: Mapping[str, Any] | None = None,
) -> float:
    if not request_options:
        return 1.0

    inference_geo = str(request_options.get("inference_geo", "")).lower()
    if inference_geo != "us":
        return 1.0

    if any(pattern in model_name for pattern in ANTHROPIC_US_INFERENCE_GEO_MODELS):
        return 1.1

    return 1.0


def calculate_anthropic_cost(
    model: str | None,
    response_metadata: Mapping[str, Any] | None = None,
    usage_metadata: Mapping[str, Any] | Any | None = None,
    request_options: Mapping[str, Any] | None = None,
) -> float | None:
    usage = _extract_anthropic_usage(response_metadata=response_metadata, usage_metadata=usage_metadata)
    if not usage:
        return None

    model_name = _resolve_anthropic_model_name(model=model, response_metadata=response_metadata)
    pricing = _get_anthropic_pricing(model_name)
    if pricing is None:
        logger.warning(
            "缺少模型 '%s' 的 Anthropic 价格规则；回退到 token 估算器。",
            model_name or model,
        )
        return None

    input_price_per_mtok, output_price_per_mtok = pricing
    multiplier = _get_anthropic_pricing_multiplier(model_name, request_options=request_options)
    input_cost = usage["input_tokens"] * input_price_per_mtok / 1_000_000
    output_cost = usage["output_tokens"] * output_price_per_mtok / 1_000_000
    return (input_cost + output_cost) * multiplier


def _extract_usage_tokens(
    usage_metadata: Mapping[str, Any] | Any | None,
) -> tuple[int, int] | None:
    usage = _mapping_to_dict(usage_metadata)
    input_tokens = usage.get("input_tokens")
    output_tokens = usage.get("output_tokens")
    if input_tokens is None or output_tokens is None:
        return None
    return int(input_tokens), int(output_tokens)


def _get_openai_pricing(model: str | None) -> tuple[float, float] | None:
    normalized = (model or "").lower()
    for patterns, input_price_per_mtok, output_price_per_mtok in OPENAI_MODEL_PRICING:
        if any(pattern in normalized for pattern in patterns):
            return input_price_per_mtok, output_price_per_mtok
    return None


"""
计算一次 LLM 调用的美元成本：优先使用提供商回报的真实 token 用量，
只有拿不到 usage 时才用 tiktoken 对输入/输出文本估算。
Anthropic 走单独的价格表，并按 inference_geo=us 对指定模型乘 1.1；
其他提供商命中 OPENAI_MODEL_PRICING 时按百万 token 单价计费，未命中则回退默认单价。
create_chat_completion 会在每次成功后调用它算出金额，再通过 cost_callback 记账；
传入的 metadata 会直接决定账本数字。
"""
def calculate_llm_cost(
    llm_provider: str | None,
    model: str | None,
    input_content: str,
    output_content: str,
    response_metadata: Mapping[str, Any] | None = None,
    usage_metadata: Mapping[str, Any] | Any | None = None,
    request_options: Mapping[str, Any] | None = None,
) -> float:
    if llm_provider == "anthropic":
        anthropic_cost = calculate_anthropic_cost(
            model=model,
            response_metadata=response_metadata,
            usage_metadata=usage_metadata,
            request_options=request_options,
        )
        if anthropic_cost is not None:
            return anthropic_cost

    # 优先使用 API 返回的 token 用量，而不是对序列化后的消息字典做 tiktoken 估算；
    # 后者会高估输入，并且完全漏算推理 token。
    usage_tokens = _extract_usage_tokens(usage_metadata)
    if usage_tokens is not None:
        input_tokens, output_tokens = usage_tokens
        pricing = _get_openai_pricing(model)
        if pricing is not None:
            input_price_per_mtok, output_price_per_mtok = pricing
            return (
                input_tokens * input_price_per_mtok
                + output_tokens * output_price_per_mtok
            ) / 1_000_000
        return (
            input_tokens * INPUT_COST_PER_TOKEN
            + output_tokens * OUTPUT_COST_PER_TOKEN
        )

    return estimate_llm_cost(input_content, output_content)


def estimate_embedding_cost(model: str, docs: list) -> float:
    """估算文档嵌入的成本。

    Args:
        model: 嵌入模型名称。
        docs: 待嵌入的文档列表。

    Returns:
        估算的美元嵌入成本。
    """
    try:
        encoding = tiktoken.encoding_for_model(model)
    except KeyError:
        # tiktoken 只认识 OpenAI 的模型名。非 OpenAI 的嵌入提供商
        # （Ollama、Cohere、Nomic、HuggingFace 等）会在这里抛 KeyError，
        # 否则会中断研究过程中的成本统计。这里回退到默认的 OpenAI 编码，
        # 做一次尽力而为的 token 估算。
        encoding = tiktoken.get_encoding(ENCODING_MODEL)
    total_tokens = sum(len(encoding.encode(str(doc))) for doc in docs)
    return total_tokens * EMBEDDING_COST

