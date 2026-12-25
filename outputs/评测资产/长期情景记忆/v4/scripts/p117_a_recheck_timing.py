# -*- coding: utf-8 -*-
"""plan/53 探针：全体复查（批量判定前 4 张被拒卡）的耗时分布。

对差异题各跑 3 次，为"全拒场景复查上限"定数。
输出：frozen/work/recheck_timing_plan53.json
"""
import asyncio
import io
import json
import os
import re
import statistics
import sys
import time
from pathlib import Path
from types import SimpleNamespace

sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding="utf-8", line_buffering=True)
os.environ["NO_PROXY"] = "localhost,127.0.0.1,::1"
ROOT = Path(r"E:\GPT Researcher")
sys.path.insert(0, str(ROOT))

import httpx

from gpt_researcher.memory.episodic_memory import _llm_answerability_judge

W = ROOT / "outputs/评测资产/长期情景记忆/v4/frozen/work"
OUT = W / "recheck_timing_plan53.json"
COLL = "gptr_memory_eval_v4_expanded2"

for line in (ROOT / ".env").read_text(encoding="utf-8").splitlines():
    m = re.match(r"^(ARK_[A-Z_]+)=(.*)$", line.strip())
    if m:
        os.environ.setdefault(m.group(1), m.group(2).strip())

KEY = os.environ["ARK_API_KEY"]
BASE = os.environ.get("ARK_BASE_URL", "https://ark.cn-beijing.volces.com/api/coding").rstrip("/")
CFG = SimpleNamespace(fast_llm_model="glm-5.3-flash", fast_llm_provider="ark-anthropic", llm_kwargs={})
QIDS = ["M17", "S01", "Z081", "Z019", "Z041", "Z045", "Z048", "Z073", "Z103", "Z112", "Z130"]


async def gate(*, messages, max_tokens=512, **_kw):
    budget = max(int(max_tokens) * 4, 16384)
    system, chat = "", []
    for m in messages:
        if m.get("role") == "system":
            system = str(m.get("content", ""))
        else:
            chat.append({"role": m["role"], "content": m.get("content", "")})
    body = {"model": "glm-5.3-flash", "max_tokens": budget, "temperature": 0.0, "messages": chat}
    if system:
        body["system"] = system
    async with httpx.AsyncClient(trust_env=False, timeout=300.0) as c:
        r = await c.post(f"{BASE}/v1/messages",
                         headers={"x-api-key": KEY, "anthropic-version": "2023-06-01"}, json=body)
    data = r.json()
    text = "".join(b.get("text", "") for b in data.get("content", [])
                   if isinstance(b, dict) and b.get("type") == "text")
    if not text.strip():
        raise RuntimeError("empty")
    return text


async def main():
    pool = json.loads((W / "frozen_pool_plan50.json").read_text(encoding="utf-8"))["cases"]
    out = {}
    for qid in QIDS:
        case = pool[qid]
        pairs = [(f"c{i}", t) for i, t in enumerate(case["candidates"][:4])]
        if not pairs:
            continue
        runs = []
        for rep in range(3):
            t0 = time.perf_counter()
            err = ""
            try:
                res = await _llm_answerability_judge(case["query"], pairs, cfg=CFG, llm_call=gate)
                n = None if res is None else len(res)
            except Exception as exc:
                n, err = None, f"{type(exc).__name__}: {str(exc)[:80]}"
            dt = round(time.perf_counter() - t0, 1)
            runs.append({"seconds": dt, "approved_n": n, "error": err})
            print(f"{qid} rep{rep+1}: {dt}s n={n} err={err}", flush=True)
        out[qid] = runs
    secs = sorted(r["seconds"] for runs in out.values() for r in runs)
    summary = {
        "n": len(secs),
        "p50": secs[len(secs) // 2] if secs else None,
        "p90": secs[min(len(secs) - 1, int(len(secs) * 0.9))] if secs else None,
        "max": max(secs) if secs else None,
        "over90": sum(1 for s in secs if s > 90),
        "over120": sum(1 for s in secs if s > 120),
        "over150": sum(1 for s in secs if s > 150),
    }
    (OUT).write_text(json.dumps({"summary": summary, "runs": out}, ensure_ascii=False, indent=1), encoding="utf-8")
    print("SUMMARY", json.dumps(summary), flush=True)


asyncio.run(main())
