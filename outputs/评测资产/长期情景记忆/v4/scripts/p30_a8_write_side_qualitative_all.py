# -*- coding: utf-8 -*-
"""第3步写侧 A/B：确定性抽取式定性事实追加（扫全部来源页句子；原文不改；无数字句）。

候选句：来自该记忆的任意缓存来源页；不含数字；20–220 字；与记忆自己的查询/摘要至少 2 个实词重合；
至少 2 个原文没有的新实词；与原文句子不高度重复。每条记忆最多追加 3 句，带来源 URL。
输出：write_side_qualitative.json（覆盖上一版）。
"""
import json
import re
import sys
import io
from pathlib import Path

sys.path.insert(0, str(Path(r"E:\GPT Researcher")))
sys.path.insert(0, str(Path(r"E:\GPT Researcher\outputs\memory_eval_v4\scripts")))

from gpt_researcher.memory.lexical_profile import tokenize  # noqa: E402
import p30_a6_write_side_extractive as base  # noqa: E402

ROOT = Path(r"E:\GPT Researcher")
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


rows = []
for mid, query, summary, urls in base.mem_rows:
    old = summary
    old_sents = [content_tokens(x) for x in sentences(old)]
    old_tokens = content_tokens(old)
    q_tokens = content_tokens(query + " " + old)
    cands = []
    for u in json.loads(urls):
        p = base.url2path.get(u)
        if not p:
            continue
        fp = ROOT / p.replace(chr(92), "/")
        if not fp.exists():
            continue
        text = fp.read_text(encoding="utf-8", errors="ignore")
        for s in sentences(text):
            if re.search(r"\d", s):
                continue
            st = content_tokens(s)
            novel = st - old_tokens
            overlap = st & q_tokens
            if len(novel) < 2 or len(overlap) < 2:
                continue
            if any(jaccard(st, x) > 0.5 for x in old_sents):
                continue
            cands.append((len(overlap) + 0.5 * len(novel), u, s, st))
    cands.sort(key=lambda x: -x[0])
    chosen, seen = [], []
    for score, u, s, st in cands:
        if any(jaccard(st, x) > 0.5 for x in seen):
            continue
        chosen.append((u, s))
        seen.append(st)
        if len(chosen) >= MAX_ADD:
            break
    new = old
    if chosen:
        new = old.rstrip() + "\n补充事实（来源页）：\n" + "\n".join(f"- {s}（来源：{u}）" for u, s in chosen)
    rows.append({"memory_id": mid[:8], "original_query": query,
                 "old_summary": old, "new_summary": new,
                 "additions": [{"text": s, "source": u} for u, s in chosen],
                 "old_len": len(old), "new_len": len(new), "status": "ok"})

(WORK / "write_side_qualitative.json").write_text(json.dumps({
    "note": "第3步写侧 A/B：确定性抽取式定性事实追加（扫全部来源页；不含数字；不改原文；无模型生成）。",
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
        print("  -", a["text"][:140], "|", a["source"][:60])
