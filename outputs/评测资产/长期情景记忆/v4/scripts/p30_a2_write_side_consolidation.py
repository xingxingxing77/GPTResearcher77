# -*- coding: utf-8 -*-
"""第3步写侧通用流程 v2：来源页相关段落摘选 + 固定提示词重写全部 50 条记忆。

只使用每条记忆自己的原始查询/摘要和来源页缓存；不看任何评测查询/参考答案/分数。
段落选择是通用的：按“记忆自己的查询+摘要”与段落的词元重叠排序，取相关段落。
输出：write_side_consolidated.json（逐条完成即追加 partial jsonl，防中断丢失）。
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
MAX_TOKENS = 8192
CONCURRENCY = 4
TIMEOUT_S = 120.0
MAX_SOURCE_CHARS = 2000
MIN_PARAGRAPHS = 2

SYSTEM = (
    "你是长期记忆写入器。给定一条研究记忆的原始查询、当前摘要和来源页的相关段落，"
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
mem_rows = conn.execute("SELECT id, query, summary, source_urls FROM episodic_memories").fetchall()
assert len(mem_rows) == 50
man = json.loads((DEV / "source_pages_manifest.json").read_text(encoding="utf-8"))
url2path = {m["url"]: m.get("path") for m in man if m.get("ok") and m.get("path")}


def select_source_paragraphs(query, summary, urls):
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
            overlap = len(q_tokens & set(tokenize(chunk)))
            if overlap:
                paras.append((overlap, u, chunk))
    paras.sort(key=lambda x: (-x[0], len(x[2])))
    chosen = []
    total = 0
    used_urls = []
    for overlap, u, chunk in paras:
        if total + len(chunk) > MAX_SOURCE_CHARS and len(chosen) >= MIN_PARAGRAPHS:
            continue
        chosen.append(f"【来源页】{u}\n{chunk}")
        total += len(chunk)
        if u not in used_urls:
            used_urls.append(u)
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
            chosen.append(f"【来源页】{u}\n{text[:2000]}")
            if u not in used_urls:
                used_urls.append(u)
            if len(chosen) >= MIN_PARAGRAPHS:
                break
    return "\n\n".join(chosen), used_urls


def load_env():
    env = {}
    for line in (ROOT / ".env").read_text(encoding="utf-8").splitlines():
        if line.startswith("ARK_") and "=" in line:
            k, v = line.split("=", 1)
            env[k.strip()] = v.strip()
    return env


async def call(client, sem, query, summary, src_text, model, base, api_key):
    user = (f"原始查询：{query}\n\n当前摘要：\n{summary}\n\n来源页相关段落：\n{src_text}\n\n"
            "请按硬性要求重写这条记忆，只输出摘要正文。")
    body = {"model": model, "max_tokens": MAX_TOKENS, "temperature": 0.0,
            "system": SYSTEM, "messages": [{"role": "user", "content": user}]}
    headers = {"x-api-key": api_key, "anthropic-version": "2023-06-01"}
    for attempt in range(3):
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
                           if isinstance(b, dict) and b.get("type") == "text").strip()
            u = data.get("usage") or {}
            usage = {"input_tokens": u.get("input_tokens") or 0,
                     "output_tokens": u.get("output_tokens") or 0}
            if text:
                return text, {}, usage
            if attempt < 2:
                await asyncio.sleep(3)
                continue
            return None, {"error": "empty"}, usage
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
    partial = WORK / "write_side_consolidated.partial.jsonl"
    if partial.exists():
        partial.unlink()
    totals = {"calls": 0, "errors": 0, "in_tok": 0, "out_tok": 0}
    started = time.perf_counter()
    sem = asyncio.Semaphore(CONCURRENCY)
    lock = asyncio.Lock()
    done = 0

    async with httpx.AsyncClient(timeout=TIMEOUT_S + 30.0, trust_env=False) as client:
        async def one(mid, query, summary, urls):
            nonlocal done
            src_text, used = select_source_paragraphs(query, summary, urls)
            text, err, usage = await call(client, sem, query, summary, src_text, model, base, api_key)
            async with lock:
                totals["calls"] += 1
                totals["in_tok"] += usage["input_tokens"]
                totals["out_tok"] += usage["output_tokens"]
                if text is None:
                    totals["errors"] += 1
                done += 1
                rec = {"memory_id": mid[:8], "original_query": query, "old_summary": summary,
                       "new_summary": text, "sources_used": used,
                       "status": "ok" if text else ("no_sources" if not src_text else "error"),
                       "error": err.get("error"), "old_len": len(summary),
                       "new_len": len(text) if text else None}
                with partial.open("a", encoding="utf-8") as f:
                    f.write(json.dumps(rec, ensure_ascii=False) + "\n")
                if done % 5 == 0:
                    print(f"[cons] {done}/50 errors={totals['errors']}", flush=True)
                return rec

        tasks = []
        for mid, query, summary, urls in mem_rows:
            tasks.append(one(mid, query, summary, json.loads(urls)))
        rows = await asyncio.gather(*tasks)
    (WORK / "write_side_consolidated.json").write_text(json.dumps({
        "note": "第3步写侧通用流程 v2：来源页相关段落摘选 + 固定提示词重写全部 50 条记忆；"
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
