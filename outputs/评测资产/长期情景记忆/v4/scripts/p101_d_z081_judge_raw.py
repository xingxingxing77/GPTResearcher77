# -*- coding: utf-8 -*-
"""Z081 根因终验：抓判定提示词原文 + 重放原始 ARK 调用看内容块/停止原因/用量。

两阶段：
1) 真实召回 Z081（时限放大），包装判定调用把提示词存盘（调用本身仍会失败，
   提示词在发出前已捕获）；
2) 用同样请求体重放一次 ARK /v1/messages，打印 content 块类型、stop_reason、
   usage——验证"思考型模型把输出额度花在思考、正文为空"。
"""
import asyncio
import io
import json
import os
import re
import sys
import time
from pathlib import Path
from types import SimpleNamespace

sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding="utf-8", line_buffering=True)
os.environ["NO_PROXY"] = "localhost,127.0.0.1,::1"
ROOT = Path(r"E:\GPT Researcher")
sys.path.insert(0, str(ROOT))

import httpx

import gpt_researcher.memory.episodic_memory as epi
from gpt_researcher.memory.episodic_memory import EpisodicMemoryManager
from gpt_researcher.memory.gate_llm import make_anthropic_gate_call
from gpt_researcher.memory.qdrant_store import QdrantEpisodicStore
from gpt_researcher.memory.rerank_client import RerankClient

epi.LLM_GATE_TIMEOUT_SECONDS = 600
epi.RECALL_DEADLINE_SECONDS = 900

W = ROOT / "outputs/评测资产/长期情景记忆/v4/frozen/work"
OUT = W / "normal_year20_z081_judge_raw.json"
PROMPT_FILE = W / "normal_year20_z081_judge_prompt.json"
COLL = "gptr_memory_eval_v4_expanded2"

v8 = json.loads((W / "frozen_set_v8.json").read_text(encoding="utf-8"))["queries"]
Z081 = next(q["q"] for q in v8 if q["id"] == "Z081")

for line in (ROOT / ".env").read_text(encoding="utf-8").splitlines():
    m = re.match(r"^(ARK_[A-Z_]+)=(.*)$", line.strip())
    if m:
        os.environ.setdefault(m.group(1), m.group(2).strip())

GATE_CFG = SimpleNamespace(fast_llm_model="glm-5.3-flash", fast_llm_provider="ark-anthropic", llm_kwargs={})
base_call = make_anthropic_gate_call(model="glm-5.3-flash", timeout_seconds=600.0)
captured: list[dict] = []


class OllamaEmbeddings:
    def embed_query(self, text):
        with httpx.Client(trust_env=False, timeout=60.0) as c:
            r = c.post("http://127.0.0.1:11434/api/embed", json={"model": "bge-m3-cpu", "input": text})
            r.raise_for_status()
            return r.json()["embeddings"][0]


async def phase1_capture_prompt():
    """真实召回 Z081，把第一次判定调用的请求体存盘。"""
    async def capture_call(**kwargs):
        if not captured:
            messages = kwargs.get("messages") or []
            captured.append({
                "system": next((m["content"] for m in messages if m.get("role") == "system"), ""),
                "user": next((m["content"] for m in reversed(messages) if m.get("role") == "user"), ""),
                "model": kwargs.get("model"),
                "max_tokens": kwargs.get("max_tokens"),
            })
            print("prompt captured", flush=True)
        return await base_call(**kwargs)

    manager = EpisodicMemoryManager(
        store=QdrantEpisodicStore(collection_name=COLL, url="http://127.0.0.1:6333", vector_size=1024),
        embeddings=OllamaEmbeddings(), scope="mem-v3", embedding_model="ollama:bge-m3",
        rerank=RerankClient(base_url="http://127.0.0.1:8081"), rerank_min_score=2.8,
        year_gate=True, llm_gate=True, llm_gate_call=capture_call, gate_cfg=GATE_CFG,
        top_k=3, token_budget=2000, selector_enabled=False,
        partial_fallback=False, judge_fail_closed=True,
        multifact_coverage=True, combination_check=True, freeze_usage=True,
    )
    t0 = time.perf_counter()
    try:
        rec = await manager.recall(Z081)
        delivered = [str(x)[:8] for x in (rec.memory_ids or [])]
    except Exception as exc:
        delivered = []
        print("recall exception:", type(exc).__name__, flush=True)
    print(f"phase1 done {round(time.perf_counter()-t0,1)}s delivered={len(delivered)}", flush=True)
    assert captured, "判定调用未被捕获（池为空？）"
    PROMPT_FILE.write_text(json.dumps({"query": Z081, **captured[0]}, ensure_ascii=False, indent=1),
                           encoding="utf-8")


async def phase2_raw_replay():
    """重放捕获的请求体，看原始响应结构。"""
    cap = json.loads(PROMPT_FILE.read_text(encoding="utf-8"))
    key = os.environ["ARK_API_KEY"]
    base = os.environ.get("ARK_BASE_URL", "https://ark.cn-beijing.volces.com/api/coding/v3").rstrip("/")
    body = {
        "model": "glm-5.3-flash",
        "max_tokens": max(int(cap["max_tokens"]) * 4, 8192),
        "temperature": 0.0,
        "messages": [{"role": "user", "content": cap["user"]}],
    }
    if cap["system"]:
        body["system"] = cap["system"]
    t0 = time.perf_counter()
    async with httpx.AsyncClient(timeout=600.0, trust_env=False) as client:
        r = await client.post(f"{base}/v1/messages",
                              headers={"x-api-key": key, "anthropic-version": "2023-06-01"},
                              json=body)
    dt = round(time.perf_counter() - t0, 1)
    data = r.json()
    blocks = data.get("content") or []
    summary = {
        "http_status": r.status_code,
        "seconds": dt,
        "stop_reason": data.get("stop_reason"),
        "usage": data.get("usage"),
        "block_types": [b.get("type") for b in blocks],
        "thinking_chars": sum(len(b.get("thinking") or "") for b in blocks if isinstance(b, dict)),
        "text_chars": sum(len(b.get("text") or "") for b in blocks if isinstance(b, dict)),
        "text_head": next((b.get("text", "")[:200] for b in blocks if isinstance(b, dict) and b.get("text")), ""),
    }
    OUT.write_text(json.dumps({"query": Z081, "raw": summary}, ensure_ascii=False, indent=1),
                   encoding="utf-8")
    print("RAW", json.dumps(summary, ensure_ascii=False)[:600], flush=True)


asyncio.run(phase1_capture_prompt())
asyncio.run(phase2_raw_replay())
