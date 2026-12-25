# -*- coding: utf-8 -*-
"""plan/41 Part A 护栏 2：Z081/Z145 放行差异核对。

对两题各跑一次真实召回并捕获判定输入（messages），打印候选列表，
用于判断 p109_b 中 v0/v3 放行下标差异是"相关卡"还是"无关卡"。
输出：frozen/work/gate_release_diff_probe.json
"""
import asyncio
import io
import json
import os
import re
import sys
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
OUT = W / "gate_release_diff_probe.json"

for line in (ROOT / ".env").read_text(encoding="utf-8").splitlines():
    m = re.match(r"^(ARK_[A-Z_]+|MEMORY_QDRANT_URL|QDRANT_API_KEY)=(.*)$", line.strip())
    if m:
        os.environ.setdefault(m.group(1), m.group(2).strip())

v8 = json.loads((W / "frozen_set_v8.json").read_text(encoding="utf-8"))["queries"]
META = {q["id"]: q for q in v8}
TARGETS = ["Z081", "Z145"]


async def main():
    captured: list[list[dict]] = []

    async def capture_only(*, messages, **_kwargs):
        captured.append(messages)
        return "[0]"  # 让产品链继续往下走；本探针只看输入

    class OllamaEmbeddings:
        def embed_query(self, text):
            with httpx.Client(trust_env=False, timeout=60.0) as c:
                r = c.post("http://127.0.0.1:11434/api/embed", json={"model": "bge-m3-cpu", "input": text})
                r.raise_for_status()
                return r.json()["embeddings"][0]

    manager = EpisodicMemoryManager(
        store=QdrantEpisodicStore(collection_name="gptr_memory_eval_v4_expanded2", vector_size=1024),
        embeddings=OllamaEmbeddings(), scope="mem-v3", embedding_model="ollama:bge-m3",
        rerank=RerankClient(base_url="http://127.0.0.1:8081"), rerank_min_score=2.8,
        year_gate=True, llm_gate=True, llm_gate_call=capture_only,
        gate_cfg=SimpleNamespace(fast_llm_model="glm-5.3-flash", fast_llm_provider="ark-anthropic", llm_kwargs={}),
        top_k=3, token_budget=2000, selector_enabled=False,
        partial_fallback=False, judge_fail_closed=False,
        multifact_coverage=True, combination_check=True, freeze_usage=True,
    )

    out = {}
    for qid in TARGETS:
        captured.clear()
        q = META[qid]["q"]
        try:
            await manager.recall(q)
        except Exception as exc:
            print(f"{qid} recall err: {exc}")
        entry = {"query": q, "evidence": META[qid]["evidence"], "calls": []}
        for messages in captured:
            user = next((m["content"] for m in messages if m.get("role") == "user"), "")
            cands = re.findall(r"^\[(\d+)\] (.*)$", str(user), re.MULTILINE)
            entry["calls"].append({
                "candidates": [{"index": int(i), "text": t[:120]} for i, t in cands],
            })
        out[qid] = entry
        print(f"== {qid} evidence={META[qid]['evidence']} calls={len(captured)}")
        for ci, call in enumerate(entry["calls"]):
            print(f" call{ci}: {len(call['candidates'])} candidates")
            for c in call["candidates"]:
                print(f"   [{c['index']}] {c['text'][:90]}")
    OUT.write_text(json.dumps(out, ensure_ascii=False, indent=1), encoding="utf-8")


asyncio.run(main())
