# -*- coding: utf-8 -*-
"""plan/18 E1：查询改写层原型——为 50 条分层子集生成结构化约束卡。

输出 dev/e1_rewrite_cards.json：{query_id: {subject, metric, time_scope, answer_form, rewritten, sub_queries}}
"""

from __future__ import annotations

import asyncio
import json
import os
import re
import sys
import time
from pathlib import Path

import httpx

REPO_ROOT = Path(__file__).resolve().parents[5]
sys.path.insert(0, str(REPO_ROOT))

DEV_DIR = Path(__file__).resolve().parent.parent / "dev"
CONCURRENCY = 6

SAMPLE_PLAN = [
    # (label, layer, count) —— 覆盖全部 10 主题与四层干扰
    ("direct", None, 25),
    ("partial", None, 10),
    ("irrelevant", "L1", 4),
    ("irrelevant", "L2", 4),
    ("irrelevant", "L3", 4),
    ("irrelevant", "L4", 3),
]


def pick_subset(dev) -> list[dict]:
    by_label: dict[tuple, list[dict]] = {}
    for q in dev["queries"]:
        key = (q["label"], q.get("layer"))
        by_label.setdefault(key, []).append(q)
    # direct/partial 按主题轮流抽，保证覆盖
    subset = []
    for label, layer, count in SAMPLE_PLAN:
        pool = by_label.get((label, layer), [])
        if layer is None:
            pool = sorted(pool, key=lambda q: q["id"])
            step = max(1, len(pool) // count)
            picked = pool[::step][:count]
        else:
            picked = pool[:count]
        subset.extend(picked)
    return subset


def load_key():
    if os.environ.get("ARK_API_KEY"):
        return (os.environ["ARK_API_KEY"],
                os.environ.get("ARK_BASE_URL", "https://ark.cn-beijing.volces.com/api/coding"),
                os.environ.get("ARK_GATE_MODEL", "glm-5.3-flash"))
    for line in (REPO_ROOT / ".env").read_text(encoding="utf-8").splitlines():
        m = re.match(r"^(ARK_API_KEY|ARK_BASE_URL|ARK_GATE_MODEL)=(.*)$", line.strip())
        if m:
            os.environ.setdefault(m.group(1), m.group(2).strip())
    return (os.environ["ARK_API_KEY"],
            os.environ.get("ARK_BASE_URL", "https://ark.cn-beijing.volces.com/api/coding"),
            os.environ.get("ARK_GATE_MODEL", "glm-5.3-flash"))


CARD_PROMPT = """你是查询分析器。对给定研究查询提取结构化约束卡，供后续检索与判定使用。

研究查询：{query}

要求：
1. rewritten：保留原意但规范化表述——明确主体、时间、指标；不改问的对象；不添查询外信息；
2. time_scope：从查询推断时间范围（如"2025"、"2019–2027"），查询无时间信息则为 null；
3. sub_queries：1–3 条可独立检索的子查询；
4. 只输出 JSON 对象：
{{"subject": "...", "metric": "...", "time_scope": ...或 null, "answer_form": "...", "rewritten": "...", "sub_queries": ["..."]}}"""


async def make_card(client, sem, base, key, model, query) -> dict | None:
    async with sem:
        try:
            response = await client.post(
                f"{base}/v1/messages",
                headers={"x-api-key": key, "anthropic-version": "2023-06-01"},
                json={"model": model, "max_tokens": 32768, "temperature": 0.0,
                      "messages": [{"role": "user", "content": CARD_PROMPT.format(query=query)}]},
                timeout=120.0,
            )
        except Exception as exc:
            print(f"    card error: {exc}", flush=True)
            return None
    if response.status_code != 200:
        print(f"    card http {response.status_code}", flush=True)
        return None
    data = response.json()
    text = "".join(
        b.get("text", "") for b in data.get("content", [])
        if isinstance(b, dict) and b.get("type") == "text"
    )
    match = re.search(r"\{[\s\S]*\}", text)
    if not match:
        print(f"    card parse failed: stop={data.get('stop_reason')} usage={data.get('usage')}", flush=True)
        return None
    try:
        card = json.loads(match.group(0))
    except Exception as exc:
        print(f"    card json error: {exc}", flush=True)
        return None
    required = ("subject", "metric", "time_scope", "answer_form", "rewritten", "sub_queries")
    if not all(field in card for field in required):
        print(f"    card missing fields: {[f for f in required if f not in card]}", flush=True)
        return None
    if not isinstance(card.get("sub_queries"), list):
        return None
    usage = data.get("usage") or {}
    card["_usage"] = {
        "input_tokens": usage.get("input_tokens"),
        "output_tokens": usage.get("output_tokens"),
        "stop_reason": data.get("stop_reason"),
        "thinking_chars": next(
            (len(b.get("thinking", "")) for b in data.get("content", [])
             if isinstance(b, dict) and b.get("type") == "thinking"),
            0,
        ),
    }
    return card


async def main() -> None:
    key, base, model = load_key()
    dev = json.loads((DEV_DIR / "dev_set_draft.json").read_text(encoding="utf-8"))
    subset = pick_subset(dev)
    print(f"[E1] subset size={len(subset)}", flush=True)
    sem = asyncio.Semaphore(CONCURRENCY)
    cards: dict[str, dict] = {}
    failed: list[str] = []
    started = time.perf_counter()
    async with httpx.AsyncClient(timeout=180.0) as client:
        async def run(q):
            card = await make_card(client, sem, base, key, model, q["q"])
            return q, card
        results = await asyncio.gather(*(run(q) for q in subset))
    for q, card in results:
        if card is None:
            failed.append(q["id"])
            continue
        card["original"] = q["q"]
        card["label"] = q["label"]
        card["theme"] = q["theme"]
        cards[q["id"]] = card
    out = DEV_DIR / "e1_rewrite_cards.json"
    out.write_text(json.dumps(cards, ensure_ascii=False, indent=1), encoding="utf-8")
    print(f"[E1] cards={len(cards)} failed={len(failed)} {failed} elapsed={time.perf_counter()-started:.0f}s", flush=True)
    print(f"[E1] -> {out.name}", flush=True)


if __name__ == "__main__":
    asyncio.run(main())
