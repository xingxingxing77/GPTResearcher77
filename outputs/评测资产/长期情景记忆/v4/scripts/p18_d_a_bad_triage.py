# -*- coding: utf-8 -*-
"""Mechanical triage of the 24 A-class bad entries for report 14.

For each bad top5 entry we compute:
  - numbers in the query that also appear in the bad memory's summary
  - character-bigram Jaccard between bad summary and evidence summary
Flag candidates for human adjudication (NOT a verdict).
"""
import json
import re
import sys
from pathlib import Path

ROOT = Path(r"E:\GPT Researcher")
DEV = ROOT / "outputs/评测资产/长期情景记忆/v4/dev"
sys.path.insert(0, str(ROOT))
from gpt_researcher.memory.episodic_memory import _extract_years  # noqa: E402

T = 3.0
dev = json.loads((DEV / "dev_set_draft.json").read_text(encoding="utf-8"))
scores = json.loads((DEV / "rerank_scores_k20_10.json").read_text(encoding="utf-8"))
mft = json.loads((DEV / "memory_full_text.json").read_text(encoding="utf-8"))
summary = {m["memory_id"]: m["summary"] for m in mft}
mquery = {m["memory_id"]: m["query"] for m in mft}
base = json.loads((DEV / "p18_b_judge_cache.json").read_text(encoding="utf-8"))
corpus = json.loads((ROOT / "outputs/评测资产/长期情景记忆/v3/corpus_v3.json").read_text(encoding="utf-8"))["corpus"]
mtopic = {m["memory_id"]: c["topic"] for m in mft for c in corpus if c["query"] == m["query"]}


def bigrams(t):
    return {t[i:i + 2] for i in range(len(t) - 1)}


def jac(a, b):
    A, B = bigrams(a), bigrams(b)
    return round(len(A & B) / max(1, len(A | B)), 3)


def numbers(t):
    return {x for x in re.findall(r"\d+(?:\.\d+)?", t) if len(x) >= 2}


rows = []
for q in dev["queries"]:
    if q["label"] == "irrelevant":
        continue
    sm = scores[q["id"]].get("scores", {})
    passing = [m for m, s in sorted(sm.items(), key=lambda kv: (-kv[1], kv[0])) if s >= T]
    qy = _extract_years(q["q"])
    if qy:
        passing = [m for m in passing
                   if not (_extract_years(q["q"] + " " + summary[m])
                           and qy.isdisjoint(_extract_years(q["q"] + " " + summary[m])))]
    pool = passing[:8]
    sig = f"{q['id']}|{'|'.join(pool)}"
    appr = base.get(sig)
    kept = pool if appr is None else [m for i, m in enumerate(pool) if i in set(appr)]
    top5 = kept[:5]
    ev = set(q.get("evidence") or [])
    if not any(m in ev for m in top5):
        continue
    ev_mem = next(m for m in top5 if m in ev)
    q_nums = numbers(q["q"])
    for m in top5:
        if m in ev:
            continue
        shared_nums = sorted(q_nums & numbers(summary[m]))
        overlap = jac(summary[m], summary[ev_mem])
        flag = "疑似等价答案（待人工裁定）" if (overlap >= 0.30 or (q_nums and shared_nums)) else "疑似真干扰（待人工裁定）"
        rows.append({
            "qid": q["id"], "query": q["q"], "label": q["label"], "theme": q["theme"],
            "bad_memory": m, "memory_topic": mtopic.get(m, "?"), "memory_own_query": mquery.get(m, "?"),
            "bigram_jaccard_with_evidence_summary": overlap,
            "shared_numbers": shared_nums,
            "mechanical_flag": flag,
            "bad_summary": summary[m][:220],
            "evidence_summary": summary[ev_mem][:220],
        })

counts = {}
for r in rows:
    counts[r["mechanical_flag"]] = counts.get(r["mechanical_flag"], 0) + 1
(ROOT / ".tmp/a_bad_triage.json").write_text(json.dumps({"counts": counts, "rows": rows}, ensure_ascii=False, indent=1), encoding="utf-8")

lines = [
    "# 24 条“证据在前五”错误条目的机械分诊（仅供人工裁定）",
    "",
    "| 查询 | 错误记忆 | 记忆主题 | 与证据摘要二元组重合 | 查询数字在错误摘要中出现 | 机械标记 |",
    "|---|---|---|---|---|---|",
]
for r in rows:
    lines.append(
        f"| {r['qid']} | {r['bad_memory']} | {r['memory_topic']} | {r['bigram_jaccard_with_evidence_summary']} "
        f"| {','.join(r['shared_numbers']) or '-'} | {r['mechanical_flag']} |"
    )
(ROOT / ".tmp/a_bad_triage.md").write_text("\n".join(lines), encoding="utf-8")
print(json.dumps(counts, ensure_ascii=False))
