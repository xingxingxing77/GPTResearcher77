# -*- coding: utf-8 -*-
"""plan/27 §1.3：新记忆与既有库的口径冲突检查（数字重叠探测，报告 36 D070 教训）。

输出 expansion_v8/conflict_report.json：
  对每条新记忆，找 3 字 Jaccard ≥0.20 的旧记忆（top5），比较数字集合；
  两边都有数字且数字集合不同 → 标 candidate_conflict，附摘要片段供人工判：
  同实体不同数字=冲突（打回/口径标注）；不同实体/不同口径=not_conflict。
"""
import io
import json
import re
import sqlite3
import sys
from pathlib import Path

sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding="utf-8")
ROOT = Path(r"E:\GPT Researcher")
DB = ROOT / "outputs/memory_eval_v4/data_gap_expanded2/mem_v3_expanded2.sqlite3"
BUILD = ROOT / "outputs/memory_eval_v4/expansion_v8/build_report.json"
OUT = ROOT / "outputs/memory_eval_v4/expansion_v8/conflict_report.json"

NUM_RE = re.compile(r"\d+(?:\.\d+)?%?")


def norm(s):
    return re.sub(r"\s+", "", s).lower()


def ngrams(s, n=3):
    return {s[i:i + n] for i in range(max(0, len(s) - n + 1))} if len(s) >= n else {s}


def nums(s):
    return sorted(set(NUM_RE.findall(s)))


conn = sqlite3.connect("file:" + str(DB).replace("\\", "/") + "?mode=ro", uri=True)
conn.row_factory = sqlite3.Row
rows = [dict(r) for r in conn.execute("SELECT id, query, summary FROM episodic_memories")]
conn.close()
build = json.loads(BUILD.read_text(encoding="utf-8"))
new_ids = {a["memory_id"] for a in build["added_detail"]}
new_rows = [r for r in rows if r["id"] in new_ids]
old_rows = [r for r in rows if r["id"] not in new_ids]
print(f"新记忆 {len(new_rows)} 条，旧记忆 {len(old_rows)} 条")

old_cache = [(r, ngrams(norm(r["summary"])), set(nums(r["summary"]))) for r in old_rows]
new_cache = [(r, ngrams(norm(r["summary"])), set(nums(r["summary"]))) for r in new_rows]

pairs = []


def compare(a, b, a_side, b_side, ga, gb, na, nb):
    union = len(ga | gb)
    if not union:
        return
    j = len(ga & gb) / union
    if j < 0.20 or not na or not nb or na == nb:
        return
    only_new = sorted(nb - na)
    only_old = sorted(na - nb)
    if not only_new and not only_old:
        return
    pairs.append({
        "new_id": (a if a_side == "new" else b)["id"],
        "new_theme_query": (a if a_side == "new" else b)["query"][:60],
        "new_summary": (a if a_side == "new" else b)["summary"][:260],
        "other_id": (b if a_side == "new" else a)["id"],
        "other_side": b_side,
        "other_query": (b if a_side == "new" else a)["query"][:60],
        "other_summary": (b if a_side == "new" else a)["summary"][:260],
        "jaccard_3gram": round(j, 3),
        "numbers_only_new": only_new,
        "numbers_only_other": only_old,
        "numbers_shared": sorted(na & nb),
    })


for nr, ng, nn in new_cache:
    sims = []
    for orow, og, on in old_cache:
        union = len(ng | og)
        if union and len(ng & og) / union >= 0.20:
            sims.append((len(ng & og) / union, orow, og, on))
    sims.sort(key=lambda x: -x[0])
    for j, orow, og, on in sims[:5]:
        compare(nr, orow, "new", "old", ng, og, nn, on)

for i, (nr, ng, nn) in enumerate(new_cache):
    for j in range(i + 1, len(new_cache)):
        orow, og, on = new_cache[j]
        compare(nr, orow, "new", "new", ng, og, nn, on)

pairs.sort(key=lambda p: -p["jaccard_3gram"])
doc = {
    "note": "口径冲突候选：同实体不同数字=冲突（打回/口径标注）；不同实体/不同口径=not_conflict。人工判后回填 resolution。",
    "thresholds": {"jaccard_3gram_min": 0.20, "topk_per_new": 5},
    "n_new": len(new_rows), "n_old": len(old_rows),
    "candidate_count": len(pairs),
    "candidates": pairs,
}
OUT.write_text(json.dumps(doc, ensure_ascii=False, indent=1), encoding="utf-8")
print(f"[done] 候选冲突 {len(pairs)} 对 -> {OUT}")
for p in pairs[:15]:
    print(f"- {p['new_id'][:8]} vs {p['other_id'][:8]} J={p['jaccard_3gram']} 新有{p['numbers_only_new'][:6]} 旧有{p['numbers_only_other'][:6]}")
    print(f"  新: {p['new_summary'][:80]}")
    print(f"  旧: {p['other_summary'][:80]}")
