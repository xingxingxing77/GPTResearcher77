# -*- coding: utf-8 -*-
"""plan/41 Part A：判定层额度分布采集（不改产品）。

方法：对每题跑一次真实召回（主库 expanded2），判定调用换成"捕获包装器"——
用现状额度 8192 发带诊断的请求（记录 stop_reason/思考字数/正文/耗时），
并把判定输入 messages 存下来；召回结束后对同一输入用 16384 再发一次。
同一输入两种额度配对比较，提示词与产品一致。

- 样本：门 2 固定集 13 题 + 20 条固定种子正常题（v8 直接块，种子 20261123）。
- 输出：frozen/work/gate_quota_dist.json
- 判据见 plan/41 §2 Part A：V3 空文本 < V0 且解析率不降；V3 p95 ≤ 300 秒；
  放行集合差异逐题列出。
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
from gpt_researcher.memory.qdrant_store import QdrantEpisodicStore
from gpt_researcher.memory.rerank_client import RerankClient

W = ROOT / "outputs/评测资产/长期情景记忆/v4/frozen/work"
OUT = W / "gate_quota_dist.json"
COLL = "gptr_memory_eval_v4_expanded2"

for line in (ROOT / ".env").read_text(encoding="utf-8").splitlines():
    m = re.match(r"^(ARK_[A-Z_]+|MEMORY_QDRANT_URL|QDRANT_API_KEY)=(.*)$", line.strip())
    if m:
        os.environ.setdefault(m.group(1), m.group(2).strip())

KEY = os.environ["ARK_API_KEY"]
BASE_URL = os.environ.get("ARK_BASE_URL", "https://ark.cn-beijing.volces.com/api/coding/v3").rstrip("/")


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

FIXED = [
    {"id": "Z081", "q": v8["Z081"]["q"]},
    {"id": "Z084", "q": v8["Z084"]["q"]},
    {"id": "Z093", "q": v8["Z093"]["q"]},
    {"id": "Z145", "q": v8["Z145"]["q"]},
    {"id": "W021", "q": w1["W021"]["q"]},
    {"id": "H039", "q": v7["H039"]["q"]},
    {"id": "M17", "q": fm["M17"]["q"]},
    {"id": "H26", "q": hard["query"]},
] + [{"id": sid, "q": q} for sid, _card, q in FIVE]

normal_pool = [
    {"id": qid, "q": item["q"]}
    for qid, item in sorted(v8.items())
    if item.get("label") in ("direct_single", "direct_double")
    and qid not in {c["id"] for c in FIXED}
]
rng = random.Random(20261123)
NORMAL20 = rng.sample(normal_pool, 20)
CASES = FIXED + NORMAL20


def parse_indices(text: str):
    m = re.search(r"\[[\s\S]*?\]", str(text or ""))
    if not m:
        return None
    try:
        data = json.loads(m.group(0))
    except Exception:
        return None
    return data if isinstance(data, list) else None


def diag_call(messages, max_tokens: int, timeout: float = 300.0) -> dict:
    system = ""
    chat = []
    for message in messages:
        if message.get("role") == "system":
            system = str(message.get("content", ""))
        else:
            chat.append({"role": message["role"], "content": message.get("content", "")})
    body = {"model": "glm-5.3-flash", "max_tokens": max_tokens, "temperature": 0.0, "messages": chat}
    if system:
        body["system"] = system
    t0 = time.perf_counter()
    try:
        with httpx.Client(trust_env=False, timeout=timeout) as c:
            r = c.post(f"{BASE_URL}/v1/messages",
                       headers={"x-api-key": KEY, "anthropic-version": "2023-06-01"},
                       json=body)
        dt = round(time.perf_counter() - t0, 1)
        data = r.json()
        blocks = [b for b in (data.get("content") or []) if isinstance(b, dict)]
        text = "".join(b.get("text", "") for b in blocks if b.get("type") == "text")
        parsed = parse_indices(text)
        return {
            "status": r.status_code, "seconds": dt,
            "stop_reason": data.get("stop_reason"),
            "thinking_chars": sum(len(b.get("thinking") or "") for b in blocks),
            "text_head": text[:80],
            "parsed": parsed,
            "empty_text": not text.strip(),
        }
    except Exception as exc:
        return {
            "status": "exception", "seconds": round(time.perf_counter() - t0, 1),
            "stop_reason": None, "thinking_chars": 0, "text_head": "",
            "parsed": None, "empty_text": True,
            "error": f"{type(exc).__name__}: {str(exc)[:120]}",
        }


async def main():
    captured: list[list[dict]] = []
    current = {"id": "", "diag": []}

    async def capturing_gate(*, messages, **_kwargs):
        current["diag"].append(diag_call(messages, 8192))
        captured.append(messages)
        last = current["diag"][-1]
        if last["parsed"] is None:
            raise RuntimeError("云端判定返回空文本" if last["empty_text"] else "判定解析失败")
        return json.dumps(last["parsed"])

    class OllamaEmbeddings:
        def embed_query(self, text):
            with httpx.Client(trust_env=False, timeout=60.0) as c:
                r = c.post("http://127.0.0.1:11434/api/embed", json={"model": "bge-m3-cpu", "input": text})
                r.raise_for_status()
                return r.json()["embeddings"][0]

    manager = EpisodicMemoryManager(
        store=QdrantEpisodicStore(collection_name=COLL, vector_size=1024),
        embeddings=OllamaEmbeddings(), scope="mem-v3", embedding_model="ollama:bge-m3",
        rerank=RerankClient(base_url="http://127.0.0.1:8081"), rerank_min_score=2.8,
        year_gate=True, llm_gate=True, llm_gate_call=capturing_gate,
        gate_cfg=SimpleNamespace(fast_llm_model="glm-5.3-flash", fast_llm_provider="ark-anthropic", llm_kwargs={}),
        top_k=3, token_budget=2000, selector_enabled=False,
        partial_fallback=False, judge_fail_closed=True,
        multifact_coverage=True, combination_check=True, freeze_usage=True,
    )

    rows = {}
    for i, case in enumerate(CASES, 1):
        current = {"id": case["id"], "diag": []}
        captured.clear()
        t0 = time.perf_counter()
        err = ""
        delivered: list = []
        try:
            rec = await manager.recall(case["q"])
            delivered = sorted(str(x)[:8] for x in (rec.memory_ids or []))
        except Exception as exc:
            err = f"{type(exc).__name__}: {str(exc)[:120]}"
        recall_seconds = round(time.perf_counter() - t0, 1)

        v3 = None
        if captured:
            v3 = diag_call(captured[0], 16384)
        row = {
            "id": case["id"], "q": case["q"][:40],
            "delivered": delivered, "recall_seconds": recall_seconds, "error": err,
            "gate_calls_v0": current["diag"],
            "gate_first_v3": v3,
            "first_call_ids": v3 and v3.get("parsed"),
        }
        rows[case["id"]] = row
        v0_first = current["diag"][0] if current["diag"] else {}
        print(f"[{i}/{len(CASES)}] {case['id']} recall={recall_seconds}s err={err[:40]} "
              f"| gate8192 sec={v0_first.get('seconds')} stop={v0_first.get('stop_reason')} "
              f"empty={v0_first.get('empty_text')} think={v0_first.get('thinking_chars')} "
              f"| gate16384 sec={(v3 or {}).get('seconds')} stop={(v3 or {}).get('stop_reason')} "
              f"empty={(v3 or {}).get('empty_text')}", flush=True)

    def summarize(key):
        calls = []
        for row in rows.values():
            if key == "v0":
                calls.extend(row["gate_calls_v0"])
            elif row["gate_first_v3"]:
                calls.append(row["gate_first_v3"])
        secs = sorted(c["seconds"] for c in calls)
        empty = sum(1 for c in calls if c.get("empty_text"))
        parse_ok = sum(1 for c in calls if c.get("parsed") is not None)
        over180 = sum(1 for c in calls if c["seconds"] > 180)
        p95 = secs[min(len(secs) - 1, int(len(secs) * 0.95))] if secs else None
        return {"calls": len(calls), "empty_text": empty, "parse_ok": parse_ok,
                "p50": secs[len(secs) // 2] if secs else None, "p95": p95,
                "max": max(secs) if secs else None, "over180": over180}

    diffs = {
        qid: {"v0": (row["gate_calls_v0"][0].get("parsed") if row["gate_calls_v0"] else None),
              "v3": (row["gate_first_v3"] or {}).get("parsed")}
        for qid, row in rows.items()
        if row["gate_first_v3"] and row["gate_calls_v0"]
        and row["gate_calls_v0"][0].get("parsed") != row["gate_first_v3"].get("parsed")
    }
    out = {
        "collection": COLL, "normal_seed": 20261123, "cases": rows,
        "summary_v0_8192": summarize("v0"), "summary_v3_16384": summarize("v3"),
        "release_diff": diffs,
    }
    OUT.write_text(json.dumps(out, ensure_ascii=False, indent=1), encoding="utf-8")
    print("SUMMARY v0", out["summary_v0_8192"], flush=True)
    print("SUMMARY v3", out["summary_v3_16384"], flush=True)
    print("RELEASE_DIFF", diffs, flush=True)


asyncio.run(main())
