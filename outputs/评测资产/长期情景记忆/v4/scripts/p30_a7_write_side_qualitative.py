# -*- coding: utf-8 -*-
"""第3步写侧 A/B：确定性抽取式增强（只追加来源页的“非数字定性事实”，原文一字不改）。

规则（通用、可复现、无模型生成）：
- 候选句：来源页相关段落里，长度 20–220 字、不含任何数字、与原文摘要无高重叠；
- 必须与记忆自己的查询/摘要至少有 1 个实词重叠，且有至少 2 个原文没有的新实词；
- 每条记忆最多追加 3 句，带来源页 URL；
- 原文摘要原样保留，所以不会丢数字，也不会把来源页的冲突数字带进记忆。
输出：write_side_qualitative.json。
"""
import json
import re
import sqlite3
import sys
import io
from pathlib import Path

sys.path.insert(0, str(Path(r"E:\GPT Researcher")))
sys.path.insert(0, str(Path(r"E:\GPT Researcher\outputs\memory_eval_v4\scripts")))

from gpt_researcher.memory.lexical_profile import tokenize  # noqa: E402
import p30_a6_write_side_extractive as base  # noqa: E402

ROOT = Path(r"E:\GPT Researcher")
DEV = ROOT / "outputs/评测资产/长期情景记忆/v4/dev"
WORK = ROOT / "outputs/评测资产/长期情景记忆/v4/frozen/work"
MAX_ADD = 3

STOP = set("研究 目标 关键 发现 包括 主要 来源 进行 以及 一个 通过 可以 可能 方面 相关 问题 结果 显示 表明 认为 这种 这些 其中 同时 目前 已经 需要 没有 不是 但是 因为 所以 如果 对于 关于 及其 分别 不同 重要 指出 提出".split())


def content_tokens(text):
    return {t for t in tokenize(text) if len(t) >= 2 and not t.isdigit() and t not in STOP}


def sentences(text):
    parts = re.split(r"(?<=[。！？；])", text)
    return [p.strip() for p in parts if 20 <= len(p.strip()) <= 220]


def jaccard(a, b):
    if not a or not b:
        return 0
    return len(a & b) / len(a | b)


prepared = []
for mid, query, summary, urls in base.mem_rows:
    src, used = base.select_source(query, summary, json.loads(urls))
    prepared.append({"mid": mid[:8], "query": query, "summary": summary, "src": src, "used": used})

rows = []
for it in prepared:
    old = it["summary"]
    old_sents = [content_tokens(x) for x in sentences(old)]
    old_tokens = content_tokens(old)
    q_tokens = content_tokens(it["query"] + " " + old)
    cands = []
    for s in sentences(it["src"]):
        if re.search(r"\d", s):
            continue
        st = content_tokens(s)
        novel = st - old_tokens
        overlap = st & q_tokens
        if len(novel) < 2 or not overlap:
            continue
        if any(jaccard(st, x) > 0.5 for x in old_sents):
            continue
        cands.append((len(overlap) + 0.5 * len(novel), s, it["src"][:0]))
    # 去重候选句
    cands.sort(key=lambda x: -x[0])
    chosen = []
    seen = []
    for score, s, _ in cands:
        st = content_tokens(s)
        if any(jaccard(st, x) > 0.5 for x in seen):
            continue
        chosen.append(s)
        seen.append(st)
        if len(chosen) >= MAX_ADD:
            break
    new = old
    if chosen:
        new = old.rstrip() + "\n补充事实（来源页）：\n" + "\n".join(f"- {s}" for s in chosen)
    rows.append({"memory_id": it["mid"], "original_query": it["query"],
                 "old_summary": old, "new_summary": new,
                 "additions": chosen, "sources_used": it["used"],
                 "old_len": len(old), "new_len": len(new), "status": "ok"})

(WORK / "write_side_qualitative.json").write_text(json.dumps({
    "note": "第3步写侧 A/B：确定性抽取式定性事实追加（不含数字、不重复、不改原文）；无模型生成。",
    "meta": {"memories": len(rows),
             "changed": sum(1 for r in rows if r["additions"]),
             "additions": sum(len(r["additions"]) for r in rows)},
    "records": rows,
}, ensure_ascii=False, indent=1), encoding="utf-8")
print("changed:", sum(1 for r in rows if r["additions"]), "/", len(rows),
      "additions:", sum(len(r["additions"]) for r in rows))
for mid in ["f3b4dbaf", "5af13502", "b9400a90"]:
    r = next(x for x in rows if x["memory_id"] == mid)
    print("====", mid, "additions:", len(r["additions"]))
    for a in r["additions"]:
        print("  -", a[:120])
