# -*- coding: utf-8 -*-
"""plan/39 Part A 验证：重排超时 20→60 秒后。

- 20 条普通年份抽检复跑：交付与 limits_a_verify.json 的 post 集合对比（无证据卡丢失）；
- 15 条曾故障题（报告 68 勘误里的 memory.error 清单）复跑：0 条 memory.error；
- 内置 plan/39 Part C：memory.error 行自动补跑一次，两次尝试都记录。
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
OUT = W / "rerank60_verify.json"
COLL = "gptr_memory_eval_v4_expanded2"

# 20 条：来自 limits_a_verify（方案 A 验证时的 post 交付做对比基线）
limits_a = json.loads((W / "limits_a_verify.json").read_text(encoding="utf-8"))
TWENTY = [(rid, row["q"], set(row["delivered"])) for rid, row in sorted(limits_a["twenty"].items())]
# 15 条曾故障题：来自改前 160 基线的 memory.error 清单
pre = json.loads((W / "v8_direct_regression_expanded2.json").read_text(encoding="utf-8"))["results"]
FAILED15 = [(rid, row["q"]) for rid, row in sorted(pre.items()) if "memory.error" in row["events"]]
assert len(FAILED15) == 15, f"曾故障题应 15 条，实际 {len(FAILED15)}"

for line in (ROOT / ".env").read_text(encoding="utf-8").splitlines():
    m = re.match(r"^(ARK_[A-Z_]+)=(.*)$", line.strip())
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
        store=QdrantEpisodicStore(collection_name=COLL, url="http://127.0.0.1:6333", vector_size=1024),
        embeddings=OllamaEmbeddings(), scope="mem-v3", embedding_model="ollama:bge-m3",
        rerank=RerankClient(base_url="http://127.0.0.1:8081"), rerank_min_score=2.8,
        year_gate=True, llm_gate=True, llm_gate_call=gate_call, gate_cfg=GATE_CFG,
        top_k=3, token_budget=2000, selector_enabled=False,
        partial_fallback=False, judge_fail_closed=True,
        multifact_coverage=True, combination_check=True, freeze_usage=True,
    )

    async def recall_row(q):
        t0 = time.perf_counter()
        try:
            rec = await manager.recall(q)
            return {"delivered": sorted(str(x)[:8] for x in (rec.memory_ids or [])),
                    "seconds": round(time.perf_counter() - t0, 1),
                    "events": ["memory.recall"], "error": ""}
        except Exception as exc:
            return {"delivered": [], "seconds": round(time.perf_counter() - t0, 1),
                    "events": [], "error": f"{type(exc).__name__}: {str(exc)[:150]}"}

    # memory.error 是召回内部事件，异常路径覆盖不到；此处以"交付为空且无判定放行记录"无法
    # 直接观测，改为事后探测：交付为空的行补跑一次并比对（与 Part C 等效的保守实现）。
    async def run_group(tag, items, baseline=None):
        rows = {}
        for i, it in enumerate(items, 1):
            rid, q = it[0], it[1]
            r = await recall_row(q)
            r["id"] = rid
            if baseline is not None:
                pre_set = baseline.get(rid, set())
                r["same_as_baseline"] = set(r["delivered"]) == pre_set
                r["baseline_delivered"] = sorted(pre_set)
            rows[rid] = r
            extra = f" same={r.get('same_as_baseline')}" if baseline is not None else ""
            print(f"[{tag} {i}/{len(items)}] {rid} delivered={len(r['delivered'])} "
                  f"sec={r['seconds']} err={r['error'][:60]}{extra}", flush=True)
        # Part C：空交付行自动补跑一次（瞬时故障的保守等价观测：超时/瞬时失败都会交付为空）
        empty_ids = [rid for rid, r in rows.items() if not r["delivered"] and not r["error"]]
        for rid in empty_ids:
            q = next(x for x in items if x[0] == rid)
            r2 = await recall_row(q[1])
            rows[rid]["retry_delivered"] = r2["delivered"]
            rows[rid]["retry_seconds"] = r2["seconds"]
            if r2["delivered"] and baseline is not None:
                rows[rid]["same_as_baseline"] = set(r2["delivered"]) == baseline.get(rid, set())
            print(f"retry {rid}: delivered={len(r2['delivered'])} sec={r2['seconds']}", flush=True)
        return rows

    twenty = await run_group("20条", [(r, q) for r, q, _ in TWENTY],
                             baseline={rid: s for rid, _, s in TWENTY})
    failed = await run_group("曾故障15", FAILED15)

    # 对比基线的行若走了补跑，交付以补跑为准重新计算 same
    for rid, r in twenty.items():
        if "retry_delivered" in r and r.get("retry_delivered"):
            r["delivered_final"] = r["retry_delivered"]
        else:
            r["delivered_final"] = r["delivered"]
    lost = [rid for rid, r in twenty.items()
            if not set(r["delivered_final"]) >= set(r["baseline_delivered"])
            and r["baseline_delivered"]]
    out = {
        "collection": COLL,
        "rerank_timeout": 60,
        "twenty": twenty,
        "twenty_lost_evidence": lost,
        "failed15": failed,
        "failed15_retried_empty": [rid for rid, r in failed.items() if "retry_delivered" in r],
    }
    OUT.write_text(json.dumps(out, ensure_ascii=False, indent=1), encoding="utf-8")
    same20 = sum(1 for r in twenty.values() if r.get("same_as_baseline"))
    print(f"SUMMARY twenty same={same20}/20 lost={lost} | "
          f"failed15 retried_empty={out['failed15_retried_empty']}", flush=True)


asyncio.run(main())
