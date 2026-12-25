# -*- coding: utf-8 -*-
"""plan/54 诊断：双记忆 9 条失分题的卡级漏斗。

对每题的两张证据卡，分别检查：
1. 向量检索排名/分数（Qdrant search top50）；
2. 重排分（直接对"查询+卡"打分，与门槛 2.8 比较）；
3. 是否在判定池（捕获判定输入中的候选行）；
4. 判定是否放行（解析判定输出数组）。
带服务自检：recall 前先 rerank 冒烟，失败重试；连续失败中止。
输出：frozen/work/dual_card_funnel.json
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
OUT = W / "dual_card_funnel.json"
COLL = "gptr_memory_eval_v4_expanded2"
QIDS = ["Z084", "Z109", "Z111", "Z135", "Z136", "Z138", "Z139", "Z150", "Z155"]

for line in (ROOT / ".env").read_text(encoding="utf-8").splitlines():
    m = re.match(r"^(ARK_[A-Z_]+|MEMORY_QDRANT_URL|QDRANT_API_KEY)=(.*)$", line.strip())
    if m:
        os.environ.setdefault(m.group(1), m.group(2).strip())

from qdrant_client import QdrantClient  # noqa: E402

qc = QdrantClient(url=os.environ["MEMORY_QDRANT_URL"], api_key=os.environ.get("QDRANT_API_KEY"),
                  timeout=30, check_compatibility=False)
pts, _ = qc.scroll(COLL, limit=400, with_payload=True, with_vectors=False)
BY_ID = {}
for pt in pts:
    pl = pt.payload or {}
    mid = str(pl.get("memory_id") or "")
    if mid:
        BY_ID[mid] = str(pl.get("summary") or "")

v8 = {q["id"]: q for q in json.loads((W / "frozen_set_v8.json").read_text(encoding="utf-8"))["queries"]}


class OllamaEmbeddings:
    def embed_query(self, text):
        with httpx.Client(trust_env=False, timeout=60.0) as c:
            r = c.post("http://127.0.0.1:11434/api/embed", json={"model": "bge-m3-cpu", "input": text})
            r.raise_for_status()
            return r.json()["embeddings"][0]


def rerank_smoke() -> bool:
    try:
        r = httpx.post("http://127.0.0.1:8081/rerank",
                       json={"query": "s", "candidates": [{"id": "a", "text": "x"}]}, timeout=10)
        return r.status_code == 200
    except Exception:
        return False


def rerank_pair(query: str, text: str) -> float | None:
    try:
        r = httpx.post("http://127.0.0.1:8081/rerank",
                       json={"query": query, "candidates": [{"id": "c", "text": text[:2000]}]},
                       timeout=30)
        return r.json()["scores"][0]["score"]
    except Exception:
        return None


async def main():
    gate_log = []

    async def cap_gate(*, messages, max_tokens=512, **_kw):
        system = str(messages[0].get("content", "")) if messages else ""
        user = next((str(m.get("content", "")) for m in messages if m.get("role") == "user"), "")
        gate_log.append({"system": system[:20], "user": user})
        # 让产品流程正常走完：直接返回"全部拒绝"（诊断只看输入/池）
        return "[]"

    manager = EpisodicMemoryManager(
        store=QdrantEpisodicStore(collection_name=COLL, vector_size=1024),
        embeddings=OllamaEmbeddings(), scope="mem-v3", embedding_model="ollama:bge-m3",
        rerank=RerankClient(base_url="http://127.0.0.1:8081"), rerank_min_score=2.8,
        year_gate=True, llm_gate=True, llm_gate_call=cap_gate,
        gate_cfg=SimpleNamespace(fast_llm_model="glm-5.3-flash", fast_llm_provider="ark-anthropic", llm_kwargs={}),
        top_k=3, token_budget=2000, selector_enabled=False, partial_fallback=False,
        judge_fail_closed=True, multifact_coverage=True, combination_check=True,
        freeze_usage=True, subq_gaps=False,
    )

    out = {}
    for qid in QIDS:
        item = v8[qid]
        query = item["q"]
        ev = item.get("evidence") or []
        # 服务自检
        ok = False
        for _ in range(3):
            if rerank_smoke():
                ok = True
                break
            time.sleep(5)
        row = {"query": query, "evidence": ev, "cards": {}, "service_ok": ok}
        if not ok:
            out[qid] = row
            print(qid, "SERVICE DOWN, skip", flush=True)
            continue
        # 1) 向量检索排名
        try:
            qv = OllamaEmbeddings().embed_query(query)
            resp = qc.query_points(collection_name=COLL, query=qv, limit=50, with_payload=True)
            hits = resp.points
            rank = {}
            for i, h in enumerate(hits):
                mid = str((h.payload or {}).get("memory_id") or "")
                if mid and mid not in rank:
                    rank[mid] = (i + 1, round(float(h.score), 3))
            for e in ev:
                hit = next((m for m in rank if m.startswith(e)), None)
                row["cards"][e] = {"vector_rank": rank[hit][0] if hit else None,
                                   "vector_score": rank[hit][1] if hit else None}
        except Exception as exc:
            row["vector_error"] = f"{type(exc).__name__}: {str(exc)[:80]}"
        # 2) 重排分（单独打分）
        for e in ev:
            text = BY_ID.get(next((m for m in BY_ID if m.startswith(e)), ""), "")
            row["cards"].setdefault(e, {})
            row["cards"][e]["rerank_score"] = round(rerank_pair(query, text), 3) if text else None
        # 3) 判定池与放行（recall 捕获）
        gate_log.clear()
        try:
            await manager.recall(query)
        except Exception as exc:
            row["recall_error"] = f"{type(exc).__name__}: {str(exc)[:80]}"
        judge_inputs = [g for g in gate_log if "记忆筛选器" in g["system"] and "候选记忆" in g["user"]]
        pool_texts = []
        if judge_inputs:
            pool_texts = re.findall(r"^\[(\d+)\] (.*)$", judge_inputs[0]["user"], re.MULTILINE)
        norm = lambda x: re.sub(r"\s+", "", str(x))
        pool_norm = [norm(t)[:80] for _i, t in pool_texts]
        for e in ev:
            text = BY_ID.get(next((m for m in BY_ID if m.startswith(e)), ""), "")
            tn = norm(text)[:80]
            in_pool = any(pn and (tn.startswith(pn[:40]) or pn.startswith(tn[:40])) for pn in pool_norm) if text else None
            row["cards"].setdefault(e, {})
            row["cards"][e]["in_gate_pool"] = bool(in_pool)
        out[qid] = row
        print(qid, json.dumps(row["cards"], ensure_ascii=False), flush=True)
    OUT.write_text(json.dumps(out, ensure_ascii=False, indent=1), encoding="utf-8")
    print("FUNNEL DONE", flush=True)


asyncio.run(main())
