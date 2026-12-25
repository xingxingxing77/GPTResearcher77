# -*- coding: utf-8 -*-
"""plan/57 验收：门 2 固定失败题集扩展版（p109_a 同机制）。

- 原固定集 13 题（p109_a CASES 原样）+ plan/57 新增 10 题双证据题（Z089/Z094/Z095/
  Z109/Z111/Z134/Z138/Z140/Z152/Z155，AGENTS §2 先分诊归因后加入），预期
  deliver_full=可交付且双证据齐备。
- manager 显式传 year_gate_multi_fact_release=True（plan/57 验收口径，模块默认仍关）。
- 输出：frozen/work/gate2_fixed_set_after_plan57.json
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

from gpt_researcher.memory.episodic import EpisodicMemoryManager
from gpt_researcher.memory.gate_llm import make_anthropic_gate_call
from gpt_researcher.memory.qdrant_store import QdrantEpisodicStore
from gpt_researcher.memory.rerank_client import RerankClient

W = ROOT / "outputs/memory_eval_v4/frozen/work"
OUT = Path("outputs/plan106/evidence_156/acceptance/gate2_fixed_set_plan106.json")
COLL = "gptr_memory_eval_v4_expanded2"
RELEASE = os.environ.get("MEMORY_YEAR_GATE_RELEASE", "1") == "1"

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

# plan/57 新增 10 题（p124_a 卡级漏斗分诊：断点=年门误杀，预期修复后双证据齐备）
NEW10 = ["Z089", "Z094", "Z095", "Z109", "Z111", "Z134", "Z138", "Z140", "Z152", "Z155"]

# deliver=交付且命中≥1 张证据卡；deliver_full=交付且双证据齐备；
# boundary=可交付，明确拒绝不判错；no_lost=交付则证据卡不得丢失；
# exempt=本轮豁免（H26 数据缺口待兜底）
CASES = [
    {"id": "Z081", "q": v8["Z081"]["q"], "evidence": v8["Z081"]["evidence"], "expected": "boundary"},
    {"id": "Z084", "q": v8["Z084"]["q"], "evidence": v8["Z084"]["evidence"], "expected": "deliver_full"},
    {"id": "Z093", "q": v8["Z093"]["q"], "evidence": v8["Z093"]["evidence"], "expected": "deliver"},
    {"id": "Z145", "q": v8["Z145"]["q"], "evidence": v8["Z145"]["evidence"], "expected": "deliver"},
    {"id": "W021", "q": w1["W021"]["q"], "evidence": w1["W021"]["evidence"], "expected": "deliver"},
    {"id": "H039", "q": v7["H039"]["q"], "evidence": v7["H039"]["evidence"], "expected": "deliver"},
    {"id": "M17", "q": fm["M17"]["q"], "evidence": fm["M17"]["evidence"], "expected": "deliver"},
    {"id": "H26", "q": hard["query"], "evidence": hard["evidence"], "expected": "exempt"},
] + [
    {"id": sid, "q": q, "evidence": [card], "expected": "boundary" if sid == "S15" else "deliver"}
    for sid, card, q in FIVE
] + [
    {"id": qid, "q": v8[qid]["q"], "evidence": v8[qid]["evidence"], "expected": "deliver_full"}
    for qid in NEW10
]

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
        store=QdrantEpisodicStore(collection_name=COLL, vector_size=1024),
        embeddings=OllamaEmbeddings(), scope="mem-v3", embedding_model="ollama:bge-m3",
        rerank=RerankClient(base_url="http://127.0.0.1:8081"), rerank_min_score=2.8,
        year_gate=True, llm_gate=True, llm_gate_call=gate_call, gate_cfg=GATE_CFG,
        top_k=3, token_budget=2000, selector_enabled=False,
        partial_fallback=False, judge_fail_closed=True,
        multifact_coverage=True, combination_check=True, freeze_usage=True,
        year_gate_multi_fact_release=RELEASE,
    )

    async def recall_once(q):
        t0 = time.perf_counter()
        try:
            rec = await manager.recall(q)
            return {"delivered": sorted(str(x)[:8] for x in (rec.memory_ids or [])),
                    "seconds": round(time.perf_counter() - t0, 1), "error": ""}
        except Exception as exc:
            return {"delivered": [], "seconds": round(time.perf_counter() - t0, 1),
                    "error": f"{type(exc).__name__}: {str(exc)[:150]}"}

    def status_of(row, ev, expected):
        delivered = row.get("delivered_final", row["delivered"])
        hit = [e for e in ev if e in delivered]
        if expected == "exempt":
            return "exempt"
        if not delivered:
            return "boundary_ok" if expected == "boundary" else "fail_empty"
        if expected == "deliver_full":
            return "pass" if len(hit) == len(ev) else "fail_partial"
        if hit:
            return "pass"
        return "fail_no_evidence"

    rows = {}
    for i, case in enumerate(CASES, 1):
        row = await recall_once(case["q"])
        need_retry = (not row["delivered"]) or bool(row["error"])
        if need_retry:
            r2 = await recall_once(case["q"])
            row["retry_delivered"] = r2["delivered"]
            row["retry_seconds"] = r2["seconds"]
            row["retry_error"] = r2["error"]
            if r2["delivered"]:
                row["delivered_final"] = r2["delivered"]
            print(f"  retry {case['id']}: delivered={len(r2['delivered'])} sec={r2['seconds']} err={r2['error'][:50]}", flush=True)
        delivered = row.get("delivered_final", row["delivered"])
        hit = [e for e in case["evidence"] if e in delivered]
        row.update({
            "evidence_hit": hit,
            "evidence_full": len(hit) == len(case["evidence"]),
            "expected": case["expected"],
            "status": status_of(row, case["evidence"], case["expected"]),
        })
        rows[case["id"]] = row
        print(f"[{i}/{len(CASES)}] {case['id']} delivered={delivered} hit={len(hit)}/{len(case['evidence'])} "
              f"sec={row['seconds']} status={row['status']} err={row['error'][:50]}", flush=True)

    counts = {}
    for row in rows.values():
        counts[row["status"]] = counts.get(row["status"], 0) + 1
    out = {
        "collection": COLL,
        "judge_fail_closed": True,
        "year_gate_multi_fact_release": RELEASE,
        "cases": rows,
        "status_counts": counts,
    }
    OUT.write_text(json.dumps(out, ensure_ascii=False, indent=1), encoding="utf-8")
    print("SUMMARY", counts, flush=True)


asyncio.run(main())
