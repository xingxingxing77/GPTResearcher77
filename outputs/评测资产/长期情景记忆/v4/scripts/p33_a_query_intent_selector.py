# -*- coding: utf-8 -*-
"""第3步跨记忆事实选择器：查询意图槽位（主体/属性/问法）+ 主体-属性邻近窗口 + 类型偏好。

只读记忆自身查询/摘要与来源图；不看评测查询/参考答案/分数。
输出：write_side_intent.json（候选/选中/冲突），先做 3 条案例质检。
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

import jieba.posseg as pseg  # noqa: E402
from gpt_researcher.memory.lexical_profile import tokenize  # noqa: E402

DEV = ROOT / "outputs/评测资产/长期情景记忆/v4/dev"
WORK = ROOT / "outputs/评测资产/长期情景记忆/v4/frozen/work"
MAX_ADD = 3
WINDOW = 220

STOP = set("研究 目标 关键 发现 包括 主要 来源 进行 以及 一个 通过 可以 可能 方面 相关 问题 结果 显示 表明 认为 这种 这些 其中 同时 目前 已经 需要 没有 不是 但是 因为 所以 如果 对于 关于 及其 分别 不同 重要 指出 提出 以及 这个 那个 我们 他们 它 其 之 和 与 及 或 等 被 将 把 对 在 是 为 有 也 就 都 而 从 到 上 中 下 不 很 更 最 什么 哪些 多少 怎么 如何 为什么 指 是否 分别 什么".split())
QUESTION_TAIL = re.compile(r"(是什么|有哪些|是多少|指什么|为什么|为何|如何|怎么|怎样|多少|哪些|吗|呢)[？?]?$")
CAUSAL_WORDS = ["因为", "由于", "推动", "促使", "原因", "因素", "动因", "推手", "一方面", "另一方面", "导致", "使得"]
RULE_WORDS = ["规则", "设计", "优化", "策略", "参数", "阈值", "标准", "版本", "效率", "机制", "流程"]


def content_tokens(text):
    return {t for t in tokenize(text) if len(t) >= 2 and not t.isdigit() and t not in STOP}


def raw_terms(text):
    return {x.lower() for x in re.findall(r"[A-Za-z][A-Za-z0-9\-/]{2,}", text)}


def numbers(text):
    return re.findall(r"\d+(?:\.\d+)?", text)


def question_type(q):
    if any(w in q for w in ["为什么", "原因", "动因", "因素", "为何"]):
        return "causal"
    if any(w in q for w in ["规则", "设计", "优化", "怎么", "如何", "方法", "策略", "参数", "流程"]):
        return "rule"
    if any(w in q for w in ["多少", "几", "装机", "发电量", "占比", "份额", "数量", "规模", "多少倍"]):
        return "metric"
    if any(w in q for w in ["哪些", "名单", "分别"]):
        return "list"
    return "general"


def slots(q):
    core = QUESTION_TAIL.sub("", q).strip()
    subject, attr = core, core
    for sep in ["中的", "的"]:
        if sep in core:
            a, b = core.split(sep, 1)
            if len(a) >= 2 and len(b) >= 2:
                subject, attr = a, b
                break
    subj = content_tokens(subject)
    att = content_tokens(attr)
    # 属性至少保留问法类型词；主体至少保留 query 里的实词
    if not att:
        att = set(content_tokens(q))
    if not subj:
        subj = set(content_tokens(q))
    return subj, att


conn = sqlite3.connect(DEV.parent / "scripts/rebuilt_mem_v3_from_qdrant.sqlite3")
mem = {}
for mid, q, s, urls in conn.execute("SELECT id, query, summary, source_urls FROM episodic_memories"):
    mem[mid[:8]] = {"query": q, "summary": s, "urls": json.loads(urls)}
graph = json.loads((WORK / "source_graph.json").read_text(encoding="utf-8"))
candidates = graph["candidates"]
summary_numbers = {mid: set(numbers(v["summary"])) for mid, v in mem.items()}

rows = []
for mid, v in mem.items():
    q, summary = v["query"], v["summary"]
    subj, att = slots(q)
    qtype = question_type(q)
    all_terms = subj | att | raw_terms(q)
    cands = []
    for c in candidates[mid]:
        p = c.get("path")
        if not p:
            continue
        fp = ROOT / p.replace(chr(92), "/")
        if not fp.exists():
            continue
        text = fp.read_text(encoding="utf-8", errors="ignore")
        for term in all_terms:
            if len(term) < 2:
                continue
            for m in re.finditer(re.escape(term), text):
                a, b = max(0, m.start() - WINDOW), min(len(text), m.end() + WINDOW)
                w = re.sub(r"\s+", " ", text[a:b]).strip()
                wt = content_tokens(w)
                sr = raw_terms(w)
                sh = (subj & wt) | (raw_terms(q) & sr)
                ah = (att & wt) | (raw_terms(q) & sr)
                if not sh or not ah:
                    continue
                # 主体-属性最近距离
                pos = []
                for t in (subj | raw_terms(q)):
                    i = w.find(t)
                    if i >= 0:
                        pos.append((i, "s"))
                for t in (att | raw_terms(q)):
                    i = w.find(t)
                    if i >= 0:
                        pos.append((i, "a"))
                dist = 9999
                for i, typ in pos:
                    for j, typ2 in pos:
                        if typ != typ2:
                            dist = min(dist, abs(i - j))
                prox = 3 if dist < 80 else (1.5 if dist < 200 else 0)
                type_bonus = 0
                if qtype == "causal":
                    type_bonus = 2 if any(x in w for x in CAUSAL_WORDS) else 0
                elif qtype == "rule":
                    type_bonus = 2 if any(x in w for x in RULE_WORDS) else 0
                    type_bonus += 1.5 * min(4, w.count("%"))
                elif qtype == "metric":
                    type_bonus = 2 if numbers(w) else 0
                    type_bonus += 1 if any(u in w for u in ["万千瓦", "亿千瓦时", "%", "倍", "万辆", "美元"]) else 0
                elif qtype == "list":
                    type_bonus = 1.5 if any(x in w for x in ["、", "分别", "包括", "名单"]) else 0
                score = 3 * len(sh) + 3 * len(ah) + prox + type_bonus + (0.5 if c["relation"] == "neighbor" else 0)
                cands.append({"text": w, "source_memory_id": c["source_memory_id"],
                              "source_url": c["url"], "relation": c["relation"],
                              "term": term, "qtype": qtype, "score": round(score, 3)})
    cands.sort(key=lambda x: -x["score"])
    uniq, seen = [], []
    for x in cands:
        t = content_tokens(x["text"])
        if any(len(t & y) / max(1, len(t | y)) > 0.6 for y in seen):
            continue
        uniq.append(x)
        seen.append(t)
    selected, conflicts = [], []
    for x in uniq:
        nums = set(numbers(x["text"]))
        if nums & summary_numbers[mid]:
            conflicts.append({**x, "reason": "duplicate_or_timepoint_number"})
            continue
        selected.append(x)
        if len(selected) >= 10:
            break
    chosen = selected[:MAX_ADD]
    new = summary
    if chosen:
        new = summary.rstrip() + "\n补充事实（来源页）：\n" + "\n".join(
            f"- {x['text']}（来源：{x['source_url']}；记忆 {x['source_memory_id']}；命中 {x['term']}）"
            for x in chosen)
    rows.append({"memory_id": mid, "query": q, "qtype": qtype,
                 "subject_terms": sorted(subj), "attribute_terms": sorted(att),
                 "selected": chosen, "conflicts": conflicts[:20],
                 "old_summary": summary, "new_summary": new,
                 "old_len": len(summary), "new_len": len(new), "status": "ok"})

(WORK / "write_side_intent.json").write_text(json.dumps({
    "note": "查询意图槽位 + 主体-属性邻近窗口 + 类型偏好的事实选择器（确定性，无模型生成）。",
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
    print("====", mid, "qtype", r["qtype"], "subject", r["subject_terms"], "attr", r["attribute_terms"])
    for x in r["selected"]:
        print("  +", x["term"], x["relation"], x["score"], x["text"][:220])
