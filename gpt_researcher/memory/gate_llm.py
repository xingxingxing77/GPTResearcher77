# -*- coding: utf-8 -*-
"""记忆门控判定模型客户端（云端，Anthropic 协议）。

供 EpisodicMemoryManager 的 LLM 可答性判定使用：与 Ark（火山方舟）等
Anthropic 协议兼容端点通信，key 从环境变量读取，不写进代码与日志。
"""

from __future__ import annotations

import asyncio
import os
from typing import Any, Awaitable, Callable

import httpx

__all__ = ["make_anthropic_gate_call"]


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
