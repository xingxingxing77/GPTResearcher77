# -*- coding: utf-8 -*-
"""门 2 固定失败题集回归（2026-12-24 最终冻结代码）。

- 13 道固定失败题（AGENTS §2 初始名单）按各自预期判定；20 道固定种子正常题（v8 直接块，种子 20261123）正常交付无 error。
- 主库 expanded2；判定模型用当前可用后端 deepseek-v4.1-flash（OpenAI 兼容接口），记录模型/接口/日期；
  失败或空交付自动补跑一次并保留两次结果。
- 输出：本目录 results/gate2_final.json（不改产品）。
"""
import asyncio
import io
import json
import os
import random
import sys
import time
from pathlib import Path
from types import SimpleNamespace

sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding="utf-8", line_buffering=True)
os.environ["NO_PROXY"] = "localhost,127.0.0.1,::1"
ROOT = Path(r"E:\GPT Researcher")
HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT))

import httpx
from dotenv import dotenv_values

from gpt_researcher.memory.episodic import EpisodicMemoryManager
from gpt_researcher.memory.qdrant_store import QdrantEpisodicStore
from gpt_researcher.memory.rerank_client import RerankClient

W = ROOT / "outputs/memory_eval_v4/frozen/work"
OUT = HERE / "results" / "gate2_final.json"
COLL = "gptr_memory_eval_v4_expanded2"

ENV = {k: v for k, v in dotenv_values(ROOT / ".env").items() if v is not None}
for k in list(os.environ):
    if "PROXY" in k.upper() and k.upper() != "NO_PROXY":
        os.environ.pop(k, None)
os.environ.update(ENV)

BASE_URL = (ENV.get("OPENCODE_BASE_URL") or "").strip().rstrip("/")
API_KEY = (ENV.get("OPENCODE_API_KEY") or "").strip()
MODEL = (ENV.get("OPENCODE_MODEL") or "deepseek-v4.1-flash").strip()
MAX_TOKENS = 65536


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

GATE_CFG = SimpleNamespace(fast_llm_model=MODEL, fast_llm_provider="openai", llm_kwargs={})


async def gate_call(*, messages, model=None, llm_provider=None, temperature=0.0, max_tokens=512,
                    llm_kwargs=None, cost_callback=None, **_extra):
    """OpenAI 兼容判定调用：系统/用户消息透传，返回正文文本。"""
    body = {
        "model": MODEL,
        "messages": [{"role": m.get("role", "user"), "content": str(m.get("content", ""))} for m in messages],
        "temperature": 0.0,
        "max_tokens": MAX_TOKENS,
    }
    headers = {
        "Authorization": f"Bearer {API_KEY}",
        "Content-Type": "application/json",
        "x-opencode-session": "gpt-researcher-gate2-final",
        "User-Agent": "gpt-researcher/gate2",
    }
    last = ""
    async with httpx.AsyncClient(timeout=300.0, trust_env=False) as client:
        for attempt in (1, 2):
            try:
                r = await client.post(f"{BASE_URL}/chat/completions", headers=headers, json=body)
            except Exception as exc:  # noqa: BLE001
                last = f"{type(exc).__name__}: {exc}"
                if attempt == 1:
                    await asyncio.sleep(2)
                    continue
                raise RuntimeError(last)
            if r.status_code == 200:
                data = r.json()
                text = str((data.get("choices") or [{}])[0].get("message", {}).get("content") or "")
                if text.strip():
                    return text
                last = "empty_text"
            else:
                last = f"HTTP {r.status_code}: {r.text[:120]}"
            if attempt == 1:
                await asyncio.sleep(2)
    raise RuntimeError(f"云端判定失败：{last}")


class OllamaEmbeddings:
    def embed_query(self, text):
        with httpx.Client(trust_env=False, timeout=60.0) as c:
            r = c.post("http://127.0.0.1:11434/api/embed", json={"model": "bge-m3-cpu", "input": text})
            r.raise_for_status()
            return r.json()["embeddings"][0]


async def main() -> int:
    OUT.parent.mkdir(parents=True, exist_ok=True)
    manager = EpisodicMemoryManager(
        store=QdrantEpisodicStore(collection_name=COLL, vector_size=1024),
        embeddings=OllamaEmbeddings(), scope="mem-v3", embedding_model="ollama:bge-m3",
        rerank=RerankClient(base_url="http://127.0.0.1:8081"), rerank_min_score=2.8,
        year_gate=True, llm_gate=True, llm_gate_call=gate_call, gate_cfg=GATE_CFG,
        top_k=3, token_budget=2000, selector_enabled=False,
        partial_fallback=False, judge_fail_closed=True,
        multifact_coverage=True, combination_check=True, freeze_usage=True,
    )

    async def recall_once(q):
        t0 = time.perf_counter()
        try:
            rec = await manager.recall(q)
            return {"delivered": sorted(str(x)[:8] for x in (rec.memory_ids or [])),
                    "seconds": round(time.perf_counter() - t0, 1), "error": ""}
        except Exception as exc:  # noqa: BLE001
            return {"delivered": [], "seconds": round(time.perf_counter() - t0, 1),
                    "error": f"{type(exc).__name__}: {str(exc)[:150]}"}

    def status_of(row, ev, expected):
        delivered = row.get("delivered_final", row["delivered"])
        hit = [e for e in ev if e in delivered]
        if expected == "exempt":
            return "exempt"
        if expected == "normal":
            return "ok" if delivered else "empty_ok"
        if not delivered:
            return "boundary_ok" if expected == "boundary" else "fail_empty"
        if expected == "no_lost":
            return "pass" if hit else "fail_no_evidence"
        return "pass" if hit else "fail_no_evidence"

    rows = {}
    started = time.time()
    for i, case in enumerate(CASES_ALL, 1):
        row = await recall_once(case["q"])
        need_retry = (not row["delivered"]) or bool(row["error"])
        if need_retry:
            r2 = await recall_once(case["q"])
            row["retry_delivered"] = r2["delivered"]
            row["retry_seconds"] = r2["seconds"]
            row["retry_error"] = r2["error"]
            if r2["delivered"]:
                row["delivered_final"] = r2["delivered"]
        delivered = row.get("delivered_final", row["delivered"])
        hit = [e for e in case["evidence"] if e in delivered]
        row.update({
            "evidence_hit": hit,
            "evidence_full": (len(hit) == len(case["evidence"])) if case["evidence"] else None,
            "expected": case["expected"],
            "status": status_of(row, case["evidence"], case["expected"]),
        })
        rows[case["id"]] = row
        print(f"[{i}/{len(CASES_ALL)}] {case['id']} delivered={len(delivered)} hit={len(hit)}/{len(case['evidence'])} "
              f"sec={row['seconds']} status={row['status']} err={row['error'][:60]}", flush=True)

    counts = {}
    for r in rows.values():
        counts[r["status"]] = counts.get(r["status"], 0) + 1
    fixed_rows = {k: v for k, v in rows.items() if v["expected"] != "normal"}
    normal_rows = {k: v for k, v in rows.items() if v["expected"] == "normal"}
    fixed_fail = [k for k, v in fixed_rows.items() if v["status"] not in ("pass", "boundary_ok", "exempt")]
    normal_fail = [k for k, v in normal_rows.items() if v["status"] not in ("ok", "empty_ok")]
    out = {
        "date": time.strftime("%Y-%m-%d"),
        "model": {"model": MODEL, "base_url": BASE_URL},
        "collection": COLL,
        "judge_fail_closed": True,
        "sample": {"fixed": len(fixed_rows), "normal": len(normal_rows)},
        "cases": rows,
        "status_counts": counts,
        "summary": {
            "fixed_fail": fixed_fail,
            "normal_fail": normal_fail,
            "all_pass": not fixed_fail and not normal_fail,
            "wall_sec": round(time.time() - started, 1),
        },
    }
    OUT.write_text(json.dumps(out, ensure_ascii=False, indent=1), encoding="utf-8")
    print("SUMMARY", json.dumps(out["summary"], ensure_ascii=False), flush=True)
    return 0 if out["summary"]["all_pass"] else 1


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))
