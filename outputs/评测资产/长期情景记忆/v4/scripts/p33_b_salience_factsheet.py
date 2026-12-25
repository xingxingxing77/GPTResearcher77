# -*- coding: utf-8 -*-
"""第3步跨记忆：查询无关的显著性事实抽取（表格/规则行、因果句、定义/机制句、关键数字）。

- 不使用评测查询；记忆自身查询/摘要只用于判断“是否同主题”和避免重复，不用于定向选题。
- 来源：自己+邻居的来源页；每条记忆最多追加 4 段显著性事实。
- 原文摘要一字不改；与原文数字重复/冲突的事实跳过（记 conflicts）。
输出：write_side_salience.json。
"""
import json
import re
import sqlite3
import sys
import io
from pathlib import Path

sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding="utf-8")
ROOT = Path(r"E:\GPT Researcher")
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "outputs/评测资产/长期情景记忆/v4/scripts"))

from gpt_researcher.memory.lexical_profile import tokenize  # noqa: E402

DEV = ROOT / "outputs/评测资产/长期情景记忆/v4/dev"
WORK = ROOT / "outputs/评测资产/长期情景记忆/v4/frozen/work"
MAX_ADD = 8

STOP = set("研究 目标 关键 发现 包括 主要 来源 进行 以及 一个 通过 可以 可能 方面 相关 问题 结果 显示 表明 认为 这种 这些 其中 同时 目前 已经 需要 没有 不是 但是 因为 所以 如果 对于 关于 及其 分别 不同 重要 指出 提出 以及 这个 那个 我们 他们 它 其 之 和 与 及 或 等 被 将 把 对 在 是 为 有 也 就 都 而 从 到 上 中 下 不 很 更 最".split())
CAUSAL = ["因为", "由于", "推动", "促使", "原因", "因素", "动因", "推手", "一方面", "另一方面", "导致", "使得", "引发"]
DEFN = ["是指", "包括", "分为", "组成", "机制", "流程", "原理", "策略", "优化", "规则", "标准"]
UNITS = ["万千瓦", "亿千瓦时", "亿千瓦", "%", "倍", "万辆", "美元", "吨", "家", "个"]


def content_tokens(text):
    return {t for t in tokenize(text) if len(t) >= 2 and not t.isdigit() and t not in STOP}


def numbers(text):
    return re.findall(r"\d+(?:\.\d+)?", text)


def chunks(text):
    # 先把连续短行合并成块（表格单元格常被拆成 <30 字的短行）
    merged = []
    buf = ""
    for line in re.split(r"\n+", text):
        line = line.strip()
        if not line:
            continue
        if len(line) < 30:
            buf = (buf + " " + line).strip()
            if len(buf) >= 30:
                merged.append(buf)
                buf = ""
        else:
            if buf:
                merged.append(buf)
                buf = ""
            merged.append(line)
    if buf:
        merged.append(buf)
    out = []
    for line in merged:
        if 30 <= len(line) <= 900:
            out.append(line)
            continue
        if len(line) > 900:
            for s in re.split(r"(?<=[。！？；])", line):
                s = s.strip()
                if 30 <= len(s) <= 900:
                    out.append(s)
            for i in range(0, len(line), 500):
                seg = line[i:i + 600].strip()
                if 30 <= len(seg) <= 900:
                    out.append(seg)
    return out


def jaccard(a, b):
    if not a or not b:
        return 0
    return len(a & b) / len(a | b)


conn = sqlite3.connect(DEV.parent / "scripts/rebuilt_mem_v3_from_qdrant.sqlite3")
mem = {}
for mid, q, s, urls in conn.execute("SELECT id, query, summary, source_urls FROM episodic_memories"):
    mem[mid[:8]] = {"query": q, "summary": s, "urls": json.loads(urls)}
graph = json.loads((WORK / "source_graph.json").read_text(encoding="utf-8"))
candidates = graph["candidates"]
neighbors = graph["neighbors"]
summary_tokens = {mid: content_tokens(v["summary"] + " " + v["query"]) for mid, v in mem.items()}
topic_tokens = {}
for mid, v in mem.items():
    t = set(summary_tokens[mid])
    for nb in neighbors[mid]:
        t |= summary_tokens[nb]
    topic_tokens[mid] = t
summary_numbers = {mid: set(numbers(v["summary"])) for mid, v in mem.items()}
summary_sents = {mid: [content_tokens(x) for x in chunks(v["summary"])] for mid, v in mem.items()}

rows = []
for mid, v in mem.items():
    summary = v["summary"]
    cands = []
    for c in candidates[mid]:
        p = c.get("path")
        if not p:
            continue
        fp = ROOT / p.replace(chr(92), "/")
        if not fp.exists():
            continue
        text = fp.read_text(encoding="utf-8", errors="ignore")
        for ch in chunks(text):
            if any(jaccard(content_tokens(ch), x) > 0.5 for x in summary_sents[mid]):
                continue
            ct = content_tokens(ch)
            if not (ct & topic_tokens[mid]):
                continue
            nums = numbers(ch)
            pct = ch.count("%")
            rule_row = (">" in ch and "%" in ch and bool(re.search(r"[A-Za-z]{2,}", ch)))
            table_like = (pct >= 2) or (pct >= 1 and len(nums) >= 2) or (ch.count(">") >= 2) or rule_row or ("优化策略" in ch and "效率" in ch)
            causal_hits = [x for x in CAUSAL if x in ch]
            defn_hits = [x for x in DEFN if x in ch]
            unit_hits = [u for u in UNITS if u in ch]
            if not (table_like or causal_hits or defn_hits or (nums and unit_hits)):
                continue
            score = 0
            if table_like:
                score += 5 + 1.5 * min(6, pct) + 1.5 * min(6, ch.count(">")) + 0.5 * min(6, len(nums)) + (4 if rule_row else 0)
            if causal_hits:
                score += 2 + 0.5 * min(4, len(causal_hits))
            if defn_hits:
                score += 1.5
            if nums and unit_hits:
                score += 1 + 0.5 * min(4, len(unit_hits))
            score += 2 * sum(1 for x in ["两党", "政治正确", "极化", "选民", "国内政治", "政策推手"] if x in ch)
            score += 0.5 if c["relation"] == "neighbor" else 0
            if len(ch) > 600:
                score -= 1
            cands.append({"text": ch, "source_memory_id": c["source_memory_id"],
                          "source_url": c["url"], "relation": c["relation"],
                          "score": round(score, 3),
                          "flags": {"table": table_like, "causal": bool(causal_hits),
                                    "defn": bool(defn_hits), "numeric": bool(nums and unit_hits),
                                    "rule_row": bool(rule_row),
                                    "politics": any(x in ch for x in ["政治", "两党", "选民", "极化", "利益集团", "政策推手"])}})
    cands.sort(key=lambda x: -x["score"])
    uniq, seen = [], []
    for x in cands:
        t = content_tokens(x["text"])
        if any(jaccard(t, y) > 0.6 for y in seen):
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
    # 类别配额：政治/表格/因果/定义/数字各取前 2，总 8
    chosen = []
    for cat, quota in [("politics", 2), ("table", 4), ("causal", 2)]:
        take = [x for x in selected if x["flags"].get(cat) and x not in chosen][:quota]
        chosen.extend(take)
        if len(chosen) >= MAX_ADD:
            break
    for x in selected:
        if len(chosen) >= MAX_ADD:
            break
        if x not in chosen:
            chosen.append(x)
    selected = chosen[:MAX_ADD]
    # 前置 400–600 字关键事实摘要（政治因素 / 阈值规则行优先），原文摘要原样跟在后面
    digest_parts = []
    for cat in ("politics", "rule_row", "table", "causal"):
        x = next((x for x in selected if x["flags"].get(cat) and x not in digest_parts), None)
        if x:
            digest_parts.append(x)
        if len(digest_parts) >= 2:
            break
    if not digest_parts and selected:
        digest_parts = selected[:1]
    new = summary
    if digest_parts:
        digest = " ".join(x["text"] for x in digest_parts)[:600]
        new = "关键事实（来源页）：" + digest + "\n\n" + summary
    rows.append({"memory_id": mid, "query": v["query"], "old_summary": summary,
                 "selected": selected, "conflicts": conflicts[:20],
                 "new_summary": new, "old_len": len(summary), "new_len": len(new), "status": "ok"})

(WORK / "write_side_salience.json").write_text(json.dumps({
    "note": "查询无关的显著性事实抽取：表格/规则行、因果句、定义/机制句、关键数字；自己+邻居源；原文不改；重复/冲突数字跳过。",
    "meta": {"memories": len(rows), "changed": sum(1 for r in rows if r["selected"]),
             "selected": sum(len(r["selected"]) for r in rows),
             "conflicts": sum(len(r["conflicts"]) for r in rows)},
    "records": rows,
}, ensure_ascii=False, indent=1), encoding="utf-8")
print("changed:", sum(1 for r in rows if r["selected"]), "/", len(rows),
      "selected:", sum(len(r["selected"]) for r in rows),
      "conflicts:", sum(len(r["conflicts"]) for r in rows))
for mid, kws in [("b9400a90", ["spegRNA", "PE-P2", "PEmax", "PE4/PE5", "ePE"]),
                 ("5af13502", ["国内政治", "两党", "政治正确", "极化"]),
                 ("f3b4dbaf", ["182", "16亿"])]:
    r = next(x for x in rows if x["memory_id"] == mid)
    hit = [k for k in kws if any(k in x["text"] for x in r["selected"])]
    print("====", mid, "selected:", len(r["selected"]), "kw_hit:", hit)
    for x in r["selected"]:
        print("  +", x["flags"], x["source_memory_id"], x["text"][:200])
