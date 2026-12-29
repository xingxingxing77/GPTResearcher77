# -*- coding: utf-8 -*-

from __future__ import annotations

import asyncio
import os
from typing import Any, Awaitable, Callable

import httpx

__all__ = ["make_anthropic_gate_call", "make_opencode_gate_call", "build_memory_gate_call"]


def _extract_text(payload: dict[str, Any]) -> str:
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
            "max_tokens": max(int(max_tokens) * 4, 16384),
            "temperature": temperature,
            "messages": chat,
        }
        if system:
            body["system"] = system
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
