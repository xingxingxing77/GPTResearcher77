# -*- coding: utf-8 -*-
"""第3步写侧 A/B：本地 qwen2.5-7B 生成重写（云端长输出不稳定时的后端切换）。

同一条通用写入提示词、同一套来源段落选择；生成后端换成本地 qwen，评分仍用云端 glm。
输出：write_side_local.json。
"""
import json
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
OLLAMA = "http://127.0.0.1:11434"
MODEL = "qcwind/qwen2.5-7B-instruct-Q4_K_M:latest"
MAX_SOURCE_CHARS = 4000
MIN_PARAGRAPHS = 3
TIMEOUT_S = 300.0

SYSTEM = (
    "你是长期记忆写入器。给定一条研究记忆的原始查询、当前摘要和来源页相关段落，"
    "请把它重写成一条“可独立回答相关问题的记忆”。\n"
    "硬性要求：\n"
    "1. 保留原摘要中所有关键事实（数字、日期、实体、结论），并用来源页补全缺失的关键事实；"
    "不要添加来源页没有的内容。\n"
    "2. 同一事实在来源页之间有冲突时，按权威顺序取值：政府/官方机构 > 同行评议论文/学术综述 > "
    "厂商/产品页 > 媒体/博客。只保留权威来源的数值；如必须提及次要值，写成"
    "“来源页另有 X（未采用）”，不要让两组同等权重的数字并存。\n"
    "3. 摘要必须自洽：结论句不能与正文矛盾；如果原摘要的某句与来源页不符，按来源页修正。\n"
    "3b. 原摘要中的每一个数字、日期、百分比都必须在输出中保留；不得用来源页的新数字替换后删除旧数字。"
    "如果来源页与原文是同一事实的不同口径，保留原值并按权威规则标注，而不是丢掉原值。\n"
    "4. 不要针对任何具体测试问题写答案；只做事实整理。\n"
    "5. 输出 300–600 字中文摘要；开头保留研究目标；只输出摘要正文，不要解释。"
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


def call(query, summary, src):
    user = (f"原始查询：{query}\n\n当前摘要：\n{summary}\n\n来源页相关段落：\n{src}\n\n"
            "请按硬性要求重写这条记忆，只输出摘要正文。")
    body = {"model": MODEL, "stream": False,
            "messages": [{"role": "system", "content": SYSTEM},
                         {"role": "user", "content": user}],
            "options": {"temperature": 0, "num_ctx": 16384, "num_predict": 2048}}
    for attempt in range(2):
        try:
            r = httpx.post(f"{OLLAMA}/api/chat", json=body, timeout=TIMEOUT_S)
            if r.status_code == 200:
                text = (r.json().get("message") or {}).get("content", "").strip()
                if text:
                    return text, None
                err = "empty"
            else:
                err = f"HTTP {r.status_code}"
        except Exception as e:
            err = f"exception:{type(e).__name__}"
        time.sleep(2)
    return None, err


def main():
    prepared = []
    for mid, query, summary, urls in mem_rows:
        src, used = select_source(query, summary, json.loads(urls))
        prepared.append({"mid": mid[:8], "query": query, "summary": summary, "src": src, "used": used})
    partial = WORK / "write_side_local.partial.jsonl"
    if partial.exists():
        partial.unlink()
    rows = []
    started = time.perf_counter()
    for i, it in enumerate(prepared, 1):
        text, err = call(it["query"], it["summary"], it["src"])
        rec = {"memory_id": it["mid"], "original_query": it["query"],
               "old_summary": it["summary"], "new_summary": text,
               "sources_used": it["used"], "status": "ok" if text else "error",
               "error": err, "old_len": len(it["summary"]),
               "new_len": len(text) if text else None}
        rows.append(rec)
        with partial.open("a", encoding="utf-8") as f:
            f.write(json.dumps(rec, ensure_ascii=False) + "\n")
        if i % 5 == 0:
            ok = sum(1 for r in rows if r["status"] == "ok")
            print(f"[local] {i}/50 ok={ok}", flush=True)
    (WORK / "write_side_local.json").write_text(json.dumps({
        "note": "第3步写侧 A/B：本地 qwen2.5-7B 生成重写，同一通用提示词/来源段落；不使用评测查询/参考答案/分数。",
        "meta": {"model": MODEL, "elapsed_s": round(time.perf_counter() - started, 1),
                 "ok": sum(1 for r in rows if r["status"] == "ok"),
                 "error": sum(1 for r in rows if r["status"] != "ok")},
        "records": rows,
    }, ensure_ascii=False, indent=1), encoding="utf-8")
    print("[done]", json.loads((WORK / "write_side_local.json").read_text(encoding="utf-8"))["meta"])


if __name__ == "__main__":
    main()
