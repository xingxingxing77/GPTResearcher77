# -*- coding: utf-8 -*-
"""第3步写侧 A/B：5 条/批的通用写入流程（事实密集段落 + 口径收敛 + 重试队列）。

只使用每条记忆自己的原始查询/摘要/来源页；不看任何评测查询、参考答案、分数。
输出：write_side_batched.json（50 条，成功/失败逐条状态）。
"""
import asyncio
import json
import os
import re
import sqlite3
import sys
import io
import time
from pathlib import Path

import httpx

sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding="utf-8")
ROOT = Path(r"E:\GPT Researcher")
sys.path.insert(0, str(ROOT))

from gpt_researcher.memory.lexical_profile import tokenize  # noqa: E402

DEV = ROOT / "outputs/评测资产/长期情景记忆/v4/dev"
WORK = ROOT / "outputs/评测资产/长期情景记忆/v4/frozen/work"
MODEL = None
BASE = None
KEY = None
MAX_TOKENS = 8192
BATCH = 5
CONCURRENCY = 2
TIMEOUT_S = 240.0
MAX_SOURCE_CHARS = 4000
MIN_PARAGRAPHS = 3

SYSTEM = (
    "你是长期记忆写入器。下面给出若干条研究记忆，每条有自己的原始查询、当前摘要和来源页相关段落。"
    "请逐条重写成一条“可独立回答相关问题的记忆”。\n"
    "硬性要求（对每一条都适用）：\n"
    "1. 保留原摘要中所有关键事实（数字、日期、实体、结论），并用来源页补全缺失的关键事实；"
    "不要添加来源页没有的内容。\n"
    "2. 同一事实在来源页之间有冲突时，按权威顺序取值：政府/官方机构 > 同行评议论文/学术综述 > "
    "厂商/产品页 > 媒体/博客。只保留权威来源的数值；如必须提及次要值，写成"
    "“来源页另有 X（未采用）”，不要让两组同等权重的数字并存。\n"
    "3. 摘要必须自洽：结论句不能与正文矛盾；如果原摘要的某句与来源页不符，按来源页修正。\n"
    "4. 不要针对任何具体测试问题写答案；只做事实整理。\n"
    "5. 每条输出 300–600 字中文摘要；开头保留研究目标。\n"
    "只输出 JSON 数组，元素格式：{\"memory_id\": \"...\", \"summary\": \"...\"}；"
    "顺序与输入一致；不要输出解释或 Markdown。"
)

conn = sqlite3.connect(DEV.parent / "scripts/rebuilt_mem_v3_from_qdrant.sqlite3")
mem_rows = conn.execute("SELECT id, query, summary, source_urls FROM episodic_memories").fetchall()
assert len(mem_rows) == 50
man = json.loads((DEV / "source_pages_manifest.json").read_text(encoding="utf-8"))
url2path = {m["url"]: m.get("path") for m in man if m.get("ok") and m.get("path")}


def score_paragraph(chunk, q_tokens):
    overlap = len(q_tokens & set(tokenize(chunk)))
    digits = min(3, len(re.findall(r"\d", chunk))) * 0.15
    acronyms = min(5, len(re.findall(r"\b[A-Za-z]{2,}\d*\b", chunk))) * 0.25
    bonus = 0.5 if re.search(r"设计|规则|优化|参数|标准|阈值|法规|条款|原因|因素|占比|累计", chunk) else 0
    return overlap + digits + acronyms + bonus


def select_source(query, summary, urls):
    q_tokens = set(tokenize(query + " " + summary))
    paras = []
    for u in urls:
        p = url2path.get(u)
        if not p:
            continue
        fp = ROOT / p.replace(chr(92), "/")
        if not fp.exists():
            continue
        text = fp.read_text(encoding="utf-8", errors="ignore")
        for chunk in re.split(r"\n\s*\n|(?<=[。！？])\s*", text):
            chunk = chunk.strip()
            if len(chunk) < 30:
                continue
            s = score_paragraph(chunk, q_tokens)
            if s > 0:
                paras.append((s, u, chunk))
    paras.sort(key=lambda x: (-x[0], len(x[2])))
    chosen, used, total = [], [], 0
    for s, u, chunk in paras:
        if total + len(chunk) > MAX_SOURCE_CHARS and len(chosen) >= MIN_PARAGRAPHS:
            continue
        chosen.append(f"【来源页】{u}\n{chunk}")
        total += len(chunk)
        if u not in used:
            used.append(u)
        if total >= MAX_SOURCE_CHARS:
            break
    if len(chosen) < MIN_PARAGRAPHS:
        for u in urls:
            p = url2path.get(u)
            if not p:
                continue
            fp = ROOT / p.replace(chr(92), "/")
            if not fp.exists():
                continue
            text = fp.read_text(encoding="utf-8", errors="ignore")
            chosen.append(f"【来源页】{u}\n{text[:1500]}")
            if u not in used:
                used.append(u)
            if len(chosen) >= MIN_PARAGRAPHS:
                break
    return "\n\n".join(chosen), used


def load_env():
    env = {}
    for line in (ROOT / ".env").read_text(encoding="utf-8").splitlines():
        if line.startswith("ARK_") and "=" in line:
            k, v = line.split("=", 1)
            env[k.strip()] = v.strip()
    return env


async def call(client, sem, user, model, base, api_key):
    body = {"model": model, "max_tokens": MAX_TOKENS, "temperature": 0.0,
            "system": SYSTEM, "messages": [{"role": "user", "content": user}]}
    headers = {"x-api-key": api_key, "anthropic-version": "2023-06-01"}
    for attempt in range(2):
        async with sem:
            try:
                r = await client.post(f"{base}/v1/messages", headers=headers, json=body, timeout=TIMEOUT_S)
            except Exception:
                if attempt == 0:
                    await asyncio.sleep(5)
                    continue
                return None, "exception", {"input_tokens": 0, "output_tokens": 0}
        if r.status_code == 200:
            data = r.json()
            text = "".join(b.get("text", "") for b in data.get("content", [])
                           if isinstance(b, dict) and b.get("type") == "text").strip()
            u = data.get("usage") or {}
            return text, None, {"input_tokens": u.get("input_tokens") or 0,
                                "output_tokens": u.get("output_tokens") or 0}
        if attempt == 0 and r.status_code in (429, 500, 502, 503, 529):
            await asyncio.sleep(8)
            continue
        return None, f"HTTP {r.status_code}", {"input_tokens": 0, "output_tokens": 0}
    return None, "unknown", {"input_tokens": 0, "output_tokens": 0}


def parse_batch(text, expected_ids):
    if not text:
        return {}
    m = re.search(r"\[[\s\S]*\]", text)
    if not m:
        return {}
    try:
        arr = json.loads(m.group(0))
    except Exception:
        return {}
    out = {}
    for item in arr if isinstance(arr, list) else []:
        if not isinstance(item, dict):
            continue
        mid = str(item.get("memory_id", "")).strip()[:8]
        s = str(item.get("summary", "")).strip()
        if mid in expected_ids and s:
            out[mid] = s
    return out


async def main():
    global MODEL, BASE, KEY
    env = load_env()
    KEY = env["ARK_API_KEY"]
    BASE = env.get("ARK_BASE_URL", "https://ark.cn-beijing.volces.com/api/coding").rstrip("/")
    MODEL = env.get("ARK_GATE_MODEL", "glm-5.3-flash")
    prepared = []
    for mid, query, summary, urls in mem_rows:
        src, used = select_source(query, summary, json.loads(urls))
        prepared.append({"mid": mid[:8], "query": query, "summary": summary, "src": src, "used": used})
    batches = [prepared[i:i + BATCH] for i in range(0, len(prepared), BATCH)]
    print(f"[plan] {len(prepared)} 条 -> {len(batches)} 批", flush=True)

    results = {}
    totals = {"calls": 0, "errors": 0, "in_tok": 0, "out_tok": 0}
    started = time.perf_counter()
    sem = asyncio.Semaphore(CONCURRENCY)
    lock = asyncio.Lock()

    def build_user(items):
        parts = []
        for i, it in enumerate(items, 1):
            parts.append(f"### 记忆 {i} | memory_id={it['mid']}\n"
                         f"原始查询：{it['query']}\n当前摘要：\n{it['summary']}\n"
                         f"来源页相关段落：\n{it['src']}")
        return "\n\n".join(parts) + "\n\n请输出 JSON 数组，共 " + str(len(items)) + " 条。"

    async with httpx.AsyncClient(timeout=TIMEOUT_S + 30.0, trust_env=False) as client:
        async def do_batch(idx, items):
            user = build_user(items)
            text, err, usage = await call(client, sem, user, MODEL, BASE, KEY)
            async with lock:
                totals["calls"] += 1
                totals["in_tok"] += usage["input_tokens"]
                totals["out_tok"] += usage["output_tokens"]
                if text is None:
                    totals["errors"] += 1
            parsed = parse_batch(text, {x["mid"] for x in items})
            (WORK / f"write_side_batched.b{idx:02d}.json").write_text(json.dumps(
                {"batch": idx, "error": err, "parsed": parsed,
                 "raw_len": len(text or "")}, ensure_ascii=False, indent=1), encoding="utf-8")
            return parsed

        async def do_one(it):
            user = build_user([it])
            text, err, usage = await call(client, sem, user, MODEL, BASE, KEY)
            async with lock:
                totals["calls"] += 1
                totals["in_tok"] += usage["input_tokens"]
                totals["out_tok"] += usage["output_tokens"]
                if text is None:
                    totals["errors"] += 1
            return parse_batch(text, {it["mid"]})

        batch_results = await asyncio.gather(*(do_batch(i + 1, b) for i, b in enumerate(batches)))
        for b, parsed in zip(batches, batch_results):
            results.update(parsed)

        # 重试队列：批内缺失的逐条重跑一次
        missing = [it for it in prepared if it["mid"] not in results]
        print(f"[retry] 批处理后缺失 {len(missing)} 条，逐条重试", flush=True)
        if missing:
            retry = await asyncio.gather(*(do_one(it) for it in missing))
            for parsed in retry:
                results.update(parsed)

    rows = []
    for it in prepared:
        new = results.get(it["mid"])
        rows.append({"memory_id": it["mid"], "original_query": it["query"],
                     "old_summary": it["summary"], "new_summary": new,
                     "sources_used": it["used"],
                     "status": "ok" if new else "error",
                     "old_len": len(it["summary"]), "new_len": len(new) if new else None})
    ok = sum(1 for r in rows if r["status"] == "ok")
    (WORK / "write_side_batched.json").write_text(json.dumps({
        "note": "第3步写侧 A/B：5 条/批通用写入 + 事实密集段落 + 重试队列；不使用评测查询/参考答案/分数。",
        "meta": {"model": MODEL, "batch": BATCH, "concurrency": CONCURRENCY,
                 "ok": ok, "error": len(rows) - ok,
                 "calls": totals["calls"], "errors": totals["errors"],
                 "usage": {"input_tokens": totals["in_tok"], "output_tokens": totals["out_tok"]},
                 "elapsed_s": round(time.perf_counter() - started, 1)},
        "records": rows,
    }, ensure_ascii=False, indent=1), encoding="utf-8")
    print(f"[done] ok={ok}/50 errors={len(rows)-ok} calls={totals['calls']} tokens={totals}")


if __name__ == "__main__":
    asyncio.run(main())
