# -*- coding: utf-8 -*-
"""Z081 判定超时根因诊断：放大时限后实测判定调用真实耗时。

假设（报告 66）：Z081 的判定调用让思考型模型（GLM-5.3-flash）思考超过
90 秒上限。做法：把 LLM_GATE_TIMEOUT_SECONDS / RECALL_DEADLINE_SECONDS
临时放大（只影响本进程），gate 客户端超时也放大到 600 秒，给判定调用
套计时器，对比：
  A. Z081（3/3 撞超时的查询）
  B. Z090（同候选规模的快查询）
两条都用 expanded2 真实召回管线（llm_gate 开、判定池 12、产品默认），
只多给时间不改语义。输出每个判定/覆盖调用的耗时与 token 用量。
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

# 放大时限（只影响本进程；不改仓库代码）
epi.LLM_GATE_TIMEOUT_SECONDS = 600
epi.RECALL_DEADLINE_SECONDS = 900

W = ROOT / "outputs/评测资产/长期情景记忆/v4/frozen/work"
OUT = W / "normal_year20_z081_gate_timing.json"
COLL = "gptr_memory_eval_v4_expanded2"

v8 = json.loads((W / "frozen_set_v8.json").read_text(encoding="utf-8"))["queries"]
QUERIES = {q["id"]: q["q"] for q in v8 if q["id"] in ("Z081", "Z090")}

for line in (ROOT / ".env").read_text(encoding="utf-8").splitlines():
    m = re.match(r"^(ARK_[A-Z_]+)=(.*)$", line.strip())
    if m:
        os.environ.setdefault(m.group(1), m.group(2).strip())

GATE_CFG = SimpleNamespace(fast_llm_model="glm-5.3-flash", fast_llm_provider="ark-anthropic", llm_kwargs={})
base_call = make_anthropic_gate_call(model="glm-5.3-flash", timeout_seconds=600.0)


class OllamaEmbeddings:
    def embed_query(self, text):
        with httpx.Client(trust_env=False, timeout=60.0) as c:
            r = c.post("http://127.0.0.1:11434/api/embed", json={"model": "bge-m3-cpu", "input": text})
            r.raise_for_status()
            return r.json()["embeddings"][0]


async def main():
    timings: list[dict] = []
    costs: list[float] = []

    async def timed_call(**kwargs):
        t = time.perf_counter()
        n_cand = str(kwargs.get("messages", [{}])[-1].get("content", "")).count("\n[")
        try:
            result = await base_call(**kwargs)
            dt = round(time.perf_counter() - t, 1)
            timings.append({"seconds": dt, "ok": True, "candidates_hint": n_cand})
            print(f"gate_call 完成 {dt}s 候选~{n_cand} 响应{len(result)}字", flush=True)
            return result
        except Exception as exc:
            dt = round(time.perf_counter() - t, 1)
            timings.append({"seconds": dt, "ok": False,
                            "err": f"{type(exc).__name__}: {str(exc)[:120]}",
                            "candidates_hint": n_cand})
            print(f"gate_call 失败 {dt}s 候选~{n_cand} {type(exc).__name__}", flush=True)
            raise

    def cost_cb(v):
        costs.append(float(v))

    runs = {}
    for qid, q in QUERIES.items():
        timings.clear()
        costs.clear()
        manager = EpisodicMemoryManager(
            store=QdrantEpisodicStore(collection_name=COLL, url="http://127.0.0.1:6333", vector_size=1024),
            embeddings=OllamaEmbeddings(), scope="mem-v3", embedding_model="ollama:bge-m3",
            rerank=RerankClient(base_url="http://127.0.0.1:8081"), rerank_min_score=2.8,
            year_gate=True, llm_gate=True, llm_gate_call=timed_call, gate_cfg=GATE_CFG,
            top_k=3, token_budget=2000, selector_enabled=False,
            partial_fallback=False, judge_fail_closed=True,
            multifact_coverage=True, combination_check=True,
            cost_callback=cost_cb, freeze_usage=True,
        )
        t0 = time.perf_counter()
        try:
            rec = await manager.recall(q)
            delivered = [str(x)[:8] for x in (rec.memory_ids or [])]
            crash = ""
        except Exception as exc:
            delivered = []
            crash = f"{type(exc).__name__}: {str(exc)[:200]}"
        total = round(time.perf_counter() - t0, 1)
        runs[qid] = {
            "q": q,
            "total_seconds": total,
            "delivered": delivered,
            "crash": crash,
            "gate_calls": list(timings),
            "tokens_per_ok_call": costs,
        }
        print(f"[{qid}] total={total}s delivered={len(delivered)} crash={crash} "
              f"calls={json.dumps(timings, ensure_ascii=False)}", flush=True)

    OUT.write_text(json.dumps(runs, ensure_ascii=False, indent=1), encoding="utf-8")
    print("saved", OUT, flush=True)


asyncio.run(main())
