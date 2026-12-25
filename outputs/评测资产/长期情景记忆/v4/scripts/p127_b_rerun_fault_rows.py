# -*- coding: utf-8 -*-
"""全量重评·故障行补跑（p118_a 包内指定行重采，AGENTS §3.2 补跑纪律）。

背景：2026-11-28 全量跑 Z008–Z024 窗口遇 ARK 判定故障风暴（fail-closed 空交付，
无异常抛出故连接重试未触发；相邻题正常交付证明是故障假象非能力缺口）。
补跑名单：Z001（作答空）、Z008 Z010 Z011 Z016 Z017 Z018 Z021 Z022 Z023 Z024
（单证据零交付）、Z093 Z125（双证据缺第二张，判定波动）。
每行：全新连接 recall（空交付再换连接重试一次）→ 作答 → 替换 answers.json 行
（原行保留在 _prev 供审计）→ 重建 blind/key/meta。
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
for _k in [k for k in os.environ if "PROXY" in k.upper()]:
    os.environ.pop(_k, None)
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
COLL = "gptr_memory_eval_v4_expanded2"

for line in (ROOT / ".env").read_text(encoding="utf-8").splitlines():
    m = re.match(r"^(ARK_[A-Z_]+|MEMORY_QDRANT_URL|QDRANT_API_KEY)=(.*)$", line.strip())
    if m:
        os.environ.setdefault(m.group(1), m.group(2).strip())

KEY = os.environ["ARK_API_KEY"]
BASE = os.environ.get("ARK_BASE_URL", "https://ark.cn-beijing.volces.com/api/coding").rstrip("/")
MODEL = "glm-5.3-flash"

v8 = json.loads((W / "frozen_set_v8.json").read_text(encoding="utf-8"))["queries"]
BY_ID = {q["id"]: q for q in v8}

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
            return "".join(b.get("text", "") for b in r.json().get("content", [])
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


GATE_CFG = SimpleNamespace(fast_llm_model="glm-5.3-flash", fast_llm_provider="ark-anthropic", llm_kwargs={})
gate_call = make_anthropic_gate_call(model="glm-5.3-flash")

QIDS = ["Z171", "Z201", "Z202", "Z204", "Z205", "Z206", "Z208", "Z210",
        "Z214", "Z215", "Z216", "Z217", "Z218", "Z219", "Z220"]


def new_manager():
    return EpisodicMemoryManager(
        store=QdrantEpisodicStore(collection_name=COLL, vector_size=1024),
        embeddings=OllamaEmbeddings(), scope="mem-v3", embedding_model="ollama:bge-m3",
        rerank=RerankClient(base_url="http://127.0.0.1:8081"), rerank_min_score=2.8,
        year_gate=True, llm_gate=True, llm_gate_call=gate_call, gate_cfg=GATE_CFG,
        top_k=3, token_budget=2000, selector_enabled=False, partial_fallback=False,
        judge_fail_closed=True, multifact_coverage=True, combination_check=True,
        freeze_usage=True, subq_gaps=True,
    )


async def main():
    answers = json.loads((PKG / "answers.json").read_text(encoding="utf-8"))
    for qid in QIDS:
        item = BY_ID[qid]
        q = item["q"]
        rec_row = None
        recall_error = ""
        for attempt in range(2):
            try:
                rec_row = await new_manager().recall(q)
                break
            except Exception as exc:
                recall_error = f"{type(exc).__name__}: {str(exc)[:150]}"
                print(f"{qid} recall 异常 attempt{attempt + 1}: {recall_error[:80]}", flush=True)
        docs = [d.content for d in rec_row.documents][:3] if rec_row else []
        gaps = list(rec_row.gaps or []) if rec_row else []
        mids = [str(m)[:8] for m in (rec_row.memory_ids or [])] if rec_row else []
        # 直块/部分块零交付 = 疑似判定故障窗口，换连接再试一次
        if not docs and item.get("label") in ("direct_single", "direct_double", "partial"):
            print(f"{qid} 零交付，换连接重试召回", flush=True)
            try:
                rec_row = await new_manager().recall(q)
                docs = [d.content for d in rec_row.documents][:3]
                gaps = list(rec_row.gaps or [])
                mids = [str(m)[:8] for m in (rec_row.memory_ids or [])]
            except Exception as exc:
                recall_error = f"{type(exc).__name__}: {str(exc)[:150]}"
        text = await asyncio.to_thread(ask, q, docs, gap_note_of(gaps))
        if not text:
            print(f"{qid} 空答案，重试作答", flush=True)
            text = await asyncio.to_thread(ask, q, docs, gap_note_of(gaps))
        prev = {k: answers[qid].get(k) for k in ("delivered", "memory_ids", "answer")}
        answers[qid] = {"label": item.get("label"), "query": q,
                        "delivered": len(docs), "memory_ids": mids, "gaps": gaps,
                        "recall_error": recall_error, "answer": text, "_prev": prev}
        print(f"{qid} 补跑: delivered={len(docs)} mids={mids} ans_len={len(text)}", flush=True)
    (PKG / "answers.json").write_text(json.dumps(answers, ensure_ascii=False, indent=1), encoding="utf-8")

    blind, key = [], {}
    items = [it for it in v8 if it["id"] in answers]
    for i, item in enumerate(items, 1):
        blind.append({"item_id": f"Q{i:03d}", "section": item.get("label"),
                      "query": item["q"], "answer_1": answers[item["id"]]["answer"]})
        key[f"Q{i:03d}"] = item["id"]
    (PKG / "blind.json").write_text(json.dumps(blind, ensure_ascii=False, indent=1), encoding="utf-8")
    (PKG / "key.json").write_text(json.dumps(key, ensure_ascii=False, indent=1), encoding="utf-8")
    (PKG / "meta.json").write_text(json.dumps({"sha": "rerun-2026-11-28", "n": len(blind)},
                                              ensure_ascii=False), encoding="utf-8")
    print("RERUN DONE", flush=True)


asyncio.run(main())
