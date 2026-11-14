# -*- coding: utf-8 -*-
"""bge-reranker-v2-m3 本地重排服务（plan/17 §5.2 契约）。

- GET /healthz：权重与分词器加载完成且预热成功才返回 200；失败返回 503 与原因。
- POST /rerank：{query, candidates:[{id,text}]}（最多 20 条）→ 同组编号 + 有限原始分数 + 模型修订标识。
- 查询最多 256 个模型词元；配对最多 1024 词元，超长时优先保留查询、截断候选文本。
- 单工作进程、模型常驻、无梯度推理；禁止联网下载；不在日志输出完整摘要。
"""

from __future__ import annotations

import asyncio
import hashlib
import logging
import math
import os
from contextlib import asynccontextmanager
from pathlib import Path

import torch
from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field
from transformers import AutoModelForSequenceClassification, AutoTokenizer

MODEL_DIR = Path(os.getenv("RERANK_MODEL_DIR", "/models/bge-reranker-v2-m3"))
MAX_CANDIDATES = 20
QUERY_MAX_TOKENS = 256
PAIR_MAX_TOKENS = 1024
TEXT_CHAR_LIMIT = 20_000
BODY_LIMIT_BYTES = 2_000_000

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s %(levelname)s %(name)s %(message)s",
)
logger = logging.getLogger("reranker")

_state: dict[str, object] = {
    "ready": False,
    "model_revision": "",
    "error": "",
}
_tokenizer = None
_model = None
_infer_lock = asyncio.Lock()


def _load_model_sync() -> None:
    """加载本地权重并预热；失败登记原因，健康端点转 503。"""
    global _tokenizer, _model
    try:
        _tokenizer = AutoTokenizer.from_pretrained(str(MODEL_DIR))
        _model = AutoModelForSequenceClassification.from_pretrained(str(MODEL_DIR))
        _model.eval()
        config_hash = hashlib.sha256(
            (MODEL_DIR / "config.json").read_bytes()
        ).hexdigest()[:12]
        _state["model_revision"] = f"bge-reranker-v2-m3@{config_hash}"
        # 预热：跑一对最短样本，触发惰性内核
        _score_pairs("预热", ["预热文本"])
        _state["ready"] = True
        logger.info("模型加载完成 revision=%s", _state["model_revision"])
    except Exception as exc:  # noqa: BLE001 —— 失败必须可见而非退出
        _state["error"] = f"{type(exc).__name__}: {exc}"
        logger.exception("模型加载失败")


@asynccontextmanager
async def _lifespan(_app: FastAPI):
    await asyncio.to_thread(_load_model_sync)
    yield


app = FastAPI(lifespan=_lifespan)


@app.middleware("http")
async def _limit_body(request: Request, call_next):
    length = request.headers.get("content-length")
    if length and int(length) > BODY_LIMIT_BYTES:
        return JSONResponse(status_code=413, content={"error": "payload_too_large"})
    return await call_next(request)


class Candidate(BaseModel):
    id: str = Field(min_length=1)
    text: str = Field(min_length=1, max_length=TEXT_CHAR_LIMIT)


class RerankRequest(BaseModel):
    query: str = Field(min_length=1, max_length=TEXT_CHAR_LIMIT)
    candidates: list[Candidate]


def _encode_pair(query: str, text: str) -> list[int]:
    """构造 [CLS] query [SEP] text [SEP]；查询优先保留，超长截断候选文本。"""
    query_ids = _tokenizer.encode(query, add_special_tokens=False)[:QUERY_MAX_TOKENS]
    special_slots = 3  # CLS + 两个 SEP
    text_budget = max(PAIR_MAX_TOKENS - len(query_ids) - special_slots, 0)
    text_ids = _tokenizer.encode(text, add_special_tokens=False)[:text_budget]
    return [
        _tokenizer.cls_token_id,
        *query_ids,
        _tokenizer.sep_token_id,
        *text_ids,
        _tokenizer.sep_token_id,
    ]


def _score_pairs(query: str, texts: list[str]) -> list[float]:
    encoded = [_encode_pair(query, text) for text in texts]
    max_len = max(len(item) for item in encoded)
    pad_id = _tokenizer.pad_token_id
    input_ids = torch.tensor(
        [item + [pad_id] * (max_len - len(item)) for item in encoded]
    )
    attention_mask = torch.tensor(
        [[1] * len(item) + [0] * (max_len - len(item)) for item in encoded]
    )
    with torch.no_grad():
        logits = _model(input_ids=input_ids, attention_mask=attention_mask).logits
    return [float(value) for value in logits.view(-1).tolist()]


@app.get("/healthz")
async def healthz():
    if _state["ready"]:
        return {
            "status": "ok",
            "model_revision": _state["model_revision"],
        }
    return JSONResponse(
        status_code=503,
        content={
            "status": "loading" if not _state["error"] else "error",
            "error": _state["error"],
        },
    )


@app.post("/rerank")
async def rerank(request: RerankRequest):
    if not _state["ready"]:
        return JSONResponse(
            status_code=503,
            content={"error": "model_not_ready", "detail": _state["error"]},
        )
    if not 1 <= len(request.candidates) <= MAX_CANDIDATES:
        return JSONResponse(
            status_code=400,
            content={"error": "candidate_count_out_of_range", "max": MAX_CANDIDATES},
        )
    candidate_ids = [item.id for item in request.candidates]
    if len(set(candidate_ids)) != len(candidate_ids):
        return JSONResponse(status_code=400, content={"error": "duplicate_ids"})

    async with _infer_lock:  # 单实例单并发；排队有界由客户端超时控制
        scores = await asyncio.to_thread(
            _score_pairs,
            request.query,
            [item.text for item in request.candidates],
        )

    if not all(math.isfinite(value) for value in scores):
        logger.error("重排出现非有限分数，拒绝本次响应（%d 条）", len(scores))
        return JSONResponse(status_code=500, content={"error": "non_finite_score"})

    logger.info(
        "rerank ok query_len=%d candidates=%d", len(request.query), len(scores)
    )
    return {
        "model_revision": _state["model_revision"],
        "scores": [
            {"id": candidate_id, "score": score}
            for candidate_id, score in zip(candidate_ids, scores)
        ],
    }
