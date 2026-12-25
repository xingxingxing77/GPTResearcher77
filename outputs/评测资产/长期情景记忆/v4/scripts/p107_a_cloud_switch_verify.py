# -*- coding: utf-8 -*-
"""plan/39 步骤 4：切换到云端副本后的全链验证。

从 .env 读 MEMORY_QDRANT_URL / QDRANT_API_KEY（不回显），4 条稳定查询
（Z002/Z082/Z090/S04）走云端全链召回，交付集合与合并后本地读数
（v8_direct_regression_expanded2_after5.json / five_questions_after_merge.json）
逐条比对；另打云端集合配置确认。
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

from gpt_researcher.memory.episodic_memory import EpisodicMemoryManager
from gpt_researcher.memory.gate_llm import make_anthropic_gate_call
from gpt_researcher.memory.qdrant_store import QdrantEpisodicStore
from gpt_researcher.memory.rerank_client import RerankClient

W = ROOT / "outputs/评测资产/长期情景记忆/v4/frozen/work"
OUT = W / "cloud_switch_verify.json"

for line in (ROOT / ".env").read_text(encoding="utf-8").splitlines():
    m = re.match(r"^(ARK_[A-Z_]+|MEMORY_QDRANT_URL|QDRANT_API_KEY)=(.*)$", line.strip())
    if m:
        os.environ.setdefault(m.group(1), m.group(2).strip())
CLOUD_URL = os.environ.get("MEMORY_QDRANT_URL", "")
print("target backend:", re.sub(r"https://([a-z0-9\-]{8}).*", r"https://\1***", CLOUD_URL), flush=True)

# 基准：合并后本地读数
after5 = json.loads((W / "v8_direct_regression_expanded2_after5.json").read_text(encoding="utf-8"))["results"]
five = json.loads((W / "five_questions_after_merge.json").read_text(encoding="utf-8"))["results"]
CASES = []
for rid in ("Z002", "Z082", "Z090"):
    CASES.append((rid, after5[rid]["q"], set(after5[rid]["delivered"])))
s04 = next(r for r in five if r["tag"] == "S04")
CASES.append(("S04", "谷歌 2024 年底发布的超导量子芯片叫什么名字，包含多少个物理量子比特？", set(s04["delivered"])))

GATE_CFG = SimpleNamespace(fast_llm_model="glm-5.3-flash", fast_llm_provider="ark-anthropic", llm_kwargs={})
gate_call = make_anthropic_gate_call(model="glm-5.3-flash")


class OllamaEmbeddings:
    def embed_query(self, text):
        with httpx.Client(trust_env=False, timeout=60.0) as c:
            r = c.post("http://127.0.0.1:11434/api/embed", json={"model": "bge-m3-cpu", "input": text})
            r.raise_for_status()
            return r.json()["embeddings"][0]


async def main():
    # store 不传 url/api_key——走 env 默认（云端）
    manager = EpisodicMemoryManager(
        store=QdrantEpisodicStore(collection_name="gptr_memory_eval_v4_expanded2", vector_size=1024),
        embeddings=OllamaEmbeddings(), scope="mem-v3", embedding_model="ollama:bge-m3",
        rerank=RerankClient(base_url="http://127.0.0.1:8081"), rerank_min_score=2.8,
        year_gate=True, llm_gate=True, llm_gate_call=gate_call, gate_cfg=GATE_CFG,
        top_k=3, token_budget=2000, selector_enabled=False,
        partial_fallback=False, judge_fail_closed=True,
        multifact_coverage=True, combination_check=True, freeze_usage=True,
    )
    rows = []
    for rid, q, expect in CASES:
        t0 = time.perf_counter()
        try:
            rec = await manager.recall(q)
            delivered = sorted(str(x)[:8] for x in (rec.memory_ids or []))
            err = ""
        except Exception as exc:
            delivered, err = [], f"{type(exc).__name__}: {str(exc)[:120]}"
        secs = round(time.perf_counter() - t0, 1)
        same = set(delivered) == set(expect)
        rows.append({"id": rid, "delivered": delivered, "expected": sorted(expect),
                     "same_as_local_baseline": same, "seconds": secs, "error": err})
        print(f"{rid} same={same} delivered={delivered} sec={secs} err={err}", flush=True)
    n_same = sum(1 for r in rows if r["same_as_local_baseline"])
    cfg = httpx.get(f"{CLOUD_URL}/collections/gptr_memory_eval_v4_expanded2",
                    headers={"api-key": os.environ.get("QDRANT_API_KEY", "")},
                    trust_env=False, timeout=30).json()["result"]
    out = {"backend": re.sub(r"https://([a-z0-9\-]{8}).*", r"https://\1***", CLOUD_URL),
           "cases": rows, "same_count": f"{n_same}/{len(rows)}",
           "cloud_expanded2_points": cfg["points_count"]}
    OUT.write_text(json.dumps(out, ensure_ascii=False, indent=1), encoding="utf-8")
    print(f"SUMMARY {n_same}/{len(rows)} same | cloud points {cfg['points_count']}", flush=True)


asyncio.run(main())
