# -*- coding: utf-8 -*-
"""第3步写侧通用流程：对全部 50 条记忆做“来源页事实抽取 + 口径收敛 + 摘要自洽”重写。

只使用每条记忆自己的原始查询、当前摘要、来源页缓存；不看任何评测查询/参考答案/分数。
输出：outputs/memory_eval_v4/frozen/work/write_side_consolidated.json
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
DEV = ROOT / "outputs/memory_eval_v4/dev"
WORK = ROOT / "outputs/memory_eval_v4/frozen/work"
MAX_TOKENS = 8192
CONCURRENCY = 4
TIMEOUT_S = 180.0
MAX_CHARS_PER_PAGE = 4000
MAX_PAGES = 5

SYSTEM = (
    "你是长期记忆写入器。给定一条研究记忆的原始查询、当前摘要和来源页原文，"
    "请把它重写成一条“可独立回答相关问题的记忆”。\n"
    "硬性要求：\n"
    "1. 保留原摘要中所有关键事实（数字、日期、实体、结论），并用来源页补全缺失的关键事实；"
    "不要添加来源页没有的内容。\n"
    "2. 同一事实在来源页之间有冲突时，按权威顺序取值：政府/官方机构 > 同行评议论文/学术综述 > "
    "厂商/产品页 > 媒体/博客。只保留权威来源的数值；如必须提及次要值，写成"
    "“来源页另有 X（未采用）”，不要让两组同等权重的数字并存。\n"
    "3. 摘要必须自洽：结论句不能与正文矛盾；如果原摘要的某句与来源页不符，按来源页修正。\n"
    "4. 不要针对任何具体测试问题写答案；只做事实整理。\n"
    "5. 输出 300–600 字中文摘要；开头保留研究目标；只输出摘要正文，不要解释。"
)

conn = sqlite3.connect(DEV.parent / "scripts/rebuilt_mem_v3_from_qdrant.sqlite3")
mem_rows = conn.execute(
    "SELECT id, query, summary, source_urls FROM episodic_memories").fetchall()
assert len(mem_rows) == 50, len(mem_rows)

man = json.loads((DEV / "source_pages_manifest.json").read_text(encoding="utf-8"))
url2path = {m["url"]: m.get("path") for m in man if m.get("ok") and m.get("path")}


def source_text(urls):
    chunks = []
    used = []
    for u in urls:
        p = url2path.get(u)
        if not p:
            continue
        fp = ROOT / p.replace(chr(92), "/")
        if not fp.exists():
            continue
        text = fp.read_text(encoding="utf-8", errors="ignore")
        if not text.strip():
            continue
        chunks.append(f"【来源页 {len(chunks)+1}】{u}\n{text[:MAX_CHARS_PER_PAGE]}")
        used.append(u)
        if len(chunks) >= MAX_PAGES:
            break
    return "\n\n".join(chunks), used


def load_env():
    env = {}
    for line in (ROOT / ".env").read_text(encoding="utf-8").splitlines():
        if line.startswith("ARK_") and "=" in line:
            k, v = line.split("=", 1)
            env[k.strip()] = v.strip()
    return env


async def call(client, sem, mid, query, summary, src_text, model, base, api_key):
    user = (f"原始查询：{query}\n\n当前摘要：\n{summary}\n\n来源页原文（节选）：\n{src_text}\n\n"
            "请按硬性要求重写这条记忆，只输出摘要正文。")
    body = {"model": model, "max_tokens": MAX_TOKENS, "temperature": 0.0,
            "system": SYSTEM, "messages": [{"role": "user", "content": user}]}
    headers = {"x-api-key": api_key, "anthropic-version": "2023-06-01"}
    for attempt in range(2):
        async with sem:
            try:
                response = await client.post(f"{base}/v1/messages", headers=headers,
                                             json=body, timeout=TIMEOUT_S)
            except Exception:
                if attempt == 0:
                    await asyncio.sleep(3)
                    continue
                return None, {"error": "exception"}, {"input_tokens": 0, "output_tokens": 0}
        if response.status_code == 200:
            data = response.json()
            text = "".join(b.get("text", "") for b in data.get("content", [])
                           if isinstance(b, dict) and b.get("type") == "text")
            u = data.get("usage") or {}
            return text.strip(), {}, {"input_tokens": u.get("input_tokens") or 0,
                                      "output_tokens": u.get("output_tokens") or 0}
        if attempt == 0 and response.status_code in (429, 500, 502, 503, 529):
            await asyncio.sleep(5)
            continue
        return None, {"error": f"HTTP {response.status_code}"}, {"input_tokens": 0, "output_tokens": 0}
    return None, {"error": "unknown"}, {"input_tokens": 0, "output_tokens": 0}


async def main():
    env = load_env()
    api_key = env["ARK_API_KEY"]
    base = env.get("ARK_BASE_URL", "https://ark.cn-beijing.volces.com/api/coding").rstrip("/")
    model = env.get("ARK_GATE_MODEL", "glm-5.3-flash")
    totals = {"calls": 0, "errors": 0, "in_tok": 0, "out_tok": 0}
    started = time.perf_counter()
    rows = []
    sem = asyncio.Semaphore(CONCURRENCY)
    async with httpx.AsyncClient(timeout=TIMEOUT_S + 30.0, trust_env=False) as client:
        async def one(mid, query, summary, src_text, used):
            text, err, usage = await call(client, sem, mid, query, summary, src_text, model, base, api_key)
            totals["calls"] += 1
            totals["in_tok"] += usage["input_tokens"]
            totals["out_tok"] += usage["output_tokens"]
            if text is None:
                totals["errors"] += 1
            return {"memory_id": mid[:8], "original_query": query, "old_summary": summary,
                    "new_summary": text, "sources_used": used,
                    "status": "ok" if text else ("no_sources" if not src_text else "error"),
                    "error": err.get("error"), "old_len": len(summary),
                    "new_len": len(text) if text else None}

        tasks = []
        for mid, query, summary, urls in mem_rows:
            src_text, used = source_text(json.loads(urls))
            tasks.append(one(mid, query, summary, src_text, used))
        rows = await asyncio.gather(*tasks)
    (WORK / "write_side_consolidated.json").write_text(json.dumps({
        "note": "第3步写侧通用流程：对全部 50 条记忆用固定提示词做来源页事实抽取、口径收敛、摘要自洽重写；"
                "不使用任何评测查询/参考答案/分数。",
        "meta": {"model": model, "concurrency": CONCURRENCY,
                 "calls": totals["calls"], "errors": totals["errors"],
                 "usage": {"input_tokens": totals["in_tok"], "output_tokens": totals["out_tok"]},
                 "elapsed_s": round(time.perf_counter() - started, 1)},
        "records": rows,
    }, ensure_ascii=False, indent=1), encoding="utf-8")
    ok = sum(1 for r in rows if r["status"] == "ok")
    no_src = sum(1 for r in rows if r["status"] == "no_sources")
    err = sum(1 for r in rows if r["status"] == "error")
    print(f"[done] ok={ok} no_sources={no_src} error={err} tokens={totals}")


if __name__ == "__main__":
    asyncio.run(main())
