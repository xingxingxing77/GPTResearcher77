# -*- coding: utf-8 -*-
"""记忆门控判定模型客户端（Anthropic 协议 / OpenAI 兼容 OpenCode Go）。

供 EpisodicMemoryManager 的 LLM 可答性判定使用。2026-12-25 起默认走当前
在用的 OpenCode Go 订阅（OPENCODE_BASE_URL / OPENCODE_API_KEY /
OPENCODE_MODEL，OpenAI 兼容接口，需带 x-opencode-session 头）；保留
ARK Anthropic 协议客户端作回滚与历史对照。key 从环境变量读取，不写进代码与日志。
"""

from __future__ import annotations

import asyncio
import os
from typing import Any, Awaitable, Callable

import httpx

__all__ = ["make_anthropic_gate_call", "make_opencode_gate_call", "build_memory_gate_call"]


def _extract_text(payload: dict[str, Any]) -> str:
    """从 Anthropic 或 OpenAI 兼容响应里取正文。"""
    content = payload.get("content")
    if isinstance(content, list):
        return "".join(
            block.get("text", "")
            for block in content
            if isinstance(block, dict) and block.get("type") == "text"
        )
    choices = payload.get("choices")
    if isinstance(choices, list) and choices:
        message = choices[0].get("message") or {}
        return str(message.get("content") or "")
    return ""


def _usage_tokens(payload: dict[str, Any]) -> float:
    usage = payload.get("usage") or {}
    if not isinstance(usage, dict):
        return 0.0
    return float(
        usage.get("input_tokens", usage.get("prompt_tokens", 0)) or 0
    ) + float(
        usage.get("output_tokens", usage.get("completion_tokens", 0)) or 0
    )


def make_opencode_gate_call(
    *,
    api_base: str | None = None,
    api_key_env: str = "OPENCODE_API_KEY",
    model: str | None = None,
    timeout_seconds: float = 300.0,
) -> Callable[..., Awaitable[str]]:
    """OpenAI 兼容 OpenCode Go 判定客户端（2026-12-25 起产品默认判定后端）。

    环境变量：OPENCODE_API_KEY（必须）、OPENCODE_BASE_URL、OPENCODE_MODEL。
    请求必须带 x-opencode-session 头（缺失会被网关 400 MissingSessionID）。
    输出额度按思考模型口径抬到 65536；空文本与 max_tokens 截断各重试一次。
    """

    bound_model = model

    async def gate_call(
        *,
        messages: list[dict[str, str]],
        model: str | None = None,
        llm_provider: str | None = None,
        temperature: float = 0.0,
        max_tokens: int = 512,
        llm_kwargs: dict[str, Any] | None = None,
        cost_callback: Callable[[float], None] | None = None,
        **_extra: Any,
    ) -> str:
        key = os.environ.get(api_key_env, "")
        if not key:
            raise RuntimeError(f"缺少环境变量 {api_key_env}，云端判定不可用")
        base = (api_base or os.environ.get("OPENCODE_BASE_URL", "")).rstrip("/")
        if not base:
            raise RuntimeError("缺少 OPENCODE_BASE_URL，云端判定不可用")
        target_model = (
            bound_model
            or os.environ.get("OPENCODE_MODEL", "")
            or model
            or "deepseek-v4.1-flash"
        )
        chat = [
            {"role": m.get("role", "user"), "content": str(m.get("content", ""))}
            for m in (messages or [])
            if isinstance(m, dict)
        ]
        quota = max(int(max_tokens or 0) * 4, 65536)
        headers = {
            "Authorization": f"Bearer {key}",
            "Content-Type": "application/json",
            "x-opencode-session": "gpt-researcher-memory-gate",
            "User-Agent": "gpt-researcher/memory-gate",
        }
        network_retried = False
        empty_retried = False
        response: httpx.Response | None = None
        text = ""
        for _attempt in range(3):
            body = {
                "model": target_model,
                "messages": chat,
                "temperature": temperature,
                "max_tokens": quota,
            }
            try:
                async with httpx.AsyncClient(
                    timeout=timeout_seconds, trust_env=False
                ) as client:
                    response = await client.post(
                        f"{base}/chat/completions", headers=headers, json=body
                    )
            except httpx.HTTPError:
                if network_retried:
                    raise
                network_retried = True
                await asyncio.sleep(3)
                continue
            if response.status_code in (429, 500, 502, 503, 504) and not network_retried:
                network_retried = True
                await asyncio.sleep(3)
                continue
            if response.status_code == 200:
                data = response.json()
                text = _extract_text(data)
                if cost_callback is not None:
                    tokens = _usage_tokens(data)
                    if tokens:
                        cost_callback(tokens)
                finish = ""
                choices = data.get("choices") if isinstance(data, dict) else None
                if isinstance(choices, list) and choices:
                    finish = str(choices[0].get("finish_reason") or "")
                if (not text.strip() or finish == "length") and not empty_retried:
                    empty_retried = True
                    quota = min(quota * 2, 131072)
                    await asyncio.sleep(1)
                    continue
            break
        if response is None or response.status_code != 200:
            status = getattr(response, "status_code", "network_error")
            raise RuntimeError(f"云端判定返回 {status}")
        if not text.strip():
            raise RuntimeError("云端判定返回空文本")
        return text

    return gate_call


def build_memory_gate_call(cfg: Any) -> Callable[..., Awaitable[str]] | None:
    """按配置构造判定客户端；默认（opencode）走 OpenCode Go。

    - provider 为 "ark-anthropic"：旧 ARK Anthropic 客户端（历史回滚用）；
    - 其余（默认 "opencode"，或空）：OpenCode Go 客户端；
    - provider 为 "local" 或 "none"：不接云端判定（回退默认调用）。
    """
    provider = str(getattr(cfg, "memory_llm_gate_provider", "") or "").strip().lower()
    model = getattr(cfg, "memory_llm_gate_model", None) or None
    if provider == "ark-anthropic":
        return make_anthropic_gate_call(model=model)
    if provider in ("local", "none", "off", "disabled"):
        return None
    return make_opencode_gate_call(model=model)


def make_anthropic_gate_call(
    *,
    api_base: str | None = None,
    api_key_env: str = "ARK_API_KEY",
    model: str | None = None,
    timeout_seconds: float = 300.0,
) -> Callable[..., Awaitable[str]]:
    """构造与 _llm_answerability_judge 的 llm_call 签名兼容的异步调用。

    环境变量：ARK_API_KEY（必须）、ARK_BASE_URL、ARK_GATE_MODEL。
    返回空文本时抛异常，由调用方 fail-open 处理。
    """

    # 判定模型在构造时绑定（agent.py 传 MEMORY_LLM_GATE_MODEL）。
    # 2026-11-14 产品冒烟发现：判定调用方（_llm_answerability_judge）会把
    # cfg.fast_llm_model 作为 model 传进来（.env 下是本地 qwen 名 → ARK 404 →
    # 每次都失败放行；默认配置下是 gpt-5.4-mini → 判定口径与评测验证的
    # glm-5.3-flash 不一致）。判定层必须固定在评测验证过的模型上。
    bound_model = model

    async def gate_call(
        *,
        messages: list[dict[str, str]],
        model: str | None = None,
        llm_provider: str | None = None,
        temperature: float = 0.0,
        max_tokens: int = 512,
        llm_kwargs: dict[str, Any] | None = None,
        cost_callback: Callable[[float], None] | None = None,
        **_extra: Any,
    ) -> str:
        key = os.environ.get(api_key_env, "")
        if not key:
            raise RuntimeError(f"缺少环境变量 {api_key_env}，云端判定不可用")
        base = (api_base or os.environ.get("ARK_BASE_URL", "")).rstrip("/")
        target_model = (
            bound_model
            or model
            or os.environ.get("ARK_GATE_MODEL", "")
            or "glm-5.3-flash"
        )
        system = ""
        chat = []
        for message in messages:
            if message.get("role") == "system":
                system = str(message.get("content", ""))
            else:
                chat.append({"role": message["role"], "content": message.get("content", "")})
        body: dict[str, Any] = {
            "model": target_model,
            # 思考型模型（GLM-5.3-flash）的思考与回答共享输出额度：8 条批量判定
            # 给 1024 会被思考占满截断→解析失败→失败放行（D6 阶段 I 教训，
            # 2026-11-08 全量复测以 8192 实测 0 失败）。2026-11-23 报告 69/plan 41：
            # 复合题长思考可打满 8192（stop_reason=max_tokens→正文空），下限提至
            # 16384；空文本时再重试一次并把额度翻倍（封顶 32768）。
            "max_tokens": max(int(max_tokens) * 4, 16384),
            "temperature": temperature,
            "messages": chat,
        }
        if system:
            body["system"] = system
        # 两种重试各限一次：网络异常/429/5xx；空文本或 stop_reason=max_tokens（额度翻倍）。
        # 内层超时须大于 episodic 外层判定时限（150 秒），否则内层先掐断外层形同虚设。
        quota = max(int(max_tokens) * 4, 16384)
        network_retried = False
        empty_retried = False
        response: httpx.Response | None = None
        data: dict[str, Any] | None = None
        text = ""
        for _attempt in range(3):
            body["max_tokens"] = quota
            try:
                async with httpx.AsyncClient(timeout=timeout_seconds) as client:
                    response = await client.post(
                        f"{base}/v1/messages",
                        headers={"x-api-key": key, "anthropic-version": "2023-06-01"},
                        json=body,
                    )
            except httpx.HTTPError:
                if network_retried:
                    raise
                network_retried = True
                await asyncio.sleep(3)
                continue
            if response.status_code in (429, 500, 502, 503, 529) and not network_retried:
                network_retried = True
                await asyncio.sleep(3)
                continue
            if response.status_code == 200:
                data = response.json()
                text = "".join(
                    block.get("text", "")
                    for block in data.get("content", [])
                    if isinstance(block, dict) and block.get("type") == "text"
                )
                if cost_callback is not None:
                    usage = data.get("usage") or {}
                    tokens = float(usage.get("input_tokens", 0) + usage.get("output_tokens", 0))
                    if tokens:
                        cost_callback(tokens)
                if (not text.strip() or data.get("stop_reason") == "max_tokens") and not empty_retried:
                    empty_retried = True
                    quota = min(quota * 2, 32768)
                    await asyncio.sleep(1)
                    continue
            break
        if response is None or response.status_code != 200:
            status = getattr(response, "status_code", "network_error")
            raise RuntimeError(f"云端判定返回 {status}")
        if not text.strip():
            raise RuntimeError("云端判定返回空文本")
        return text

    return gate_call
