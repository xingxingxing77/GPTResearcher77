# -*- coding: utf-8 -*-
"""第3步写侧 A/B：抽取式增强（不改写原文，只追加非冲突新事实；冲突来源只记录不写入）。

- 原文摘要原样保留：不丢任何原数字/日期/结论。
- 来源页有、摘要没有、且不冲突的事实 → additions，追加到摘要末尾。
- 来源页与摘要冲突的数字/结论 → conflicts，只记录，不写进记忆（避免把冲突带进库）。
- 模型：本地 qwen2.5-7B（云端长输出不稳定）；评分仍用云端 glm。
输出：write_side_extractive.json。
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
    "你是记忆事实核验器。给定一条记忆的当前摘要和来源页相关段落，请只列出"
    "“来源页有、但当前摘要没有、且不与当前摘要任何数字/结论冲突”的新事实。\n"
    "规则：\n"
    "1. 不改写摘要，不重复摘要已有的事实。\n"
    "2. 来源页与摘要冲突的数字/结论不要加入 additions；把冲突写进 conflicts"
    "（格式：摘要值 X vs 来源页值 Y）。\n"
    "3. 每条 addition 必须是一句完整中文事实，尽量带数字/日期/实体；最多 8 条。\n"
    "4. additions 里的每条都要能在来源页找到依据；不要推测。\n"
    "5. 只输出 JSON：{\"additions\": [\"...\"], \"conflicts\": [\"...\"], \"note\": \"...\"}；"
    "不要输出 Markdown 或解释。"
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
    # 查询词命中加权：与记忆自己的查询/摘要重合的实词每个 +0.6，避免泛泛段抢占预算
    return overlap + digits + acronyms + bonus + 0.6 * overlap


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
            "请只输出 JSON：additions（非冲突新事实）、conflicts（冲突数字/结论）、note。")
    body = {"model": MODEL, "stream": False,
            "messages": [{"role": "system", "content": SYSTEM},
                         {"role": "user", "content": user}],
            "options": {"temperature": 0, "num_ctx": 16384, "num_predict": 1200}}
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


def parse_json(text):
    if not text:
        return None
    m = re.search(r"\{[\s\S]*\}", text)
    if not m:
        return None
    try:
        return json.loads(m.group(0))
    except Exception:
        return None


def build_new_summary(old, additions):
    if not additions:
        return old
    return old.rstrip() + "\n补充事实：\n" + "\n".join(f"- {a}" for a in additions)


def main():
    prepared = []
    for mid, query, summary, urls in mem_rows:
        src, used = select_source(query, summary, json.loads(urls))
        prepared.append({"mid": mid[:8], "query": query, "summary": summary, "src": src, "used": used})
    partial = WORK / "write_side_extractive.partial.jsonl"
    if partial.exists():
        partial.unlink()
    rows = []
    started = time.perf_counter()
    for i, it in enumerate(prepared, 1):
        text, err = call(it["query"], it["summary"], it["src"])
        parsed = parse_json(text)
        additions = parsed.get("additions") if isinstance(parsed, dict) else None
        conflicts = parsed.get("conflicts") if isinstance(parsed, dict) else None
        if isinstance(additions, list):
            additions = [str(x).strip() for x in additions if str(x).strip()][:8]
        else:
            additions = []
        if isinstance(conflicts, list):
            conflicts = [str(x).strip() for x in conflicts if str(x).strip()]
        else:
            conflicts = []
        status = "ok" if parsed is not None else "error"
        new = build_new_summary(it["summary"], additions) if status == "ok" else it["summary"]
        rec = {"memory_id": it["mid"], "original_query": it["query"],
               "old_summary": it["summary"], "new_summary": new,
               "additions": additions, "conflicts": conflicts,
               "sources_used": it["used"], "status": status,
               "error": err, "old_len": len(it["summary"]), "new_len": len(new)}
        rows.append(rec)
        with partial.open("a", encoding="utf-8") as f:
            f.write(json.dumps(rec, ensure_ascii=False) + "\n")
        if i % 5 == 0:
            ok = sum(1 for r in rows if r["status"] == "ok")
            print(f"[extract] {i}/50 ok={ok}", flush=True)
    (WORK / "write_side_extractive.json").write_text(json.dumps({
        "note": "第3步写侧 A/B：抽取式增强（原文保留 + 非冲突新事实追加 + 冲突只记录不写入）；"
                "本地 qwen2.5-7B 生成；不使用评测查询/参考答案/分数。",
        "meta": {"model": MODEL, "elapsed_s": round(time.perf_counter() - started, 1),
                 "ok": sum(1 for r in rows if r["status"] == "ok"),
                 "error": sum(1 for r in rows if r["status"] != "ok"),
                 "with_additions": sum(1 for r in rows if r["additions"]),
                 "with_conflicts": sum(1 for r in rows if r["conflicts"])},
        "records": rows,
    }, ensure_ascii=False, indent=1), encoding="utf-8")
    print("[done]", json.loads((WORK / "write_side_extractive.json").read_text(encoding="utf-8"))["meta"])


if __name__ == "__main__":
    main()
