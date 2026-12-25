# -*- coding: utf-8 -*-
"""Apply the adjudication outcome as a label overlay and recompute metrics
(no model calls). Also recompute the full-text variant under the same overlay.

Writes dev/p18_e_relabel_overlay.json and dev/p18_e_relabel_metrics.json.
"""
import json
import math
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
base_cache = json.loads((DEV / "p18_b_judge_cache.json").read_text(encoding="utf-8"))
ft_cache = json.loads((DEV / "p18_d_cache_fulltext_2400.json").read_text(encoding="utf-8"))
adj = json.loads((DEV / "handoff/adjudication_result.json").read_text(encoding="utf-8"))

add_evidence = []
partial = []
distractor = []
disputed = []
for r in adj["rows"]:
    qid, mid = r["qid"], r["disputed_memory_id"]
    v = r["verdict"]
    if v == "等价答案":
        add_evidence.append({"qid": qid, "memory_id": mid})
    elif v == "部分相关":
        partial.append({"qid": qid, "memory_id": mid})
    elif v == "真干扰":
        distractor.append({"qid": qid, "memory_id": mid})
    elif v == "标签存疑":
        disputed.append({"qid": qid, "memory_id": mid})

overlay = {
    "source": "outputs/评测资产/长期情景记忆/v4/dev/handoff/adjudication_result.json (2026-11-09, independent adjudication)",
    "add_evidence": add_evidence,
    "partial_related": partial,
    "true_distractor": distractor,
    "disputed_query": disputed,
}
(DEV / "p18_e_relabel_overlay.json").write_text(json.dumps(overlay, ensure_ascii=False, indent=1), encoding="utf-8")

ev_add = {}
for r in add_evidence:
    ev_add.setdefault(r["qid"], set()).add(r["memory_id"])
ev_orig = {q["id"]: set(q.get("evidence") or []) for q in dev["queries"]}
ev_v2 = {qid: ev_orig[qid] | ev_add.get(qid, set()) for qid in ev_orig}
disputed_qids = {r["qid"] for r in disputed}


def pool_of(q):
    sm = scores[q["id"]].get("scores", {})
    passing = [m for m, s in sorted(sm.items(), key=lambda kv: (-kv[1], kv[0])) if s >= T]
    qy = _extract_years(q["q"])
    if qy:
        passing = [m for m in passing
                   if not (_extract_years(q["q"] + " " + summary[m])
                           and qy.isdisjoint(_extract_years(q["q"] + " " + summary[m])))]
    return passing[:8]


def metrics(cache, exclude_disputed, ev_map):
    p5c = p5t = hh = ht = 0
    cn = cd = 0.0
    irr = it = item_bad = item_total = 0
    returned = empty = 0
    rel_n = 0
    for q in dev["queries"]:
        qid = q["id"]
        if exclude_disputed and qid in disputed_qids:
            continue
        pool = pool_of(q)
        if not pool:
            continue
        sig = f"{qid}|{'|'.join(pool)}"
        appr = cache.get(sig)
        kept = pool if appr is None else [m for i, m in enumerate(pool) if i in set(appr)]
        top5 = kept[:5]
        label = q["label"]
        if label != "irrelevant":
            rel_n += 1
            returned += len(top5)
            if not top5:
                empty += 1
        if label == "irrelevant":
            it += 1
            irr += 1 if top5 else 0
            item_bad += len(top5)
            item_total += len(top5)
            continue
        ev = ev_map[qid]
        correct = [m for m in top5 if m in ev]
        p5c += len(correct)
        p5t += len(top5)
        item_total += len(top5)
        item_bad += len([m for m in top5 if m not in ev])
        if label == "direct":
            ht += 1
            if correct:
                hh += 1
                rank = next(j for j, m in enumerate(top5, 1) if m in ev)
                cn += 1.0 / rank
                cd += min(len(ev), 5)
    rate = lambda a, b: round(a / b, 4) if b else None
    return {
        "p5": rate(p5c, p5t), "p5_frac": f"{p5c}/{p5t}",
        "hit": rate(hh, ht), "hit_frac": f"{hh}/{ht}",
        "mrr": rate(cn, ht), "cov": rate(cn, cd),
        "irr": f"{irr}/{it}", "item_irr_rate": rate(item_bad, item_total),
        "avg_returned": round(returned / rel_n, 3) if rel_n else None,
        "empty_queries": empty,
    }


result = {
    "threshold": T,
    "overlay_counts": {k: len(v) for k, v in overlay.items() if isinstance(v, list)},
    "baseline_old_labels": metrics(base_cache, False, ev_orig),
    "baseline_v2_labels": metrics(base_cache, False, ev_v2),
    "baseline_v2_excl_disputed": metrics(base_cache, True, ev_v2),
    "fulltext_old_labels": metrics(ft_cache, False, ev_orig),
    "fulltext_v2_labels": metrics(ft_cache, False, ev_v2),
}
# 严格口径下，若把 9 条"部分相关"也当作可拒对象，判定器完美时的上限
n_partial = len(partial)
result["checklist_ceiling"] = {
    "formula": "107/(120-9) if all 9 partial entries rejected and no evidence lost",
    "value": round(107 / (120 - n_partial), 4),
    "needed_to_hit_95pct": "107/(120-x)>=0.95 -> x>=8 (of the 9 partial + 1 disputed)",
}
(DEV / "p18_e_relabel_metrics.json").write_text(json.dumps(result, ensure_ascii=False, indent=1), encoding="utf-8")
print(json.dumps(result, ensure_ascii=False, indent=1))
