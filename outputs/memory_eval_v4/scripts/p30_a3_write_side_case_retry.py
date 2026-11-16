# -*- coding: utf-8 -*-
"""第3步案例验证：对 D070/D192/D146 三条 0.75 能力缺口记忆，用同一通用写入提示词 + 全来源页顺序重写。

不是全量能力实验；只验证“事实在来源页时，通用流程能否把缺失事实/冲突口径写进记忆”。
输出：write_side_case_retry.json。
"""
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
MAX_SOURCE_CHARS = 30000
TIMEOUT_S = 300.0
CASE_IDS = ["f3b4dbaf", "b9400a90", "5af13502"]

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
rows = {r[0][:8]: r for r in conn.execute("SELECT id, query, summary, source_urls FROM episodic_memories")}
man = json.loads((DEV / "source_pages_manifest.json").read_text(encoding="utf-8"))
url2path = {m["url"]: m.get("path") for m in man if m.get("ok") and m.get("path")}


def full_source(urls):
    chunks, used = [], []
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
        chunks.append(f"【来源页】{u}\n{text}")
        used.append(u)
        if sum(len(x) for x in chunks) >= MAX_SOURCE_CHARS:
            break
    text = "\n\n".join(chunks)
    return text[:MAX_SOURCE_CHARS], used


def load_env():
    env = {}
    for line in (ROOT / ".env").read_text(encoding="utf-8").splitlines():
        if line.startswith("ARK_") and "=" in line:
            k, v = line.split("=", 1)
            env[k.strip()] = v.strip()
    return env


env = load_env()
api_key = env["ARK_API_KEY"]
base = env.get("ARK_BASE_URL", "https://ark.cn-beijing.volces.com/api/coding").rstrip("/")
model = env.get("ARK_GATE_MODEL", "glm-5.3-flash")

out = []
with httpx.Client(timeout=TIMEOUT_S, trust_env=False) as client:
    for mid8 in CASE_IDS:
        mid, query, summary, urls = rows[mid8]
        src, used = full_source(json.loads(urls))
        user = (f"原始查询：{query}\n\n当前摘要：\n{summary}\n\n来源页原文：\n{src}\n\n"
                "请按硬性要求重写这条记忆，只输出摘要正文。")
        body = {"model": model, "max_tokens": MAX_TOKENS, "temperature": 0.0,
                "system": SYSTEM, "messages": [{"role": "user", "content": user}]}
        headers = {"x-api-key": api_key, "anthropic-version": "2023-06-01"}
        text = None
        err = None
        for attempt in range(3):
            try:
                r = client.post(f"{base}/v1/messages", headers=headers, json=body)
                if r.status_code == 200:
                    data = r.json()
                    text = "".join(b.get("text", "") for b in data.get("content", [])
                                   if isinstance(b, dict) and b.get("type") == "text").strip()
                    break
                err = f"HTTP {r.status_code}"
            except Exception as e:
                err = f"exception:{type(e).__name__}"
            time.sleep(10)
        rec = {"memory_id": mid8, "query": query, "old_summary": summary,
               "new_summary": text, "sources_used": used, "source_chars": len(src),
               "status": "ok" if text else "error", "error": err,
               "old_len": len(summary), "new_len": len(text) if text else None}
        out.append(rec)
        print(f"[case] {mid8} status={rec['status']} new_len={rec['new_len']} err={err}", flush=True)

(WORK / "write_side_case_retry.json").write_text(json.dumps({
    "note": "第3步案例验证：3 条 0.75 能力缺口记忆，通用写入提示词 + 全来源页顺序重写；不是全量能力实验。",
    "records": out,
}, ensure_ascii=False, indent=1), encoding="utf-8")
print("done")
