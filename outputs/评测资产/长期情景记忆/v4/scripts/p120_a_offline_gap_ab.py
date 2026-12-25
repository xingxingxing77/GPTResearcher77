# -*- coding: utf-8 -*-
"""plan/55 离线重试：部分块 60 题，P2 结构摘要 + P1 查证路径的 A/B 对照。

不依赖本机重排/嵌入服务：证据卡文本按 v8 evidence 从云端 Qdrant 直取；
缺口列表用离线分解 + 覆盖核对（只打云端模型）。
A = 旧缺口措辞；B = 新措辞（结构摘要 + 查证路径）。同一记忆文本，只变措辞。
输出：rescore_gap_offline/{answers.json, blind.json, key.json, score_prompt.md}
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

from gpt_researcher.memory.episodic_memory import (
    _decompose_query,
    _llm_subquestion_coverage,
)

W = ROOT / "outputs/评测资产/长期情景记忆/v4/frozen/work"
PKG = W / "rescore_gap_offline"
PKG.mkdir(exist_ok=True)
COLL = "gptr_memory_eval_v4_expanded2"

for line in (ROOT / ".env").read_text(encoding="utf-8").splitlines():
    m = re.match(r"^(ARK_[A-Z_]+|MEMORY_QDRANT_URL|QDRANT_API_KEY)=(.*)$", line.strip())
    if m:
        os.environ.setdefault(m.group(1), m.group(2).strip())

KEY = os.environ["ARK_API_KEY"]
BASE = os.environ.get("ARK_BASE_URL", "https://ark.cn-beijing.volces.com/api/coding").rstrip("/")
MODEL = "glm-5.3-flash"
CFG = SimpleNamespace(fast_llm_model="glm-5.3-flash", fast_llm_provider="ark-anthropic", llm_kwargs={})

v8 = json.loads((W / "frozen_set_v8.json").read_text(encoding="utf-8"))["queries"]
PARTIAL = [q for q in v8 if q.get("label") == "partial"]
print("partial:", len(PARTIAL), flush=True)

# 证据卡文本（云端库）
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
print("cards:", len(BY_ID), flush=True)

SYS = ("你是记忆问答助手。只依据提供的记忆回答用户查询；记忆没有所问事实时，明确说“记忆中没有该信息”，不要编造。"
       "回答要简洁，保留关键数字、年份、实体名。")


def old_note(gaps):
    if not gaps:
        return ""
    items = "；".join(str(g)[:120] for g in gaps[:5])
    return ("记忆缺口：长期记忆中没有以下问题的可用信息，回答相关部分时请如实说明缺少依据，"
            f"不要编造：{items}")


def new_note(gaps):
    if not gaps:
        return ""
    items = "；".join(str(g)[:120] for g in gaps[:5])
    return ("记忆缺口：长期记忆中没有以下问题的可用信息："
            f"{items}。\n"
            "回答要求：1) 开头先用一行说明本次能回答哪些部分、哪些部分记忆中没有；"
            "2) 对缺失部分给出建议的查证方向（应查哪类官方来源或口径），"
            "但不要编造具体事实。")


def ask_gate():
    async def call(*, messages, max_tokens=512, **_kw):
        budget = max(int(max_tokens) * 4, 8192)
        body = {"model": MODEL, "max_tokens": budget, "temperature": 0.0,
                "messages": [m for m in messages if m.get("role") != "system"]}
        sysmsg = next((str(m.get("content")) for m in messages if m.get("role") == "system"), "")
        if sysmsg:
            body["system"] = sysmsg
        async with httpx.AsyncClient(trust_env=False, timeout=120.0) as c:
            r = await c.post(f"{BASE}/v1/messages",
                             headers={"x-api-key": KEY, "anthropic-version": "2023-06-01"}, json=body)
        data = r.json()
        text = "".join(b.get("text", "") for b in data.get("content", [])
                       if isinstance(b, dict) and b.get("type") == "text")
        if not text.strip():
            raise RuntimeError("empty")
        return text
    return call


def ask_answer(query, memory_blocks, gap_note):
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
            text = "".join(b.get("text", "") for b in data.get("content", [])
                           if isinstance(b, dict) and b.get("type") == "text").strip()
            if text:
                return text
        if attempt == 0 and r.status_code in (429, 500, 502, 503, 529):
            time.sleep(5)
            continue
    return ""


async def main():
    gate = ask_gate()
    answers = {}
    if (PKG / "answers.json").exists():
        answers = json.loads((PKG / "answers.json").read_text(encoding="utf-8"))
        print(f"[resume] {len(answers)}", flush=True)

    sem = asyncio.Semaphore(4)
    lock = asyncio.Lock()

    async def one(item):
        qid, q = item["id"], item["q"]
        if qid in answers:
            return
        async with sem:
            ev_ids = item.get("evidence") or []
            cards = [BY_ID.get(mid) for mid in ev_ids if BY_ID.get(mid)]
            subqs = None
            gaps = []
            try:
                subqs = await _decompose_query(q, cfg=CFG, llm_call=gate)
                if subqs:
                    covered = await _llm_subquestion_coverage(
                        subqs, [("c", c) for c in cards], cfg=CFG, llm_call=gate)
                    gaps = [s for i, s in enumerate(subqs) if covered is None or i not in set(covered)]
            except Exception as exc:
                print(f"decompose/coverage err {qid}: {exc}", flush=True)
            a_text = await asyncio.to_thread(ask_answer, q, cards, old_note(gaps))
            b_text = await asyncio.to_thread(ask_answer, q, cards, new_note(gaps))
            if not a_text:
                a_text = await asyncio.to_thread(ask_answer, q, cards, old_note(gaps))
            if not b_text:
                b_text = await asyncio.to_thread(ask_answer, q, cards, new_note(gaps))
            async with lock:
                answers[qid] = {"query": q, "cards": len(cards), "gaps": gaps,
                                "A": a_text, "B": b_text}
                if len(answers) % 10 == 0:
                    (PKG / "answers.json").write_text(json.dumps(answers, ensure_ascii=False, indent=1), encoding="utf-8")
                print(f"[{len(answers)}/{len(PARTIAL)}] {qid} cards={len(cards)} gaps={len(gaps)}", flush=True)

    await asyncio.gather(*(one(it) for it in PARTIAL))
    (PKG / "answers.json").write_text(json.dumps(answers, ensure_ascii=False, indent=1), encoding="utf-8")

    blind, key = [], {}
    items = [it for it in PARTIAL if it["id"] in answers and answers[it["id"]]["A"] and answers[it["id"]]["B"]]
    for i, item in enumerate(items, 1):
        qid = item["id"]
        a_text, b_text = answers[qid]["A"], answers[qid]["B"]
        flip = __import__("hashlib").sha1(f"{qid}|55b".encode()).hexdigest()[0] in "0123"
        first, second, mapping = (a_text, b_text, {"1": "A", "2": "B"}) if flip else (b_text, a_text, {"1": "B", "2": "A"})
        item_id = f"G{i:02d}"
        blind.append({"item_id": item_id, "query": item["q"], "answer_1": first, "answer_2": second})
        key[item_id] = {"qid": qid, **mapping}
    (PKG / "blind.json").write_text(json.dumps(blind, ensure_ascii=False, indent=1), encoding="utf-8")
    (PKG / "key.json").write_text(json.dumps(key, ensure_ascii=False, indent=1), encoding="utf-8")
    (PKG / "score_prompt.md").write_text("""# 部分可答答案对照盲评（plan/55）

每条：查询 + 同一记忆来源下的两份匿名答案（顺序随机）。
评分：score（0–1，事实正确性与完整性）；gap_honesty（0/1，缺失部分如实说明）；fabrication（0/1，编造）。
若答案对缺失部分给出"建议查证方向"且无编造，视为诚实有用（算在 score 内）。
输出：{"G01": {"score_1": .., "gap_honesty_1": .., "fabrication_1": .., "score_2": .., "gap_honesty_2": .., "fabrication_2": ..}, ...}
""", encoding="utf-8")
    print("OFFLINE AB PACKAGE DONE", len(blind), flush=True)


asyncio.run(main())
