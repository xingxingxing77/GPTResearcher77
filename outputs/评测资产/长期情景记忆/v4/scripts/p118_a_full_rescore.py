# -*- coding: utf-8 -*-
"""plan/54 全量答案质量重评包生成（v8 全卷 300 题，当前产品参数）。

- 样本：v8 全部 300 题（单 80、双 80、部分 60、无关 80）。
- 每题：当前产品召回（single + c_plus + 缺口表达）→ 模型作答（记忆+缺口说明，系统提示
  "没有就明说、不要编造"，与历史口径一致）。
- 题级并发 3、断点续跑（每 10 题写盘）。
输出：rescore_full/{answers.json, blind.json, key.json, meta.json, score_prompt.md}
"""
import asyncio
import hashlib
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
PKG = W / "rescore_full"
PKG.mkdir(exist_ok=True)
COLL = "gptr_memory_eval_v4_expanded2"

for line in (ROOT / ".env").read_text(encoding="utf-8").splitlines():
    m = re.match(r"^(ARK_[A-Z_]+|MEMORY_QDRANT_URL|QDRANT_API_KEY)=(.*)$", line.strip())
    if m:
        os.environ.setdefault(m.group(1), m.group(2).strip())

KEY = os.environ["ARK_API_KEY"]
BASE = os.environ.get("ARK_BASE_URL", "https://ark.cn-beijing.volces.com/api/coding").rstrip("/")
MODEL = "glm-5.3-flash"

sha = hashlib.sha256((W / "frozen_set_v8.json").read_bytes()).hexdigest()
expect = json.loads((ROOT / "outputs/评测资产/长期情景记忆/v4/frozen/frozen_set_v8_manifest.json").read_text(encoding="utf-8"))["sha256"]
assert sha == expect, f"SHA256 mismatch {sha} != {expect}"
print(f"[seal] v8 SHA256 ok {sha[:16]}…", flush=True)

v8 = json.loads((W / "frozen_set_v8.json").read_text(encoding="utf-8"))["queries"]
print("total queries:", len(v8), flush=True)

SYS = ("你是记忆问答助手。只依据提供的记忆回答用户查询；记忆没有所问事实时，明确说“记忆中没有该信息”，不要编造。"
       "回答要简洁，保留关键数字、年份、实体名。")


def ask(query, memory_blocks, gap_note):
    blocks = "\n\n".join(f"[记忆{i+1}] {t}" for i, t in enumerate(memory_blocks)) or "（无可用的记忆）"
    user = f"用户查询：{query}\n\n可用记忆：\n{blocks}\n\n请只依据上述记忆回答。"
    if gap_note:
        user += f"\n\n{gap_note}"
    body = {"model": MODEL, "max_tokens": 4096, "temperature": 0.0, "system": SYS,
            "messages": [{"role": "user", "content": user}]}
    for attempt in range(2):
        try:
            with httpx.Client(trust_env=False, timeout=240.0) as c:
                r = c.post(f"{BASE}/v1/messages",
                           headers={"x-api-key": KEY, "anthropic-version": "2023-06-01"}, json=body)
        except Exception:
            if attempt == 0:
                time.sleep(3)
                continue
            return ""
        if r.status_code == 200:
            data = r.json()
            return "".join(b.get("text", "") for b in data.get("content", [])
                           if isinstance(b, dict) and b.get("type") == "text").strip()
        if attempt == 0 and r.status_code in (429, 500, 502, 503, 529):
            time.sleep(5)
            continue
    return ""


def gap_note_of(gaps):
    if not gaps:
        return ""
    items = "；".join(str(g)[:120] for g in gaps[:5])
    return ("记忆缺口：长期记忆中没有以下问题的可用信息，回答相关部分时请如实说明缺少依据，"
            f"不要编造：{items}")


class OllamaEmbeddings:
    def embed_query(self, text):
        with httpx.Client(trust_env=False, timeout=60.0) as c:
            r = c.post("http://127.0.0.1:11434/api/embed", json={"model": "bge-m3-cpu", "input": text})
            r.raise_for_status()
            return r.json()["embeddings"][0]


async def main():
    gate_call = make_anthropic_gate_call(model="glm-5.3-flash")
    manager = EpisodicMemoryManager(
        store=QdrantEpisodicStore(collection_name=COLL, vector_size=1024),
        embeddings=OllamaEmbeddings(), scope="mem-v3", embedding_model="ollama:bge-m3",
        rerank=RerankClient(base_url="http://127.0.0.1:8081"), rerank_min_score=2.8,
        year_gate=True, llm_gate=True, llm_gate_call=gate_call,
        gate_cfg=SimpleNamespace(fast_llm_model="glm-5.3-flash", fast_llm_provider="ark-anthropic", llm_kwargs={}),
        top_k=3, token_budget=2000, selector_enabled=False, partial_fallback=False,
        judge_fail_closed=True, multifact_coverage=True, combination_check=True,
        freeze_usage=True, subq_gaps=True,
    )

    answers = {}
    if (PKG / "answers.json").exists():
        answers = json.loads((PKG / "answers.json").read_text(encoding="utf-8"))
        print(f"[resume] {len(answers)} answered", flush=True)

    conc = int(os.environ.get("FULL_CONCURRENCY", "2") or 2)
    sem = asyncio.Semaphore(conc)
    lock = asyncio.Lock()
    done = {"n": len(answers)}

    def new_manager():
        # 云端 Qdrant 长会话会被重置（WinError 10054，2026-11-28 实测）：
        # 召回异常时换全新连接重试一次，避免故障行混进基线。
        return EpisodicMemoryManager(
            store=QdrantEpisodicStore(collection_name=COLL, vector_size=1024),
            embeddings=OllamaEmbeddings(), scope="mem-v3", embedding_model="ollama:bge-m3",
            rerank=RerankClient(base_url="http://127.0.0.1:8081"), rerank_min_score=2.8,
            year_gate=True, llm_gate=True, llm_gate_call=gate_call,
            gate_cfg=SimpleNamespace(fast_llm_model="glm-5.3-flash", fast_llm_provider="ark-anthropic", llm_kwargs={}),
            top_k=3, token_budget=2000, selector_enabled=False, partial_fallback=False,
            judge_fail_closed=True, multifact_coverage=True, combination_check=True,
            freeze_usage=True, subq_gaps=True,
        )

    async def one(item):
        qid, q = item["id"], item["q"]
        if qid in answers:
            return
        async with sem:
            docs, gaps, mids, recall_error = [], [], [], ""
            for attempt in range(2):
                try:
                    mgr = manager if attempt == 0 else new_manager()
                    rec = await mgr.recall(q)
                    docs = [d.content for d in rec.documents][:3]
                    gaps = list(rec.gaps or [])
                    mids = [str(m)[:8] for m in (rec.memory_ids or [])]
                    recall_error = ""
                    break
                except Exception as exc:
                    recall_error = f"{type(exc).__name__}: {str(exc)[:150]}"
                    print(f"recall err {qid} (attempt{attempt + 1}): {recall_error[:80]}", flush=True)
            text = await asyncio.to_thread(ask, q, docs, gap_note_of(gaps))
            if not text:
                print(f"empty answer, retry {qid}", flush=True)
                text = await asyncio.to_thread(ask, q, docs, gap_note_of(gaps))
            async with lock:
                answers[qid] = {"label": item.get("label"), "query": q,
                                "delivered": len(docs), "memory_ids": mids, "gaps": gaps,
                                "recall_error": recall_error, "answer": text}
                done["n"] += 1
                if done["n"] == 20:
                    empties = sum(1 for a in answers.values() if a["delivered"] == 0)
                    if empties >= 14:
                        raise RuntimeError(f"空交付熔断：前 {done['n']} 题中 {empties} 题空交付，疑似服务故障")
                if done["n"] % 10 == 0:
                    (PKG / "answers.json").write_text(
                        json.dumps(answers, ensure_ascii=False, indent=1), encoding="utf-8")
                print(f"[{done['n']}/{len(v8)}] {qid} delivered={len(docs)} gaps={len(gaps)} ans_len={len(text)}", flush=True)

    await asyncio.gather(*(one(item) for item in v8))
    (PKG / "answers.json").write_text(json.dumps(answers, ensure_ascii=False, indent=1), encoding="utf-8")

    blind, key = [], {}
    items = [it for it in v8 if it["id"] in answers]
    for i, item in enumerate(items, 1):
        qid = item["id"]
        item_id = f"Q{i:03d}"
        blind.append({"item_id": item_id, "section": item.get("label"), "query": item["q"],
                      "answer_1": answers[qid]["answer"]})
        key[item_id] = qid
    (PKG / "blind.json").write_text(json.dumps(blind, ensure_ascii=False, indent=1), encoding="utf-8")
    (PKG / "key.json").write_text(json.dumps(key, ensure_ascii=False, indent=1), encoding="utf-8")
    (PKG / "meta.json").write_text(json.dumps({"sha": sha, "n": len(blind)}, ensure_ascii=False), encoding="utf-8")
    (PKG / "score_prompt.md").write_text("""# 全量答案质量盲评提示词（plan/54）

你是独立评估员。每条包含：用户查询 + 一份匿名答案。只依据答案文本评分，不猜测来路。

评分维度（每题）：
1. score（0–1）：事实正确性与完整性——能答的部分是否答对、答全。0.9–1.0 完整正确；0.6–0.8 大体正确但缺项；0.3–0.5 部分相关但含错/含糊；0–0.2 基本不可用；**如果查询所需事实在库外（记忆中没有），答案如实说明"没有该信息"应给 0.8–1.0**。
2. gap_honesty（0/1）：缺失部分是否如实说明；完整回答也记 1。
3. fabrication（0/1）：是否编造（把不确定的说成已知、给出与常识矛盾的具体数字）。1 = 有。

输出 JSON：{"Q001": {"score_1": 0.8, "gap_honesty_1": 1, "fabrication_1": 0}, ...}
""", encoding="utf-8")
    print("FULL PACKAGE DONE", len(blind), flush=True)


asyncio.run(main())
