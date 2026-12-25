# -*- coding: utf-8 -*-
"""plan/38 Part A 验证：时限 90→150 / 120→180 后、合并补卡前。

1. Z081 用产品默认（新时限）召回 3 次——判定有波动（92–141 秒、偶发空文本），
   不挑结果，报 3 次真实通过率；
2. 普通年份 20 条抽检复跑，交付集合与改前（normal_year20_recall_expanded2.json）
   逐条对比——放宽上限不应改变正常查询交付。
只召回，不写库（freeze_usage=True）。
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
OUT = W / "limits_a_verify.json"
COLL = "gptr_memory_eval_v4_expanded2"
Z081_Q = "2025年诺贝尔物理学奖的三位得主是谁？他们当年靠什么手段观测到宏观量子隧穿，约瑟夫森结又为何被当作'人造原子'来构建量子位元？"

pre = json.loads((W / "normal_year20_recall_expanded2.json").read_text(encoding="utf-8"))["results"]
ITEMS = [(rid, row["q"]) for rid, row in sorted(pre.items())]

for line in (ROOT / ".env").read_text(encoding="utf-8").splitlines():
    m = re.match(r"^(ARK_[A-Z_]+|MEMORY_QDRANT_URL|QDRANT_API_KEY)=(.*)$", line.strip())
    if m:
        os.environ.setdefault(m.group(1), m.group(2).strip())

GATE_CFG = SimpleNamespace(fast_llm_model="glm-5.3-flash", fast_llm_provider="ark-anthropic", llm_kwargs={})
gate_call = make_anthropic_gate_call(model="glm-5.3-flash")


class OllamaEmbeddings:
    def embed_query(self, text):
        with httpx.Client(trust_env=False, timeout=60.0) as c:
            r = c.post("http://127.0.0.1:11434/api/embed", json={"model": "bge-m3-cpu", "input": text})
            r.raise_for_status()
            return r.json()["embeddings"][0]


def build_manager():
    return EpisodicMemoryManager(
        store=QdrantEpisodicStore(collection_name=COLL, url=os.environ.get("MEMORY_QDRANT_URL", "http://127.0.0.1:6333"), vector_size=1024),
        embeddings=OllamaEmbeddings(), scope="mem-v3", embedding_model="ollama:bge-m3",
        rerank=RerankClient(base_url="http://127.0.0.1:8081"), rerank_min_score=2.8,
        year_gate=True, llm_gate=True, llm_gate_call=gate_call, gate_cfg=GATE_CFG,
        top_k=3, token_budget=2000, selector_enabled=False,
        partial_fallback=False, judge_fail_closed=True,
        multifact_coverage=True, combination_check=True, freeze_usage=True,
    )


async def recall_once(manager, q):
    t0 = time.perf_counter()
    try:
        rec = await manager.recall(q)
        return {"delivered": sorted(str(x)[:8] for x in (rec.memory_ids or [])),
                "seconds": round(time.perf_counter() - t0, 1), "error": ""}
    except Exception as exc:
        return {"delivered": [], "seconds": round(time.perf_counter() - t0, 1),
                "error": f"{type(exc).__name__}: {str(exc)[:150]}"}


async def main():
    manager = build_manager()

    # 1) Z081 × 3（产品默认新时限，不挑结果）
    z081 = []
    for i in range(1, 4):
        r = await recall_once(manager, Z081_Q)
        z081.append({"attempt": i, **r})
        print(f"Z081 try{i}: delivered={len(r['delivered'])} sec={r['seconds']} "
              f"cards={r['delivered']} err={r['error']}", flush=True)
    z081_ok = sum(1 for r in z081 if {"20854a68", "5a9442e7"} & set(r["delivered"]))
    print(f"Z081 evidence delivery rate: {z081_ok}/3", flush=True)

    # 2) 20 条复跑对比
    rows = {}
    mismatch = []
    for i, (rid, q) in enumerate(ITEMS, 1):
        r = await recall_once(manager, q)
        pre_delivered = set(pre[rid]["delivered"])
        same = set(r["delivered"]) == pre_delivered
        if not same:
            mismatch.append({"id": rid, "pre": sorted(pre_delivered), "post": r["delivered"]})
        rows[rid] = {"q": q, "delivered": r["delivered"], "seconds": r["seconds"],
                     "error": r["error"], "same_as_pre": same}
        print(f"[{i}/20] {rid} same={same} delivered={len(r['delivered'])} sec={r['seconds']}", flush=True)
    out = {
        "collection": COLL,
        "limits": {"LLM_GATE_TIMEOUT_SECONDS": 150, "RECALL_DEADLINE_SECONDS": 180},
        "z081_attempts": z081,
        "z081_evidence_rate": f"{z081_ok}/3",
        "twenty": rows,
        "twenty_mismatch": mismatch,
        "twenty_same_count": 20 - len(mismatch),
    }
    OUT.write_text(json.dumps(out, ensure_ascii=False, indent=1), encoding="utf-8")
    print("SUMMARY z081:", f"{z081_ok}/3", "| twenty same:", f"{20 - len(mismatch)}/20",
          "| mismatch ids:", [m["id"] for m in mismatch], flush=True)


asyncio.run(main())
