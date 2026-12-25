# -*- coding: utf-8 -*-
"""S05/S15 空返回分层诊断：判定门关闭复跑，看重排后的池里有没有目标卡。

- 关判定门（llm_gate=False）→ 交付=重排门槛 2.8 之上的全部通过者；
  目标卡在池里 → 挡在判定层；不在池里 → 挡在检索/重排层。
- 同时打印年份门丢弃数，排除年份门误杀。
只读，freeze_usage=True。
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

OUT = ROOT / "outputs/评测资产/长期情景记忆/v4/frozen/work/s05_s15_nojudge_probe.json"
COLL = "gptr_memory_eval_v4_expanded2"

PROBE = [
    ("S05", "4d59faa1", "中国创新药对外授权常披露“总额数十亿美元”，为什么仅凭公开信息很难判断交易的真实价值？"),
    ("S15", "f66569c2", "截至 2024 年底，中国新型储能累计装机达到多少，锂离子电池占多大比重？"),
]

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


async def main():
    manager = EpisodicMemoryManager(
        store=QdrantEpisodicStore(collection_name=COLL, url=os.environ.get("MEMORY_QDRANT_URL", "http://127.0.0.1:6333"), vector_size=1024),
        embeddings=OllamaEmbeddings(), scope="mem-v3", embedding_model="ollama:bge-m3",
        rerank=RerankClient(base_url="http://127.0.0.1:8081"), rerank_min_score=2.8,
        year_gate=True, llm_gate=False, llm_gate_call=gate_call, gate_cfg=GATE_CFG,
        top_k=None, token_budget=None, selector_enabled=False,
        partial_fallback=False, judge_fail_closed=True,
        multifact_coverage=False, combination_check=False, freeze_usage=True,
    )
    out = []
    for tag, target, q in PROBE:
        t0 = time.perf_counter()
        rec = await manager.recall(q)
        delivered = [str(x)[:8] for x in (rec.memory_ids or [])]
        dropped = [{"reason": r, "id": str(m)[:8]} for r, m in (rec.dropped or [])]
        secs = round(time.perf_counter() - t0, 1)
        in_pool = target in delivered
        out.append({"tag": tag, "target": target, "delivered": delivered,
                    "target_in_pool": in_pool, "seconds": secs,
                    "year_gate_drops": sum(1 for d in dropped if d["reason"] == "year_gate"),
                    "drops": dropped})
        print(f"{tag} in_pool={in_pool} delivered_n={len(delivered)} sec={secs} "
              f"yg={sum(1 for d in dropped if d['reason']=='year_gate')}", flush=True)
        print("  delivered:", delivered, flush=True)
    OUT.write_text(json.dumps(out, ensure_ascii=False, indent=1), encoding="utf-8")
    print("saved", OUT, flush=True)


asyncio.run(main())
