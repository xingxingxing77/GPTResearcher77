# -*- coding: utf-8 -*-
"""plan/45 验收：gate_mode=single（逐卡判定）的判定耗时与门 2 固定集。

- 样本：门 2 固定集 13 题 + 20 条固定种子正常题（v8 直接块，种子 20261123）。
- 计时：包装 llm_gate_call，记录每次判定调用耗时（单卡判定 + 复核调用）。
- 输出：frozen/work/gate_single_verify.json
"""
import asyncio
import io
import json
import os
import random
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
OUT = W / "gate_single_verify.json"
COLL = "gptr_memory_eval_v4_expanded2"

for line in (ROOT / ".env").read_text(encoding="utf-8").splitlines():
    m = re.match(r"^(ARK_[A-Z_]+|MEMORY_QDRANT_URL|QDRANT_API_KEY)=(.*)$", line.strip())
    if m:
        os.environ.setdefault(m.group(1), m.group(2).strip())


def load_volume(name: str) -> dict:
    data = json.loads((W / name).read_text(encoding="utf-8"))
    return {q["id"]: q for q in data["queries"]}


v8 = load_volume("frozen_set_v8.json")
w1 = load_volume("frozen_set_w1.json")
v7 = load_volume("frozen_set_v7.json")
fm = load_volume("frozen_set_m.json")
hard = json.loads((W / "hard_product_answers.json").read_text(encoding="utf-8"))["H26"]

FIVE = [
    ("S01", "f96a6063", "欧盟 CBAM 正式征收后免费配额如何逐年退出，中国出口企业在 2026 至 2030 年间实际需要为多少比例的隐含排放付费？"),
    ("S03", "509113ed", "各省公布的风电、光伏利用率与全国平均值差距明显，官方口径的“利用率”具体怎么算，是否扣除了市场化交易让出的发电空间？"),
    ("S04", "863c4e1d", "谷歌 2024 年底发布的超导量子芯片叫什么名字，包含多少个物理量子比特？"),
    ("S05", "4d59faa1", "中国创新药对外授权常披露“总额数十亿美元”，为什么仅凭公开信息很难判断交易的真实价值？"),
    ("S15", "f66569c2", "截至 2024 年底，中国新型储能累计装机达到多少，锂离子电池占多大比重？"),
]

CASES = [
    {"id": "Z081", "q": v8["Z081"]["q"], "evidence": v8["Z081"]["evidence"], "expected": "boundary"},
    {"id": "Z084", "q": v8["Z084"]["q"], "evidence": v8["Z084"]["evidence"], "expected": "no_lost"},
    {"id": "Z093", "q": v8["Z093"]["q"], "evidence": v8["Z093"]["evidence"], "expected": "deliver"},
    {"id": "Z145", "q": v8["Z145"]["q"], "evidence": v8["Z145"]["evidence"], "expected": "deliver"},
    {"id": "W021", "q": w1["W021"]["q"], "evidence": w1["W021"]["evidence"], "expected": "deliver"},
    {"id": "H039", "q": v7["H039"]["q"], "evidence": v7["H039"]["evidence"], "expected": "deliver"},
    {"id": "M17", "q": fm["M17"]["q"], "evidence": fm["M17"]["evidence"], "expected": "deliver"},
    {"id": "H26", "q": hard["query"], "evidence": hard["evidence"], "expected": "exempt"},
] + [
    {"id": sid, "q": q, "evidence": [card], "expected": "boundary" if sid == "S15" else "deliver"}
    for sid, card, q in FIVE
]

normal_pool = [
    {"id": qid, "q": item["q"], "evidence": item.get("evidence") or [], "expected": "normal"}
    for qid, item in sorted(v8.items())
    if item.get("label") in ("direct_single", "direct_double")
    and qid not in {c["id"] for c in CASES}
]
rng = random.Random(20261123)
CASES_ALL = CASES + rng.sample(normal_pool, 20)

GATE_CFG = SimpleNamespace(fast_llm_model="glm-5.3-flash", fast_llm_provider="ark-anthropic", llm_kwargs={})
real_gate = make_anthropic_gate_call(model="glm-5.3-flash")


class OllamaEmbeddings:
    def embed_query(self, text):
        with httpx.Client(trust_env=False, timeout=60.0) as c:
            r = c.post("http://127.0.0.1:11434/api/embed", json={"model": "bge-m3-cpu", "input": text})
            r.raise_for_status()
            return r.json()["embeddings"][0]


async def main():
    current = {"id": "", "calls": []}

    async def timed_gate(**kwargs):
        t0 = time.perf_counter()
        try:
            return await real_gate(**kwargs)
        finally:
            current["calls"].append(round(time.perf_counter() - t0, 1))

    manager = EpisodicMemoryManager(
        store=QdrantEpisodicStore(collection_name=COLL, vector_size=1024),
        embeddings=OllamaEmbeddings(), scope="mem-v3", embedding_model="ollama:bge-m3",
        rerank=RerankClient(base_url="http://127.0.0.1:8081"), rerank_min_score=2.8,
        year_gate=True, llm_gate=True, llm_gate_call=timed_gate, gate_cfg=GATE_CFG,
        top_k=3, token_budget=2000, selector_enabled=False,
        partial_fallback=os.environ.get("MEMORY_PARTIAL_FALLBACK") == "1", judge_fail_closed=True,
        multifact_coverage=True, combination_check=True, freeze_usage=True,
        gate_mode="single",
        subq_gaps=os.environ.get("MEMORY_SUBQ_GAPS") == "1",
    )

    async def recall_once(q):
        t0 = time.perf_counter()
        try:
            rec = await manager.recall(q)
            return {"delivered": sorted(str(x)[:8] for x in (rec.memory_ids or [])),
                    "seconds": round(time.perf_counter() - t0, 1), "error": "",
                    "gaps": list(getattr(rec, "gaps", []) or [])}
        except Exception as exc:
            return {"delivered": [], "seconds": round(time.perf_counter() - t0, 1),
                    "error": f"{type(exc).__name__}: {str(exc)[:120]}"}

    def status_of(row, ev, expected):
        delivered = row.get("delivered_final", row["delivered"])
        hit = [e for e in ev if e in delivered]
        if expected in ("exempt", "normal"):
            return "exempt" if expected == "exempt" else ("ok" if delivered else "empty_ok")
        if not delivered:
            return "boundary_ok" if expected == "boundary" else "fail_empty"
        return "pass" if hit else "fail_no_evidence"

    rows = {}
    all_calls: list[dict] = []
    for i, case in enumerate(CASES_ALL, 1):
        current = {"id": case["id"], "calls": []}
        row = await recall_once(case["q"])
        if (not row["delivered"]) or row["error"]:
            r2 = await recall_once(case["q"])
            row["retry_delivered"] = r2["delivered"]
            row["retry_seconds"] = r2["seconds"]
            if r2["delivered"]:
                row["delivered_final"] = r2["delivered"]
        delivered = row.get("delivered_final", row["delivered"])
        hit = [e for e in case["evidence"] if e in delivered]
        row.update({
            "evidence_hit": hit, "expected": case["expected"],
            "status": status_of(row, case["evidence"], case["expected"]),
            "gate_calls": current["calls"],
            "gate_call_count": len(current["calls"]),
            "gate_max_seconds": max(current["calls"]) if current["calls"] else None,
        })
        rows[case["id"]] = row
        all_calls.extend(current["calls"])
        print(f"[{i}/{len(CASES_ALL)}] {case['id']} delivered={len(delivered)} hit={len(hit)} "
              f"sec={row['seconds']} gate_calls={len(current['calls'])} "
              f"gate_max={row['gate_max_seconds']} status={row['status']} gaps={len(row.get('gaps', []))}", flush=True)

    secs = sorted(all_calls)
    summary = {
        "mode": "single",
        "gate_calls": len(secs),
        "p50": secs[len(secs) // 2] if secs else None,
        "p95": secs[min(len(secs) - 1, int(len(secs) * 0.95))] if secs else None,
        "max": max(secs) if secs else None,
        "over60": sum(1 for s in secs if s > 60),
    }
    status_counts = {}
    for row in rows.values():
        status_counts[row["status"]] = status_counts.get(row["status"], 0) + 1
    out = {"collection": COLL, "summary": summary, "status_counts": status_counts, "cases": rows}
    OUT.write_text(json.dumps(out, ensure_ascii=False, indent=1), encoding="utf-8")
    print("SUMMARY", summary, status_counts, flush=True)


asyncio.run(main())
