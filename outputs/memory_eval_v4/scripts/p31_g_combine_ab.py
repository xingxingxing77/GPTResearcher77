# -*- coding: utf-8 -*-
"""冻结集 v2 上的写侧 A/B：原集合（基线分）vs 扩写集合（7 条扩写记忆）。

- 基线 arm：frozen_v2_final_scores.json（65 条，已独立盲评+复核+裁定）。
- 扩写 arm：扩写集合 S3 返回；7 条扩写记忆的条目用额外包新分，其余原文条目复用基线分。
- 输出：frozen_v2_enr_ab.json（总体/直接/部分/治疗查询/锚点一致性）。
"""
import json
import statistics
import sys
import io
from collections import defaultdict
from pathlib import Path

sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding="utf-8")
ROOT = Path(r"E:\GPT Researcher")
FROZEN = ROOT / "outputs/memory_eval_v4/frozen"
WORK = FROZEN / "work"
HANDOFF = ROOT / "outputs/memory_eval_v4/dev/handoff"

frozen = json.loads((FROZEN / "frozen_set_v2.json").read_text(encoding="utf-8"))
qmap = {q["id"]: q for q in frozen["queries"]}
relevant = [q for q in frozen["queries"] if q["label"] in ("direct", "partial")]
enr_summary = json.loads((WORK / "write_side_enriched_summary.json").read_text(encoding="utf-8"))
enriched_ids = {m["memory_id"] for m in enr_summary if m["enriched"]}
base_final = json.loads((WORK / "frozen_v2_final_scores.json").read_text(encoding="utf-8"))["rows"]
base_scores = {(r["qid"], r["memory_id"]): float(r["final_score"]) for r in base_final}
base_returns = json.loads((WORK / "frozen_v2_s3_returns.json").read_text(encoding="utf-8"))["returns"]
enr_returns = json.loads((WORK / "frozen_v2_enr_s3_returns.json").read_text(encoding="utf-8"))["returns"]
extra_key = json.loads((WORK / "frozen_v2_enr_extra_key.json").read_text(encoding="utf-8"))["mapping"]
extra_scores = {r["entry_id"]: float(r["score"]) for r in json.loads(
    (HANDOFF / "utility_scores_frozen_v2_enr_extra.json").read_text(encoding="utf-8"))}
extra_by_pair = {(m["qid"], m["memory_id"]): extra_scores[m["entry_id"]] for m in extra_key
                 if m["kind"] != "anchor"}


def qid_max(returns, score_lookup):
    by = defaultdict(list)
    for qid, items in returns.items():
        if qid not in qmap or qmap[qid]["label"] == "irrelevant":
            continue
        for it in items:
            s = score_lookup(qid, it["memory_id"])
            if s is not None:
                by[qid].append(s)
    return {q["id"]: (max(by[q["id"]]) if by.get(q["id"]) else None) for q in relevant}, by


def scorecard(by):
    out = {}
    for label in ("direct", "partial"):
        qs = [q for q in relevant if q["label"] == label]
        for th in (0.5, 0.75, 1.0):
            hit = sum(1 for q in qs if by.get(q["id"]) and max(by[q["id"]]) >= th)
            out[f"{label}_ge_{th}"] = {"hit": hit, "denominator": len(qs),
                                       "rate": round(hit / len(qs), 4)}
    for th in (0.5, 0.75, 1.0):
        hit = sum(1 for q in relevant if by.get(q["id"]) and max(by[q["id"]]) >= th)
        out[f"all_ge_{th}"] = {"hit": hit, "denominator": len(relevant),
                               "rate": round(hit / len(relevant), 4)}
    scores = [s for ss in by.values() for s in ss]
    out["entries"] = len(scores)
    out["entry_available_ge_0.5"] = round(sum(1 for s in scores if s >= 0.5) / len(scores), 4) if scores else None
    out["entry_mean"] = round(statistics.mean(scores), 4) if scores else None
    out["empty"] = sum(1 for q in relevant if not by.get(q["id"]))
    return out


base_max, base_by = qid_max(base_returns, lambda q, m: base_scores.get((q, m)))
enr_max, enr_by = qid_max(enr_returns, lambda q, m: extra_by_pair.get((q, m), base_scores.get((q, m))))

base_card, enr_card = scorecard(base_by), scorecard(enr_by)
treatment_qids = sorted({q["id"] for q in relevant if set(q.get("evidence") or []) & enriched_ids})
treated = [{"qid": q, "before": base_max[q], "after": enr_max[q],
            "evidence": qmap[q].get("evidence"),
            "enriched_evidence": sorted(set(qmap[q].get("evidence") or []) & enriched_ids)}
           for q in treatment_qids]
anchor = []
for m in extra_key:
    if m["kind"] != "anchor":
        continue
    b = base_scores.get((m["qid"], m["memory_id"]))
    a = extra_scores[m["entry_id"]]
    anchor.append({"qid": m["qid"], "memory_id": m["memory_id"], "baseline": b, "new": a,
                   "delta": None if b is None else round(a - b, 2)})

(WORK / "frozen_v2_enr_ab.json").write_text(json.dumps({
    "note": "冻结集 v2 写侧 A/B：原集合（基线分）vs 报告 26 的 7 条扩写集合；只对 7 条扩写记忆的返回条目新评，其余复用基线分。",
    "enriched_ids": sorted(enriched_ids),
    "baseline": base_card,
    "enriched": enr_card,
    "treatment_qids": treated,
    "anchor_consistency": anchor,
    "extra_entries": len(extra_scores),
}, ensure_ascii=False, indent=1), encoding="utf-8")
print(json.dumps({"baseline": base_card, "enriched": enr_card,
                  "treatment_qids": treated, "anchors": anchor}, ensure_ascii=False, indent=1))
