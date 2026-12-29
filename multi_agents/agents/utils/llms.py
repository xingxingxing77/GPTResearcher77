
from __future__ import annotations

from typing import Any

from gpt_researcher.config.config import Config
from gpt_researcher.tools.model_gateway import (
    ModelGateway,
    ModelOutcome,
    ModelTier,
)

_GATEWAY: ModelGateway | None = None


def _gateway() -> ModelGateway:
    global _GATEWAY
    if _GATEWAY is None:
        _GATEWAY = ModelGateway(
            Config(), events=None, cost_callback=lambda cost: None
        )
    return _GATEWAY


def reset_gateway_for_tests() -> None:
    global _GATEWAY
    _GATEWAY = None


async def call_model(
    prompt: list,
    model: str | None = None,
    response_format: str | None = None,
    *,
    purpose: str = "ma.model",
) -> ModelOutcome:
    gateway = _gateway()
    cfg = getattr(gateway, "cfg", None) or Config()
    max_tokens = int(getattr(cfg, "smart_token_limit", 0) or 0) or 65536
    kwargs: dict[str, Any] = {
        "purpose": purpose,
        "model": model,
        "temperature": 0,
        "max_tokens": max_tokens,
        "llm_provider": getattr(cfg, "smart_llm_provider", None),
        "llm_kwargs": getattr(cfg, "llm_kwargs", None),
    }
    if response_format == "json":
        return await gateway.json(ModelTier.SMART, prompt, **kwargs)
    return await gateway.text(ModelTier.SMART, prompt, **kwargs)
