# -*- coding: utf-8 -*-
"""第3步跨记忆：从“自己+邻居”的来源页抽取可追加事实（定性句 + 非冲突数字句）。

只读来源页与记忆自身查询/摘要；不看评测查询/参考答案/分数。
输出：write_side_crossmem_raw.json（候选 + 确定性选择，供后续批处理验证）。
"""
import json
import math
import re
import sqlite3
import sys
import io
from collections import Counter
from pathlib import Path

sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding="utf-8")
ROOT = Path(r"E:\GPT Researcher")
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "outputs/评测资产/长期情景记忆/v4/scripts"))

from gpt_researcher.memory.lexical_profile import tokenize  # noqa: E402
import p30_a6_write_side_extractive as base  # noqa: E402

DEV = ROOT / "outputs/评测资产/长期情景记忆/v4/dev"
WORK = ROOT / "outputs/评测资产/长期情景记忆/v4/frozen/work"
MAX_ADD = 3

STOP = set("研究 目标 关键 发现 包括 主要 来源 进行 以及 一个 通过 可以 可能 方面 相关 问题 结果 显示 表明 认为 这种 这些 其中 同时 目前 已经 需要 没有 不是 但是 因为 所以 如果 对于 关于 及其 分别 不同 重要 指出 提出 以及 这个 那个 我们 他们 它 其 之 和 与 及 或 等 被 将 把 对 在 是 为 有 也 就 都 而 从 到 上 中 下 不 很 更 最".split())


def content_tokens(text):
    return {t for t in tokenize(text) if len(t) >= 2 and not t.isdigit() and t not in STOP}


def raw_terms(text):
    return {x.lower() for x in re.findall(r"[A-Za-z][A-Za-z0-9\-]{2,}", text)}


def sentences(text):
    parts = re.split(r"(?<=[。！？；])", text)
    return [p.strip() for p in parts if 20 <= len(p.strip()) <= 220]


def chunks(text):
    out = []
    for line in re.split(r"\n+", text):
        line = line.strip()
        if 20 <= len(line) <= 500:
            out.append(line)
            continue
        for s in sentences(line):
            out.append(s)
    return out


def jaccard(a, b):
    if not a or not b:
        return 0
    return len(a & b) / len(a | b)


def numbers(text):
    return re.findall(r"\d+(?:\.\d+)?", text)


# 读取记忆与来源图
conn = sqlite3.connect(DEV.parent / "scripts/rebuilt_mem_v3_from_qdrant.sqlite3")
mem = {}
for mid, q, s, urls in conn.execute("SELECT id, query, summary, source_urls FROM episodic_memories"):
    mem[mid[:8]] = {"query": q, "summary": s, "urls": json.loads(urls)}
graph = json.loads((WORK / "source_graph.json").read_text(encoding="utf-8"))
candidates = graph["candidates"]
assert len(mem) == len(candidates) == 50

# 文档频率（用于找稀有目标词）
summary_tokens = {mid: content_tokens(v["summary"] + " " + v["query"]) for mid, v in mem.items()}
df = Counter()
for toks in summary_tokens.values():
    for t in toks:
        df[t] += 1
summary_numbers = {mid: set(numbers(v["summary"])) for mid, v in mem.items()}
summary_sent_tokens = {mid: [content_tokens(x) for x in sentences(v["summary"])] for mid, v in mem.items()}
summary_sent_numbers = {mid: [set(numbers(x)) for x in sentences(v["summary"])] for mid, v in mem.items()}

rows = []
for mid, v in mem.items():
    query, summary = v["query"], v["summary"]
    q_tokens = content_tokens(query)
    t_tokens = content_tokens(query + " " + summary)
    target = {t for t in t_tokens if df[t] <= 10 or t in q_tokens}
    target_raw = raw_terms(query + " " + summary)
    cands = []
    conflicts = []
    for c in candidates[mid]:
        p = c.get("path")
        if not p:
            continue
        fp = ROOT / p.replace(chr(92), "/")
        if not fp.exists():
            continue
        text = fp.read_text(encoding="utf-8", errors="ignore")
        for s in chunks(text):
            if any(jaccard(content_tokens(s), x) > 0.5 for x in summary_sent_tokens[mid]):
                continue
            st = content_tokens(s)
            sr = raw_terms(s)
            hits = (st & target) | (sr & target_raw)
            if not hits:
                continue
            nums = numbers(s)
            is_numeric = bool(nums)
            novel = st - summary_tokens[mid]
            if not is_numeric and len(novel) < 2:
                continue
            if is_numeric:
                # 重复数字直接跳过；同一目标词在摘要里有不同数字 → 冲突，只记录
                if set(nums) & summary_numbers[mid]:
                    continue
                conflict = False
                for term in hits:
                    if term in summary_tokens[mid]:
                        # 找摘要里含该词且有数字的句子
                        for sent_toks, sent_nums in zip(summary_sent_tokens[mid], summary_sent_numbers[mid]):
                            if term in sent_toks and sent_nums and not (set(nums) & sent_nums):
                                conflict = True
                                break
                    if conflict:
                        break
                if conflict:
                    conflicts.append({"text": s, "source_memory_id": c["source_memory_id"],
                                      "source_url": c["url"], "relation": c["relation"],
                                      "reason": "same_entity_different_number"})
                    continue
            q_hits = content_tokens(query) & st
            score = len(hits) + 2 * len(q_hits) + 0.5 * len(novel) + (0.5 if is_numeric else 0)
            cands.append({"text": s, "kind": "numeric" if is_numeric else "qualitative",
                          "source_memory_id": c["source_memory_id"], "source_url": c["url"],
                          "relation": c["relation"], "score": round(score, 3)})
    # 去重 + 排序
    cands.sort(key=lambda x: -x["score"])
    uniq, seen = [], []
    for x in cands:
        st = content_tokens(x["text"])
        if any(jaccard(st, y) > 0.5 for y in seen):
            continue
        uniq.append(x)
        seen.append(st)
    # 选择：最多 3；至少 1 条邻居（若有）、至少 1 条数字（若有）
    selected = []
    if any(x["relation"] == "neighbor" for x in uniq):
        selected.append(next(x for x in uniq if x["relation"] == "neighbor"))
    if any(x["kind"] == "numeric" for x in uniq):
        n = next((x for x in uniq if x["kind"] == "numeric" and x not in selected), None)
        if n:
            selected.append(n)
    for x in uniq:
        if len(selected) >= MAX_ADD:
            break
        if x not in selected:
            selected.append(x)
    selected = selected[:MAX_ADD]
    new = summary
    if selected:
        new = summary.rstrip() + "\n补充事实（来源页）：\n" + "\n".join(
            f"- [{x['kind']}] {x['text']}（来源：{x['source_url']}；记忆 {x['source_memory_id']}）"
            for x in selected)
    rows.append({"memory_id": mid, "query": query, "old_summary": summary,
                 "candidates": uniq[:10], "selected": selected,
                 "conflicts": conflicts, "new_summary": new,
                 "status": "ok", "old_len": len(summary), "new_len": len(new)})

(WORK / "write_side_crossmem_raw.json").write_text(json.dumps({
    "note": "跨记忆抽取（确定性）：自己+邻居来源页；定性句+非冲突数字句；逐字句；冲突只记录。",
    "meta": {"memories": len(rows),
             "changed": sum(1 for r in rows if r["selected"]),
             "selected": sum(len(r["selected"]) for r in rows),
             "conflicts": sum(len(r["conflicts"]) for r in rows)},
    "records": rows,
}, ensure_ascii=False, indent=1), encoding="utf-8")
print("changed:", sum(1 for r in rows if r["selected"]), "/", len(rows),
      "selected:", sum(len(r["selected"]) for r in rows),
      "conflicts:", sum(len(r["conflicts"]) for r in rows))
for mid in ["f3b4dbaf", "5af13502", "b9400a90"]:
    r = next(x for x in rows if x["memory_id"] == mid)
    print("====", mid, "selected:", len(r["selected"]), "conflicts:", len(r["conflicts"]))
    for x in r["selected"]:
        print("  +", x["kind"], x["relation"], x["text"][:160], "|", x["source_memory_id"])
    for x in r["conflicts"][:3]:
        print("  !", x["text"][:160], "|", x["source_memory_id"], x["reason"])
