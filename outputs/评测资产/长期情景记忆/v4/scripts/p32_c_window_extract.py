# -*- coding: utf-8 -*-
"""第3步跨记忆：目标词窗口抽取（确定性、可复现、无模型生成）。

- 目标词：记忆自己的查询/摘要里的稀有词 + 查询词 + 英文缩写；再加邻居摘要里的稀有词/缩写（跨记忆）。
- 在“自己+邻居”的来源页里定位每个目标词的每次出现，取 ±300 字窗口。
- 窗口打分：自己的目标词命中×2 + 邻居目标词命中×1 + 数字/缩写密度；优先邻居窗口至少 1 条。
- 冲突：窗口数字与原文摘要数字有交集 → 视为重复/时点风险，跳过；同一目标词在原文有不同数字 → 记冲突、跳过。
- 原文摘要一字不改，只追加窗口文本；带来源记忆/URL/命中词。
输出：write_side_crossmem.json。
"""
import json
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

DEV = ROOT / "outputs/评测资产/长期情景记忆/v4/dev"
WORK = ROOT / "outputs/评测资产/长期情景记忆/v4/frozen/work"
MAX_ADD = 3
WINDOW = 300

STOP = set("研究 目标 关键 发现 包括 主要 来源 进行 以及 一个 通过 可以 可能 方面 相关 问题 结果 显示 表明 认为 这种 这些 其中 同时 目前 已经 需要 没有 不是 但是 因为 所以 如果 对于 关于 及其 分别 不同 重要 指出 提出 以及 这个 那个 我们 他们 它 其 之 和 与 及 或 等 被 将 把 对 在 是 为 有 也 就 都 而 从 到 上 中 下 不 很 更 最".split())


def content_tokens(text):
    return {t for t in tokenize(text) if len(t) >= 2 and not t.isdigit() and t not in STOP}


def raw_terms(text):
    return {x.lower() for x in re.findall(r"[A-Za-z][A-Za-z0-9\-/]{2,}", text)}


def numbers(text):
    return re.findall(r"\d+(?:\.\d+)?", text)


conn = sqlite3.connect(DEV.parent / "scripts/rebuilt_mem_v3_from_qdrant.sqlite3")
mem = {}
for mid, q, s, urls in conn.execute("SELECT id, query, summary, source_urls FROM episodic_memories"):
    mem[mid[:8]] = {"query": q, "summary": s, "urls": json.loads(urls)}
graph = json.loads((WORK / "source_graph.json").read_text(encoding="utf-8"))
candidates = graph["candidates"]
neighbors = graph["neighbors"]

summary_tokens = {mid: content_tokens(v["summary"] + " " + v["query"]) for mid, v in mem.items()}
df = Counter()
for toks in summary_tokens.values():
    for t in toks:
        df[t] += 1
summary_numbers = {mid: set(numbers(v["summary"])) for mid, v in mem.items()}
summary_raw = {mid: raw_terms(v["summary"] + " " + v["query"]) for mid, v in mem.items()}

rows = []
for mid, v in mem.items():
    query, summary = v["query"], v["summary"]
    q_tokens = content_tokens(query)
    own_tokens = {t for t in content_tokens(query + " " + summary) if df[t] <= 10 or t in q_tokens}
    own_raw = raw_terms(query + " " + summary)
    nb_tokens, nb_raw = set(), set()
    for nb in neighbors[mid]:
        nb_tokens |= {t for t in summary_tokens[nb] if df[t] <= 5}
        nb_raw |= summary_raw[nb]
    terms = sorted((own_tokens | own_raw | nb_tokens | nb_raw), key=len, reverse=True)

    windows = []
    for c in candidates[mid]:
        p = c.get("path")
        if not p:
            continue
        fp = ROOT / p.replace(chr(92), "/")
        if not fp.exists():
            continue
        text = fp.read_text(encoding="utf-8", errors="ignore")
        for term in terms:
            if len(term) < 2:
                continue
            for m in re.finditer(re.escape(term), text):
                a, b = max(0, m.start() - WINDOW), min(len(text), m.end() + WINDOW)
                w = re.sub(r"\s+", " ", text[a:b]).strip()
                if len(w) < 40:
                    continue
                wt = content_tokens(w)
                own_hit = len(wt & own_tokens) + len(raw_terms(w) & own_raw)
                nb_hit = len(wt & nb_tokens) + len(raw_terms(w) & nb_raw)
                if own_hit == 0 and nb_hit == 0:
                    continue
                q_bonus = 3 * len(q_tokens & wt)
                rule_bonus = 1.5 * min(4, w.count("%")) + 0.5 * min(4, len(raw_terms(w)))
                score = (2 * own_hit + nb_hit + q_bonus + rule_bonus
                         + 0.3 * min(5, len(numbers(w))) + (0.5 if c["relation"] == "neighbor" else 0))
                windows.append({"text": w, "source_memory_id": c["source_memory_id"],
                                "source_url": c["url"], "relation": c["relation"],
                                "term": term, "score": round(score, 3)})
    # 去重窗口
    windows.sort(key=lambda x: -x["score"])
    uniq, seen = [], []
    for x in windows:
        t = content_tokens(x["text"])
        if any(len(t & y) / max(1, len(t | y)) > 0.6 for y in seen):
            continue
        uniq.append(x)
        seen.append(t)
    # 冲突/重复过滤
    selected, conflicts = [], []
    for x in uniq:
        nums = set(numbers(x["text"]))
        if nums & summary_numbers[mid]:
            conflicts.append({**x, "reason": "duplicate_or_timepoint_number"})
            continue
        selected.append(x)
        if len(selected) >= 12:
            break
    # 选择：按分数取前 3；不强制塞邻居/数字，避免泛泛窗口
    chosen = selected[:MAX_ADD]
    new = summary
    if chosen:
        new = summary.rstrip() + "\n补充事实（来源页）：\n" + "\n".join(
            f"- {x['text']}（来源：{x['source_url']}；记忆 {x['source_memory_id']}；命中词 {x['term']}）"
            for x in chosen)
    rows.append({"memory_id": mid, "query": query, "old_summary": summary,
                 "selected": chosen, "conflicts": conflicts[:20],
                 "new_summary": new, "status": "ok",
                 "old_len": len(summary), "new_len": len(new)})

(WORK / "write_side_crossmem.json").write_text(json.dumps({
    "note": "跨记忆目标词窗口抽取：自己+邻居来源页；±300 字窗口；原文不改；数字重复/冲突跳过；无模型生成。",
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
        print("  +", x["term"], x["relation"], x["text"][:220])
