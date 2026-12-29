# -*- coding: utf-8 -*-

from __future__ import annotations

import asyncio
import math
from dataclasses import dataclass

import httpx

__all__ = ["RERANK_TIMEOUT_SECONDS", "RERANK_MAX_CANDIDATES", "RerankClient", "RerankInvalidError"]

RERANK_TIMEOUT_SECONDS = 60.0
RERANK_MAX_CANDIDATES = 20
RERANK_MAX_INFLIGHT = 4


class RerankInvalidError(RuntimeError):
    pass


@dataclass
class RerankOutcome:
    scores: dict[str, float]
    model_revision: str


class RerankClient:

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
        try:
            async with httpx.AsyncClient(timeout=5.0) as client:
                response = await client.get(f"{self._base_url}/healthz")
            return response.status_code == 200
        except Exception:
            return False
