# -*- coding: utf-8 -*-
"""plan/38 Part B 判据 3：5 道补库题在 expanded2（243 点）上召回能交付对应卡（5/5）。

题目=评分样本盲评包原文；期望交付的记忆 ID 来自 batch5（合并进主库的 5 张卡）。
只召回，不生成答案，freeze_usage=True。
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
OUT = W / "five_questions_after_merge.json"
COLL = "gptr_memory_eval_v4_expanded2"

FIVE = [
    ("S01", "f96a6063", "欧盟 CBAM 正式征收后免费配额如何逐年退出，中国出口企业在 2026 至 2030 年间实际需要为多少比例的隐含排放付费？"),
    ("S03", "509113ed", "各省公布的风电、光伏利用率与全国平均值差距明显，官方口径的“利用率”具体怎么算，是否扣除了市场化交易让出的发电空间？"),
    ("S04", "863c4e1d", "谷歌 2024 年底发布的超导量子芯片叫什么名字，包含多少个物理量子比特？"),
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
        year_gate=True, llm_gate=True, llm_gate_call=gate_call, gate_cfg=GATE_CFG,
        top_k=3, token_budget=2000, selector_enabled=False,
        partial_fallback=False, judge_fail_closed=True,
        multifact_coverage=True, combination_check=True, freeze_usage=True,
    )
    results = []
    for tag, target, q in FIVE:
        t0 = time.perf_counter()
        try:
            rec = await manager.recall(q)
            delivered = [str(x)[:8] for x in (rec.memory_ids or [])]
            err = ""
        except Exception as exc:
            delivered = []
            err = f"{type(exc).__name__}: {str(exc)[:120]}"
        secs = round(time.perf_counter() - t0, 1)
        hit = target in delivered
        results.append({"tag": tag, "target_card": target, "delivered": delivered,
                        "target_hit": hit, "seconds": secs, "error": err})
        print(f"{tag} hit={hit} delivered={delivered} sec={secs} err={err}", flush=True)
    n_hit = sum(1 for r in results if r["target_hit"])
    OUT.write_text(json.dumps({"collection": COLL, "results": results,
                               "hit_rate": f"{n_hit}/5"},
                              ensure_ascii=False, indent=1), encoding="utf-8")
    print(f"SUMMARY {n_hit}/5", flush=True)


asyncio.run(main())
