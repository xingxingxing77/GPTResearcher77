# -*- coding: utf-8 -*-
"""p26 最终分固化 + 138 条记分卡（口径与报告 24 完全一致）。

输入：p26 修正链路（补 BM25）的 returns/judge/s3、31 条最终分、旧分两份、修复版基线明细。
输出：dev/p26_final_entry_scores.json、dev/p26_scorecard.json。
"""
import json
import sys
import io
import statistics
from collections import Counter, defaultdict
from pathlib import Path

sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding="utf-8")
ROOT = Path(r"E:\GPT Researcher")
DEV = ROOT / "outputs/评测资产/长期情景记忆/v4/dev"
HANDOFF = DEV / "handoff"
WORK = ROOT / "outputs/评测资产/长期情景记忆/v4/frozen/work"

dev = json.loads((DEV / "dev_set_v2.json").read_text(encoding="utf-8"))
queries = [q for q in dev["queries"]
           if q["label"] in ("direct", "partial") and q.get("label_status") != "disputed"]
assert len(queries) == 138
qmap = {q["id"]: q for q in queries}

returns = json.loads((DEV / "p26_enriched_s3_returns.json").read_text(encoding="utf-8"))["returns"]
judge = {r["qid"]: r for r in json.loads(
    (DEV / "p26_enriched_judge_result.json").read_text(encoding="utf-8"))["rows"]}
s3 = {r["qid"]: r for r in json.loads(
    (DEV / "p26_enriched_s3_result.json").read_text(encoding="utf-8"))["rows"]}
key = {k["entry_id"]: k for k in json.loads((DEV / "p26_scoring_key.json").read_text(encoding="utf-8"))}
final31 = {r["entry_id"]: r for r in json.loads((DEV / "p26_final_scores.json").read_text(encoding="utf-8"))["rows"]}
assert len(key) == len(final31) and len(key) >= 1

old = {}
for r in json.loads((DEV / "p24_empty225_final_scores_after_fix.json").read_text(encoding="utf-8"))["rows"]:
    old[(r["qid"], r["memory_id"])] = float(r["final_score"])
for r in json.loads((DEV / "p18_p_full200_final_scores.json").read_text(encoding="utf-8"))["rows"]:
    old.setdefault((r["qid"], r["memory_id"]), float(r["final_score"]))

p26texts = json.loads((WORK / "p26_enriched_texts.json").read_text(encoding="utf-8"))
enriched_ids = {c["memory_id"] for c in p26texts["changed"]}

# 31 条最终分索引
new = {}
for eid, r in final31.items():
    k = key[eid]
    new[(k["qid"], k["memory_id"])] = {"final_score": float(r["final_score"]),
                                       "score_source": r["score_source"],
                                       "text_version": k["text_version"]}

# 返回条目最终分
entry_rows = []
unresolved = []
for qid in sorted(returns):
    source = "judge" if (qid in judge and not judge[qid]["empty"]) else "selector"
    for it in returns[qid]:
        mid = it["memory_id"]
        pair = (qid, mid)
        if pair in new:
            score, origin = new[pair]["final_score"], new[pair]["score_source"]
            version = new[pair]["text_version"]
        elif pair in old:
            score, origin, version = old[pair], "reused_old", "original"
            assert mid not in enriched_ids, f"扩写文本复用旧分: {pair}"
        else:
            unresolved.append(pair)
            continue
        entry_rows.append({
            "qid": qid, "memory_id": mid, "final_score": score,
            "score_origin": origin, "text_version": version,
            "return_source": source, "rerank_rank": it.get("rerank_rank"),
            "is_evidence": mid in set(qmap[qid].get("evidence") or []),
        })
assert not unresolved, unresolved

by_qid = defaultdict(list)
for r in entry_rows:
    by_qid[r["qid"]].append(r["final_score"])

# 基线：116 条判定返回 + 53 条选择器返回 = 169 条
base_rows = []
for r in json.loads((DEV / "p18_p_full200_final_scores.json").read_text(encoding="utf-8"))["rows"]:
    base_rows.append({"qid": r["qid"], "memory_id": r["memory_id"], "final_score": float(r["final_score"])})
base_detail = json.loads((DEV / "p24_s3_fixed12_detail.json").read_text(encoding="utf-8"))["rows"]
for qid, row in base_detail.items():
    for it in row["returned"]:
        base_rows.append({"qid": qid, "memory_id": it["memory_id"],
                          "final_score": float(it["final_score"])})
assert len(base_rows) == 169, len(base_rows)
base_by_qid = defaultdict(list)
for r in base_rows:
    base_by_qid[r["qid"]].append(r["final_score"])


def cov(scores_by_qid, th):
    hit = [q["id"] for q in queries
           if scores_by_qid.get(q["id"]) and max(scores_by_qid[q["id"]]) >= th]
    return len(hit), round(len(hit) / 138, 4), hit


def qid_max(scores_by_qid):
    return {q["id"]: (max(scores_by_qid[q["id"]]) if scores_by_qid.get(q["id"]) else None)
            for q in queries}


def entry_stats(rows):
    scores = [r["final_score"] for r in rows]
    return {
        "entries": len(scores),
        "available_rate_ge_0.5": round(sum(1 for s in scores if s >= 0.5) / len(scores), 4),
        "irrelevant_rate_eq_0": round(sum(1 for s in scores if s == 0) / len(scores), 4),
        "weighted_mean": round(statistics.mean(scores), 4),
        "dist": dict(Counter(scores)),
    }


# P0：判定层单独
p0_by_qid = defaultdict(list)
for qid, row in judge.items():
    for mid in row["returned"]:
        pair = (qid, mid)
        if pair in new:
            p0_by_qid[qid].append(new[pair]["final_score"])
        else:
            p0_by_qid[qid].append(old[pair])

# 选择器
selector_qids = sorted(s3)
modes = Counter(s3[q]["mode"] for q in selector_qids)
rescued = [q for q in selector_qids if judge.get(q, {}).get("empty") and returns.get(q)]
fallback = [q for q in selector_qids if s3[q]["mode"] == "top3_fallback"]

direct = [q for q in queries if q["label"] == "direct"]
direct_hit = [q["id"] for q in direct
              if set(q.get("evidence") or []) & {r["memory_id"] for r in returns.get(q["id"], [])}]

empty_now = [q["id"] for q in queries if not returns.get(q["id"])]
bm_before, bm_rate, _ = cov(base_by_qid, 0.5)
b75, b75_rate, _ = cov(base_by_qid, 0.75)
b10, b10_rate, _ = cov(base_by_qid, 1.0)
n05, n05_rate, hit05 = cov(by_qid, 0.5)
n075, n075_rate, hit075 = cov(by_qid, 0.75)
n10, n10_rate, hit10 = cov(by_qid, 1.0)
bmax, nmax = qid_max(base_by_qid), qid_max(by_qid)

gained05 = [q for q in hit05 if (bmax[q] is None or bmax[q] < 0.5)]
lost05 = [q for q in qmap if bmax[q] is not None and bmax[q] >= 0.5 and (nmax[q] is None or nmax[q] < 0.5)]
gained075 = [q for q in hit075 if (bmax[q] is None or bmax[q] < 0.75)]
lost075 = [q for q in qmap if bmax[q] is not None and bmax[q] >= 0.75 and (nmax[q] is None or nmax[q] < 0.75)]

changed = [{"qid": q, "before": bmax[q], "after": nmax[q]}
           for q in qmap if bmax[q] != nmax[q]]

# 31 条新分构成与扩写记忆对照
new_rows = []
for eid, r in final31.items():
    k = key[eid]
    pair = (k["qid"], k["memory_id"])
    new_rows.append({
        "entry_id": eid, "qid": k["qid"], "memory_id": k["memory_id"],
        "text_version": k["text_version"], "final_score": float(r["final_score"]),
        "score_source": r["score_source"], "is_evidence": k["is_evidence"],
        "old_score_same_pair": old.get(pair),
    })
enriched_rows = [r for r in new_rows if r["text_version"] == "enriched_text"]
enrich_compare = [r for r in enriched_rows if r["old_score_same_pair"] is not None]
enrich_delta = {
    "improved": sum(1 for r in enrich_compare if r["final_score"] > r["old_score_same_pair"]),
    "same": sum(1 for r in enrich_compare if r["final_score"] == r["old_score_same_pair"]),
    "declined": sum(1 for r in enrich_compare if r["final_score"] < r["old_score_same_pair"]),
    "n": len(enrich_compare),
}
enriched_by_memory = defaultdict(list)
for r in new_rows:
    if r["text_version"] == "enriched_text":
        enriched_by_memory[r["memory_id"]].append(r)

# 每个扩写记忆覆盖的查询，前后最高分
enrich_qids = sorted({r["qid"] for r in enriched_rows})
enrich_q_effect = [{"qid": q, "before": bmax[q], "after": nmax[q],
                    "enriched_entries": [r for r in enriched_rows if r["qid"] == q]}
                   for q in enrich_qids]

card = {
    "note": "任务3 扩写补全验证：扩写集合（补 BM25 后）138 条 S3 返回最终分与记分卡；主分母 138，口径与报告 24 一致。",
    "denominator": 138,
    "returns": {
        "qids": len(returns), "entries": len(entry_rows),
        "empty_qids": empty_now,
        "empty_rate": round(len(empty_now) / 138, 4),
    },
    "coverage_ge_0.5": {"hit": n05, "rate": n05_rate, "baseline_hit": bm_before,
                        "baseline_rate": bm_rate, "delta": round(n05_rate - bm_rate, 4)},
    "coverage_ge_0.75": {"hit": n075, "rate": n075_rate, "baseline_hit": b75,
                         "baseline_rate": b75_rate, "delta": round(n075_rate - b75_rate, 4)},
    "coverage_eq_1.0": {"hit": n10, "rate": n10_rate, "baseline_hit": b10,
                        "baseline_rate": b10_rate, "delta": round(n10_rate - b10_rate, 4)},
    "entry_all": {"now": entry_stats(entry_rows), "baseline": entry_stats(base_rows)},
    "direct_evidence_hit": {"hit": len(direct_hit), "denominator": len(direct),
                            "rate": round(len(direct_hit) / len(direct), 4),
                            "baseline_rate": 0.939},
    "p0_judge_only": {
        "qids_with_return": sum(1 for q in queries if p0_by_qid.get(q["id"])),
        "coverage_ge_0.5": cov(p0_by_qid, 0.5)[:2],
        "coverage_ge_0.75": cov(p0_by_qid, 0.75)[:2],
        "empty_after_judge": sum(1 for q in queries if not p0_by_qid.get(q["id"])),
    },
    "selector": {
        "qids": len(selector_qids), "modes": dict(modes),
        "rescued": rescued, "top3_fallback": fallback,
    },
    "crossing": {
        "gained_0.5": gained05, "lost_0.5": lost05,
        "gained_0.75": gained075, "lost_0.75": lost075,
        "changed_max": changed,
    },
    "new_scores_31": {
        "dist": dict(Counter(r["final_score"] for r in new_rows)),
        "mean": round(statistics.mean([r["final_score"] for r in new_rows]), 4),
        "by_text_version": dict(Counter(r["text_version"] for r in new_rows)),
        "enriched_vs_old": enrich_delta,
        "rows": new_rows,
    },
    "enriched_q_effect": enrich_q_effect,
    "enriched_by_memory": {k: v for k, v in sorted(enriched_by_memory.items())},
    "empty_detail": {q: {"judge_empty": judge.get(q, {}).get("empty"),
                         "selector": s3.get(q), "returns": returns.get(q)}
                     for q in empty_now},
    "baseline_repro": {
        "coverage_ge_0.5": f"{bm_before}/138 = {bm_rate}",
        "entry_available": entry_stats(base_rows)["available_rate_ge_0.5"],
        "entries": len(base_rows),
    },
}
(DEV / "p26_scorecard.json").write_text(json.dumps(card, ensure_ascii=False, indent=1), encoding="utf-8")
(DEV / "p26_final_entry_scores.json").write_text(json.dumps({
    "note": "p26 扩写集合 S3 返回条目最终分（169 条：旧分复用 + 31 条新评）。",
    "rows": entry_rows,
}, ensure_ascii=False, indent=1), encoding="utf-8")
print(json.dumps(card, ensure_ascii=False, indent=1)[:6000])
