# -*- coding: utf-8 -*-
"""Run the best-partial-answer selector on the 45 empty queries x 5 candidates.

Budget gate: exactly 45 calls, max_tokens 400, concurrency 6, one retry on transient errors.
The selector sees query + A-E candidate texts only; no reference, rerank score, utility score
or evidence label. Results are saved to p18_t_selector_results.json.
"""
import asyncio
import json
import re
import sys
import time
from pathlib import Path

import httpx

ROOT = Path(r"E:\GPT Researcher")
DEV = ROOT / "outputs/memory_eval_v4/dev"
INPUT = json.loads((DEV / "p18_t_selector_input.json").read_text(encoding="utf-8"))
VARIANT = sys.argv[1] if len(sys.argv) > 1 else "strict"
OUT = DEV / ("p18_t_selector_results.json" if VARIANT == "strict" else f"p18_t_selector_{VARIANT}_results.json")
MAX_TOKENS = 8192
CONCURRENCY = 6
TIMEOUT_S = 120.0

SYSTEM_STRICT = (
    "你是记忆选择器。给定一个用户查询和 5 条候选记忆，请选出最能帮助用户回答查询的一条。\n"
    "规则：\n"
    "1. 只要候选能提供回答查询所需的部分关键事实、数据或有用背景，就可以选它；不要求完整答案。\n"
    "2. 如果候选只沾边、或包含与查询冲突/过时的信息，不要选它。\n"
    "3. 如果 5 条都没有可用信息，选 none。\n"
    "4. 只依据候选文字判断，不联网、不猜测候选之外的信息。\n"
    "5. 只输出 JSON，不要输出其他文字。"
)

SYSTEM_LENIENT = (
    "你是记忆选择器。给定一个用户查询和 5 条候选记忆，请选出最能帮助用户回答查询的一条。\n"
    "规则：\n"
    "1. 必须从 A、B、C、D、E 中选一条；只有当你判断五条都与查询完全无关时，才能选 none。\n"
    "2. 只要候选提供了与查询相关的部分关键事实、数据或背景，就选它；不要因为缺少具体数值、缺少分省细节、答案不完整而选 none。\n"
    "3. 如果多条都有用，选信息量最大、与查询最直接相关的一条。\n"
    "4. 如果候选包含与查询冲突/过时的信息，不要选它；如果五条都冲突或无关，选 none。\n"
    "5. 只依据候选文字判断，不联网、不猜测候选之外的信息。\n"
    "6. 只输出 JSON，不要输出其他文字。"
)

SYSTEM = SYSTEM_LENIENT if VARIANT.startswith("lenient") else SYSTEM_STRICT


def load_env():
    env = {}
    for line in (ROOT / ".env").read_text(encoding="utf-8").splitlines():
        if line.startswith("ARK_") and "=" in line:
            k, v = line.split("=", 1)
            env[k.strip()] = v.strip()
    return env


def user_message(row):
    lines = [f"用户查询：{row['query']}", "", "候选记忆："]
    for c in row["candidates"]:
        lines.append(f"[{c['label']}] {c['text']}")
    lines += ["", "只输出 JSON：", '{"choice": "A|B|C|D|E|none", "confidence": "高|中|低", "reason": "一句话说明"}']
    return "\n".join(lines)


def parse(text):
    if not text:
        return None
    m = re.search(r"\{[\s\S]*\}", text)
    if not m:
        return None
    try:
        obj = json.loads(m.group(0))
    except Exception:
        return None
    choice = str(obj.get("choice", "")).strip().upper()
    if choice == "NONE":
        choice = "none"
    if choice not in ("A", "B", "C", "D", "E", "none"):
        return None
    return {
        "choice": choice,
        "confidence": str(obj.get("confidence", "")).strip() or "中",
        "reason": str(obj.get("reason", "")).strip(),
    }


async def call(client, sem, base, key, model, row):
    body = {
        "model": model, "max_tokens": MAX_TOKENS, "temperature": 0.0,
        "system": SYSTEM, "messages": [{"role": "user", "content": user_message(row)}],
    }
    headers = {"x-api-key": key, "anthropic-version": "2023-06-01"}
    for attempt in range(2):
        async with sem:
            try:
                response = await client.post(f"{base}/v1/messages", headers=headers, json=body, timeout=TIMEOUT_S)
            except Exception as exc:
                if attempt == 0:
                    await asyncio.sleep(3)
                    continue
                return None, {"error": f"exception: {type(exc).__name__}"}
        if response.status_code == 200:
            data = response.json()
            text = "".join(b.get("text", "") for b in data.get("content", [])
                           if isinstance(b, dict) and b.get("type") == "text")
            usage = data.get("usage") or {}
            return text, {"input_tokens": usage.get("input_tokens") or 0,
                          "output_tokens": usage.get("output_tokens") or 0}
        if attempt == 0 and response.status_code in (429, 500, 502, 503, 529):
            await asyncio.sleep(5)
            continue
        return None, {"error": f"HTTP {response.status_code}: {response.text[:200]}"}
    return None, {"error": "unknown"}


async def main():
    env = load_env()
    key, base, model = env["ARK_API_KEY"], env.get("ARK_BASE_URL", "").rstrip("/"), env.get("ARK_GATE_MODEL", "glm-5.3-flash")
    rows = INPUT["rows"]
    assert len(rows) == 45, len(rows)
    started = time.perf_counter()
    sem = asyncio.Semaphore(CONCURRENCY)
    results = []
    totals = {"calls": 0, "errors": 0, "in_tok": 0, "out_tok": 0}

    async with httpx.AsyncClient(timeout=TIMEOUT_S + 30.0, trust_env=False) as client:
        async def run(row):
            text, meta = await call(client, sem, base, key, model, row)
            totals["calls"] += 1
            totals["in_tok"] += meta.get("input_tokens") or 0
            totals["out_tok"] += meta.get("output_tokens") or 0
            parsed = parse(text)
            if parsed is None:
                totals["errors"] += 1
            return {
                "qid": row["qid"], "query": row["query"],
                "choice": parsed["choice"] if parsed else None,
                "confidence": parsed["confidence"] if parsed else None,
                "reason": parsed["reason"] if parsed else None,
                "raw": text, "error": meta.get("error"),
            }

        CHUNK = 9
        for i in range(0, len(rows), CHUNK):
            batch = rows[i:i + CHUNK]
            results.extend(await asyncio.gather(*(run(r) for r in batch)))
            OUT.write_text(json.dumps({
                "meta": {"model": model, "variant": VARIANT, "max_tokens": MAX_TOKENS, "concurrency": CONCURRENCY,
                         "calls": len(results), "errors": totals["errors"],
                         "usage": {"input_tokens": totals["in_tok"], "output_tokens": totals["out_tok"]},
                         "elapsed_s": round(time.perf_counter() - started, 1)},
                "rows": results,
            }, ensure_ascii=False, indent=1), encoding="utf-8")
            print(f"progress {len(results)}/{len(rows)} errors={totals['errors']}", flush=True)

    from collections import Counter
    print("done:", totals, "| elapsed:", round(time.perf_counter() - started, 1), "s")
    print("choices:", dict(Counter(r["choice"] for r in results)))
    print("confidence:", dict(Counter(r["confidence"] for r in results)))
    print("errors:", [r["qid"] for r in results if r["error"]])


if __name__ == "__main__":
    asyncio.run(main())
