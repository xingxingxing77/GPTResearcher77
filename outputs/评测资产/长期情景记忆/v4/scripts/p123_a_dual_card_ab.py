# -*- coding: utf-8 -*-
"""plan/56 验证：双记忆"第二张卡"的答案价值（A=仅第一张 / B=两张）。

离线（证据卡从云端库直取，答案只打云端模型）。
样本：9 条失分题 + 11 条随机双记忆（排除已含）。
输出：rescore_dual/{answers.json, blind.json, key.json, score_prompt.md}
"""
import asyncio
import hashlib
import io
import json
import os
import random
import re
import sys
import time
from pathlib import Path

sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding="utf-8", line_buffering=True)
os.environ["NO_PROXY"] = "localhost,127.0.0.1,::1"
ROOT = Path(r"E:\GPT Researcher")
sys.path.insert(0, str(ROOT))

import httpx

W = ROOT / "outputs/评测资产/长期情景记忆/v4/frozen/work"
PKG = W / "rescore_dual"
PKG.mkdir(exist_ok=True)
COLL = "gptr_memory_eval_v4_expanded2"
LOST = ["Z084", "Z109", "Z111", "Z135", "Z136", "Z138", "Z139", "Z150", "Z155"]

for line in (ROOT / ".env").read_text(encoding="utf-8").splitlines():
    m = re.match(r"^(ARK_[A-Z_]+|MEMORY_QDRANT_URL|QDRANT_API_KEY)=(.*)$", line.strip())
    if m:
        os.environ.setdefault(m.group(1), m.group(2).strip())

KEY = os.environ["ARK_API_KEY"]
BASE = os.environ.get("ARK_BASE_URL", "https://ark.cn-beijing.volces.com/api/coding").rstrip("/")
MODEL = "glm-5.3-flash"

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
DOUBLE = [q for q in v8.values() if q.get("label") == "direct_double" and q["id"] not in LOST]
rng = random.Random(20261127)
SAMPLE = [v8[q] for q in LOST] + rng.sample(DOUBLE, 11)
print("sample:", len(SAMPLE), flush=True)

SYS = ("你是记忆问答助手。只依据提供的记忆回答用户查询；记忆没有所问事实时，明确说“记忆中没有该信息”，不要编造。"
       "回答要简洁，保留关键数字、年份、实体名。")


def ask(query, blocks):
    text_blocks = "\n\n".join(f"[记忆{i+1}] {t}" for i, t in enumerate(blocks)) or "（无可用的记忆）"
    user = f"用户查询：{query}\n\n可用记忆：\n{text_blocks}\n\n请只依据上述记忆回答。"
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
            t = "".join(b.get("text", "") for b in data.get("content", [])
                        if isinstance(b, dict) and b.get("type") == "text").strip()
            if t:
                return t
        if attempt == 0 and r.status_code in (429, 500, 502, 503, 529):
            time.sleep(5)
            continue
    return ""


async def main():
    answers = {}
    sem = asyncio.Semaphore(4)
    lock = asyncio.Lock()

    async def one(item):
        qid, q = item["id"], item["q"]
        if qid in answers:
            return
        ev = item.get("evidence") or []
        cards = [BY_ID.get(next((m for m in BY_ID if m.startswith(e)), ""), "") for e in ev]
        cards = [c for c in cards if c]
        async with sem:
            if len(cards) < 2:
                print(f"skip {qid}: cards={len(cards)}", flush=True)
                return
            a_text = await asyncio.to_thread(ask, q, cards[:1])
            b_text = await asyncio.to_thread(ask, q, cards[:2])
            if not a_text:
                a_text = await asyncio.to_thread(ask, q, cards[:1])
            if not b_text:
                b_text = await asyncio.to_thread(ask, q, cards[:2])
            async with lock:
                answers[qid] = {"query": q, "A": a_text, "B": b_text}
                print(f"[{len(answers)}/{len(SAMPLE)}] {qid} cards={len(cards)}", flush=True)

    await asyncio.gather(*(one(it) for it in SAMPLE))
    (PKG / "answers.json").write_text(json.dumps(answers, ensure_ascii=False, indent=1), encoding="utf-8")

    items = [it for it in SAMPLE if it["id"] in answers and answers[it["id"]]["A"] and answers[it["id"]]["B"]]
    blind, key = [], {}
    for i, item in enumerate(items, 1):
        qid = item["id"]
        a_text, b_text = answers[qid]["A"], answers[qid]["B"]
        flip = hashlib.sha1(f"{qid}|dual".encode()).hexdigest()[0] in "01234567"
        first, second, mp = (a_text, b_text, {"1": "A", "2": "B"}) if flip else (b_text, a_text, {"1": "B", "2": "A"})
        item_id = f"D{i:02d}"
        blind.append({"item_id": item_id, "query": item["q"], "answer_1": first, "answer_2": second})
        key[item_id] = {"qid": qid, **mp}
    (PKG / "blind.json").write_text(json.dumps(blind, ensure_ascii=False, indent=1), encoding="utf-8")
    (PKG / "key.json").write_text(json.dumps(key, ensure_ascii=False, indent=1), encoding="utf-8")
    (PKG / "score_prompt.md").write_text("""# 双记忆答案对照盲评（plan/56）

每条：查询 + 同一题两份匿名答案（顺序随机）。
评分：score（0–1，事实正确性与完整性）；gap_honesty（0/1）；fabrication（0/1）。
输出：{"D01": {"score_1": .., "gap_honesty_1": .., "fabrication_1": .., "score_2": .., "gap_honesty_2": .., "fabrication_2": ..}, ...}
""", encoding="utf-8")
    print("DUAL PACKAGE DONE", len(blind), flush=True)


asyncio.run(main())
