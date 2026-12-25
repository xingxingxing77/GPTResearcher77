# -*- coding: utf-8 -*-
"""任务1收尾：固化 60 条最终分，合并 225 条，用新分数重算 S3 多数投票 138 记分卡。

选择器的选择结果原样复用（不依赖参考答案）；效用分全部使用修复后重评的新分。
"""
import json
import statistics
from collections import Counter, defaultdict
from pathlib import Path

ROOT = Path(r"E:\GPT Researcher")
DEV = ROOT / "outputs/评测资产/长期情景记忆/v4/dev"
HANDOFF = DEV / "handoff"
WORK = DEV / "p24_fix_work"
LOAD = lambda p: json.loads(Path(p).read_text(encoding="utf-8"))
DUMP = lambda p, o: Path(p).write_text(json.dumps(o, ensure_ascii=False, indent=1), encoding="utf-8")

# ---------- 1) 固化 60 条最终分 ----------
key60 = LOAD(DEV / "p24_60_key.json")
rater1 = {r["entry_id"]: r for r in LOAD(HANDOFF / "utility_scores_p24_60_rater1.json")}
rater2_raw = LOAD(HANDOFF / "utility_scores_p24_60_rater2.json")
r2map = {m["review_id"]: m["entry_id"] for m in LOAD(DEV / "p24_60_rater2_key.json")["mapping"]}
rater2 = {r2map[r["review_id"]]: r for r in rater2_raw}
adj_raw = LOAD(HANDOFF / "adjudication_result_p24_60.json")
adjmap = {m["case_id"]: m["entry_id"] for m in LOAD(DEV / "p24_60_adjudication_key.json")["mapping"]}
adj = {adjmap[r["case_id"]]: r for r in adj_raw}
refreview = {r["qid"]: r for r in LOAD(WORK / "reference_fix_review.json")}

final60 = []
for row in key60:
    eid = row["entry_id"]
    if eid in adj:
        fs, src = adj[eid]["final_score"], "adjudicator"
        assert adj[eid]["final_reference_ok"] == "yes", (eid, adj[eid])
    elif eid in rater2:
        s1, s2 = rater1[eid]["score"], rater2[eid]["score"]
        assert s1 == s2, (eid, s1, s2)
        fs, src = s1, "both_agree"
    else:
        fs, src = rater1[eid]["score"], "rater1"
    final60.append({
        **row,
        "final_score": fs,
        "score_source": src,
        "final_reference_ok": "yes",
    })

DUMP(DEV / "p24_60_final_scores.json", {
    "note": "12 条修复查询 × 前5候选 = 60 条重评分最终分。参考答案为修复后版本（12/12 通过独立复核）。"
            "分歧 ≥0.25 的 6 条由第三人裁定；复核 15 条中一致条目取一致分；其余取第一位分。",
    "reference_fix_review_pass": len(refreview),
    "counts": dict(Counter(r["final_score"] for r in final60)),
    "score_source": dict(Counter(r["score_source"] for r in final60)),
    "rows": final60,
})
print("60条最终分分布:", dict(Counter(r["final_score"] for r in final60)),
      "来源:", dict(Counter(r["score_source"] for r in final60)))

# ---------- 2) 合并 225 条（60 条新分覆盖，165 条保留旧分） ----------
old225 = LOAD(DEV / "p18_r_empty225_final_scores.json")["rows"]
key225 = LOAD(DEV / "p18_r_empty225_key.json")
e2mem = {k["entry_id"]: (k["qid"], k["memory_id"]) for k in key225}
new_by_pair = {(r["qid"], r["memory_id"]): r for r in final60}
merged = []
for row in old225:
    pair = e2mem[row["entry_id"]]
    if pair in new_by_pair:
        nr = new_by_pair[pair]
        merged.append({
            **row,
            "final_score": nr["final_score"],
            "score_source": nr["score_source"],
            "final_reference_ok": "yes",
            "rescored": True,
            "old_final_score": row["final_score"],
            "old_final_reference_ok": row["final_reference_ok"],
        })
    else:
        merged.append({**row, "rescored": False})
DUMP(DEV / "p24_empty225_final_scores_after_fix.json", {
    "note": "修复后 225 条合并分：60 条（12 查询）用重评新分并标 rescored=true；其余 165 条保留报告 22 旧分。",
    "rows": merged,
})
changed = [(r["entry_id"], r["old_final_score"], r["final_score"]) for r in merged if r.get("rescored")]
assert len(changed) == 60, len(changed)
up = sum(1 for _, a, b in changed if b > a)
down = sum(1 for _, a, b in changed if b < a)
same = sum(1 for _, a, b in changed if b == a)
print(f"225条合并完成: 重评60条中 升{up} / 降{down} / 平{same}")

# ---------- 3) 重算 S3 多数投票记分卡 ----------
PATHS = ["p18_t_selector_lenient_results.json"] + [f"p18_t_selector_lenient{i}_results.json" for i in range(2, 6)]
choices = defaultdict(list)
for p in PATHS:
    for r in LOAD(DEV / p)["rows"]:
        choices[r["qid"]].append(r["choice"])

KEY = LOAD(DEV / "p18_t_selector_key.json")
FIN = {r["entry_id"]: r["final_score"] for r in merged}
REFNO = {r["qid"] for r in merged if r["final_reference_ok"] == "no"}
BASE = defaultdict(list)
for r in LOAD(DEV / "p18_p_full200_final_scores.json")["rows"]:
    BASE[r["qid"]].append(r["final_score"])

K = defaultdict(dict)
for k in KEY:
    K[k["qid"]][k["label"]] = k
for q in K:
    K[q]["_rank1"] = next(K[q][label] for label in ("A", "B", "C", "D", "E") if K[q][label]["rerank_rank"] == 1)
    K[q]["_top3"] = [K[q][label] for label in ("A", "B", "C", "D", "E") if K[q][label]["rerank_rank"] <= 3]


def majority(q):
    cs = [c for c in choices[q] if c in ("A", "B", "C", "D", "E")]
    if not cs:
        return None
    choice, n = Counter(cs).most_common(1)[0]
    return choice if n >= 2 else None


def evaluate(fallback):
    new = useful = useless = zeros = 0
    qmax = {}
    selected = none = missed = wrong = best_pick = 0
    returned_per_q = {}
    for q in K:
        m = majority(q)
        if m:
            selected += 1
            ents = [K[q][m]]
            best = max(FIN[k["entry_id"]] for k in K[q].values() if "entry_id" in k)
            if FIN[K[q][m]["entry_id"]] == best:
                best_pick += 1
            if FIN[K[q][m]["entry_id"]] < 0.5 and best >= 0.5:
                wrong += 1
        else:
            none += 1
            best = max(FIN[k["entry_id"]] for k in K[q].values() if "entry_id" in k)
            if best >= 0.5:
                missed += 1
            ents = [K[q]["_rank1"]] if fallback == "rank1" else K[q]["_top3"]
        scores = [FIN[e["entry_id"]] for e in ents]
        returned_per_q[q] = scores
        new += len(scores)
        useful += sum(1 for s in scores if s >= 0.5)
        useless += sum(1 for s in scores if s < 0.5)
        zeros += sum(1 for s in scores if s == 0)
        vals = list(BASE.get(q, [])) + scores
        qmax[q] = max(vals) if vals else None
    for q in BASE:
        if q not in K:
            qmax[q] = max(BASE[q])

    def cov(th, exclude_refno=False):
        qs = [q for q in qmax if not (exclude_refno and q in REFNO)]
        hit = sum(1 for q in qs if qmax[q] is not None and qmax[q] >= th)
        return {"hit": hit, "denominator": len(qs), "rate": round(hit / len(qs), 4)}

    def miss(th):
        hit = sum(1 for q in qmax if q not in REFNO and qmax[q] is not None and qmax[q] >= th)
        return {"hit": hit, "denominator": 138, "rate": round(hit / 138, 4)}

    all_scores = [r["final_score"] for r in LOAD(DEV / "p18_p_full200_final_scores.json")["rows"]]
    all_scores += [s for q in K for s in returned_per_q[q]]
    return {
        "fallback": fallback,
        "majority_available": selected, "no_majority": none,
        "missed_no_majority_with_best": missed, "majority_wrong_low": wrong, "majority_best_pick": best_pick,
        "new": new, "useful": useful, "useless": useless, "zeros": zeros,
        "coverage_138": {"ge_0.5": cov(0.5), "ge_0.75": cov(0.75), "eq_1.0": cov(1.0)},
        "coverage_exclude_refno": {"ge_0.5": cov(0.5, True), "ge_0.75": cov(0.75, True)},
        "coverage_refno_as_miss": {"ge_0.5": miss(0.5), "ge_0.75": miss(0.75)},
        "empty_138": {"count": sum(1 for q in qmax if qmax[q] is None),
                      "rate": round(sum(1 for q in qmax if qmax[q] is None) / 138, 4)},
        "entry_all": {
            "entries": len(all_scores),
            "available_rate_ge_0.5": round(sum(1 for s in all_scores if s >= 0.5) / len(all_scores), 4),
            "irrelevant_rate_eq_0": round(sum(1 for s in all_scores if s == 0) / len(all_scores), 4),
            "weighted_mean": round(statistics.mean(all_scores), 4),
        },
    }


out = {
    "note": "修复 12 个参考答案后重算：5 遍宽松选择器多数投票（选择结果原样复用），效用分用重评新分；"
            "reference_ok=no 集合为空（12/12 通过独立复核），剔除档与算未命中档与全量一致。",
    "reference_fix": {"queries": 12, "review_pass": 12, "rescored_entries": 60},
    "old_scores_before_fix": LOAD(DEV / "p18_t_majority_vote.json"),
    "majority_S2_rank1": evaluate("rank1"),
    "majority_S3_top3": evaluate("top3"),
}
DUMP(DEV / "p24_s3_majority_vote_after_fix.json", out)

# 12 个查询在 S3 下的逐条结果
detail = {}
for q in K:
    m = majority(q)
    ents = [K[q][m]] if m else K[q]["_top3"]
    detail[q] = {
        "majority_choice": m,
        "returned": [{"memory_id": e2mem[e["entry_id"]][1], "final_score": FIN[e["entry_id"]]} for e in ents],
        "best_in_top5": max(FIN[k["entry_id"]] for k in K[q].values() if "entry_id" in k),
    }
DUMP(DEV / "p24_s3_fixed12_detail.json", {
    "note": "12 条修复查询在 S3（多数投票+top3兜底）下的返回条目与新效用分。",
    "rows": detail,
})
print()
print("=== S3（多数投票 + top3 兜底）修复后 ===")
s3 = out["majority_S3_top3"]
print("覆盖率(≥0.5):", s3["coverage_138"]["ge_0.5"])
print("覆盖率(≥0.75):", s3["coverage_138"]["ge_0.75"])
print("覆盖率(=1.0):", s3["coverage_138"]["eq_1.0"])
print("空返回:", s3["empty_138"])
print("新增条目:", s3["new"], "有用:", s3["useful"], "无用(<0.5):", s3["useless"], "完全无关:", s3["zeros"])
print("条目级可用率:", s3["entry_all"]["available_rate_ge_0.5"], "无关率:", s3["entry_all"]["irrelevant_rate_eq_0"], "加权均值:", s3["entry_all"]["weighted_mean"])
print()
print("=== S2（多数投票 + rank1 兜底）修复后 ===")
s2 = out["majority_S2_rank1"]
print("覆盖率(≥0.5):", s2["coverage_138"]["ge_0.5"], "覆盖率(≥0.75):", s2["coverage_138"]["ge_0.75"], "条目级可用率:", s2["entry_all"]["available_rate_ge_0.5"])
