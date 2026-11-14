# -*- coding: utf-8 -*-
"""bge-reranker-v2-m3 重排客户端（plan/17 §5.2 客户端契约）。

- 输入：查询 + 最多 20 个带唯一编号的记忆文本；
- 输出：同一组编号 + 有限原始分数 + 模型修订标识；
- 编号缺失、重复、越界或分数非有限 → 整个响应视为无效（RerankInvalidError）；
- 请求 20 秒超时；有界排队（信号量），饱和即失败；
- 失败由调用方降级为空记忆，不抛穿研究流程。
"""

from __future__ import annotations

import asyncio
import math
from dataclasses import dataclass

import httpx

__all__ = ["RERANK_TIMEOUT_SECONDS", "RERANK_MAX_CANDIDATES", "RerankClient", "RerankInvalidError"]

# 重排客户端超时：20 秒是单记忆时代定的；20 条候选 × 800 字在 CPU 重排上尾部可超 20 秒
# （评测管线用 60 秒，2026-11-15 产品对账实测对齐）。
RERANK_TIMEOUT_SECONDS = 60.0
RERANK_MAX_CANDIDATES = 20
# 客户端有界排队：并发请求超过该数立即失败（调用方按重排失败处理）
RERANK_MAX_INFLIGHT = 4


class RerankInvalidError(RuntimeError):
    """重排响应无效（编号错位/重复/缺失或分数非有限）。"""


@dataclass
class RerankOutcome:
    scores: dict[str, float]
    model_revision: str


class RerankClient:
    """HTTP 重排客户端；单实例共享一个信号量做有界排队。"""

    def __init__(
        self,
        *,
        base_url: str = "http://127.0.0.1:8081",
        timeout_seconds: float = RERANK_TIMEOUT_SECONDS,
        max_candidates: int = RERANK_MAX_CANDIDATES,
        max_inflight: int = RERANK_MAX_INFLIGHT,
        transport: httpx.BaseTransport | None = None,
    ) -> None:
        self._base_url = base_url.rstrip("/")
        self._timeout = timeout_seconds
        self._max_candidates = max_candidates
        self._transport = transport
        self._inflight = asyncio.Semaphore(max_inflight)

    async def rerank(self, query: str, candidates: list[tuple[str, str]]) -> RerankOutcome:
        """调用 /rerank；响应校验失败或超时抛异常，由调用方降级。"""
        if not candidates:
            raise RerankInvalidError("候选为空")
        if len(candidates) > self._max_candidates:
            raise RerankInvalidError(
                f"候选数 {len(candidates)} 超过上限 {self._max_candidates}"
            )
        ids = [memory_id for memory_id, _ in candidates]
        if len(set(ids)) != len(ids):
            raise RerankInvalidError("候选编号重复")
        if not str(query or "").strip():
            raise RerankInvalidError("查询为空")

        payload = {
            "query": query,
            "candidates": [{"id": memory_id, "text": text} for memory_id, text in candidates],
        }
        async with self._inflight:
            async with httpx.AsyncClient(
                timeout=self._timeout, transport=self._transport
            ) as client:
                response = await client.post(f"{self._base_url}/rerank", json=payload)
        if response.status_code != 200:
            raise RerankInvalidError(
                f"重排服务返回 {response.status_code}: {response.text[:200]}"
            )
        data = response.json()

        returned = data.get("scores") or []
        score_map: dict[str, float] = {}
        for row in returned:
            memory_id = row.get("id")
            score = row.get("score")
            if not isinstance(memory_id, str) or not isinstance(score, (int, float)):
                raise RerankInvalidError("响应行缺少编号或分数")
            if memory_id in score_map:
                raise RerankInvalidError(f"响应编号重复：{memory_id}")
            if not math.isfinite(float(score)):
                raise RerankInvalidError(f"响应分数非有限：{memory_id}")
            score_map[memory_id] = float(score)

        if set(score_map) != set(ids):
            missing = sorted(set(ids) - set(score_map))
            extra = sorted(set(score_map) - set(ids))
            raise RerankInvalidError(
                f"响应编号错位 missing={missing[:5]} extra={extra[:5]}"
            )
        revision = str(data.get("model_revision") or "")
        if not revision:
            raise RerankInvalidError("响应缺少模型修订标识")
        return RerankOutcome(scores=score_map, model_revision=revision)

    async def healthz(self) -> bool:
        """重排服务健康探测（可选使用）。"""
        try:
            async with httpx.AsyncClient(timeout=5.0) as client:
                response = await client.get(f"{self._base_url}/healthz")
            return response.status_code == 200
        except Exception:
            return False
