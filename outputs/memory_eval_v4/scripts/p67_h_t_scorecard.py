# -*- coding: utf-8 -*-
"""frozen_set_v8 最终分固化 + 四块记分卡（预注册 plan/20 §5/§6）。

四块：单记忆直接 / 双记忆直接 / 部分-可回答 / 部分-数据缺口；另有无关误召回、空返回、交付证据命中。
封存校验：评估后复核（预注册要求的前后各校验）。
输出：work/frozen_v8_t_final_scores.json、work/frozen_v8_t_scorecard.json
"""
import hashlib
import io
import json
import statistics
import sys
from collections import Counter, defaultdict
from pathlib import Path

sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding="utf-8")
ROOT = Path(r"E:\GPT Researcher")
FROZEN = ROOT / "outputs/memory_eval_v4/frozen"
WORK = FROZEN / "work"
HANDOFF = ROOT / "outputs/memory_eval_v4/dev/handoff"

# 评估后封存复核
sha = hashlib.sha256((WORK / "frozen_set_v8.json").read_bytes()).hexdigest()
manifest = json.loads((FROZEN / "frozen_set_v8_manifest.json").read_text(encoding="utf-8"))
assert sha == manifest["sha256"], "冻结集在评估期间被改动！"
print(f"[hash] v5 评估后复核通过: {sha}")

v5 = json.loads((WORK / "frozen_set_v8.json").read_text(encoding="utf-8"))
v5q = {q["id"]: q for q in v5["queries"]}
deliver = json.loads((WORK / "frozen_v8_t_s3_deliver.json").read_text(encoding="utf-8"))["rows"]
answers = json.loads((WORK / "frozen_v8_t_answers.json").read_text(encoding="utf-8"))
key = {k["entry_id"]: k for k in json.loads((WORK / "frozen_v8_t_scoring_key.json").read_text(encoding="utf-8"))["key"]}

rater1 = {}
for p in (1, 2):
    for r in json.loads((HANDOFF / f"v8_t_scores_rater1_part{p}.json").read_text(encoding="utf-8")):
        rater1[r["entry_id"]] = r
adj = {}
adjmap_path = WORK / "frozen_v8_t_adjudication_key.json"
adj_path = HANDOFF / "v8_t_adjudication_result.json"
if adj_path.exists() and adjmap_path.exists():
    adjmap = {m["case_id"]: m["entry_id"] for m in json.loads(adjmap_path.read_text(encoding="utf-8"))["mapping"]}
    adj = {adjmap[r["case_id"]]: r for r in json.loads(adj_path.read_text(encoding="utf-8"))}
r2map = {}
r2key_path = WORK / "frozen_v8_t_rater2_key.json"
r2_path = HANDOFF / "v8_t_scores_rater2.json"
if r2_path.exists() and r2key_path.exists():
    r2key = json.loads(r2key_path.read_text(encoding="utf-8"))
    r2map = {m["review_id"]: m["entry_id"] for m in r2key["mapping"]}

# 部分-可回答 / 部分-数据缺口 分组（预注册冻结表，plan/20 §2 修正稿）
ANSWERABLE_PARTIAL = set(json.loads((WORK / "frozen_w8_partial_grouping.json").read_text(encoding="utf-8"))["answerable"])
assert ANSWERABLE_PARTIAL is not None, "v8 部分查询分组未冻结（plan/27）：先跑 p59_e"

finals = {}
for eid, r1 in rater1.items():
    if eid in adj:
        finals[eid] = {"final_score": adj[eid]["final_score"], "score_source": "adjudicator",
                       "reference_ok": adj[eid].get("final_reference_ok", "yes")}
    else:
        finals[eid] = {"final_score": r1["score"], "score_source": "rater1",
                       "reference_ok": r1.get("reference_ok", "yes")}

rows = []
for eid, k in key.items():
    if eid not in finals:
        continue
    rows.append({**k, **finals[eid], "reason": rater1[eid].get("reason")})
# rater2 对照列
r2_scores = {}
if r2_path.exists():
    for r in json.loads(r2_path.read_text(encoding="utf-8")):
        r2_scores[r2map[r["review_id"]]] = r["score"]
for r in rows:
    r["rater2_score"] = r2_scores.get(r["entry_id"])
(WORK / "frozen_v8_t_final_scores.json").write_text(json.dumps({
    "note": f"v8 答案最终分：{len(rows)} 条。第一位评全量；第二位复核 25%；分差 ≥0.25 第三人裁定。",
    "score_dist": dict(Counter(str(r["final_score"]) for r in rows)),
    "rows": rows,
}, ensure_ascii=False, indent=1), encoding="utf-8")
print(f"{len(rows)}条最终分分布:", dict(Counter(str(r["final_score"]) for r in rows)))

qid_scores = defaultdict(list)
for r in rows:
    qid_scores[r["qid"]].append(r["final_score"])

def block_stats(qids):
    scores = [max(qid_scores[q]) for q in qids if qid_scores.get(q)]
    missing = [q for q in qids if not qid_scores.get(q)]
    n = len(scores)
    if n == 0:
        return {"n": 0, "missing": missing}
    return {
        "n": n,
        "missing_answer_qids": missing,
        "mean": round(statistics.mean(scores), 4),
        "ge_0.5": sum(1 for s in scores if s >= 0.5),
        "ge_0.75": sum(1 for s in scores if s >= 0.75),
        "eq_1.0": sum(1 for s in scores if s >= 1.0),
    }

blocks = {}
for name, label in (("单记忆直接", "direct_single"), ("双记忆直接", "direct_double")):
    qids = [q["id"] for q in v5["queries"] if q["label"] == label]
    blocks[name] = block_stats(qids)
partial_ans = block_stats(sorted(ANSWERABLE_PARTIAL))
partial_gap = block_stats([q["id"] for q in v5["queries"] if q["label"] == "partial" and q["id"] not in ANSWERABLE_PARTIAL])
blocks["部分-可回答"] = partial_ans
blocks["部分-数据缺口"] = partial_gap

# 无关误召回（返回了任何记忆即误召回）
irrelevant = [q["id"] for q in v5["queries"] if q["label"] == "irrelevant"]
irr_hits = [qid for qid in irrelevant if deliver.get(qid, {}).get("delivered")]
# 相关查询空返回
relevant = [q["id"] for q in v5["queries"] if q["label"] != "irrelevant"]
empty_relevant = [qid for qid in relevant if not deliver.get(qid, {}).get("delivered")]
# 交付证据命中（观测指标）：返回里含至少一条 evidence 的相关查询
ev_hit = 0
ev_both = 0
n_double = 0
for q in v5["queries"]:
    if q["label"] == "irrelevant":
        continue
    ev = set(q.get("evidence") or [])
    got = {d["memory_id"] for d in deliver.get(q["id"], {}).get("delivered", [])}
    if got & ev:
        ev_hit += 1
    if q["label"] == "direct_double":
        n_double += 1
        if ev <= got:
            ev_both += 1

# 达标线判定（plan/20 §6）
def gate_g1():
    b = blocks["双记忆直接"]
    return b.get("ge_0.75", 0) / b["n"] >= 0.60 if b.get("n") else False

def gate_g2():
    b = blocks["单记忆直接"]
    return (b.get("ge_0.5", 0) / b["n"] >= 0.85 and b.get("ge_0.75", 0) / b["n"] >= 0.60) if b.get("n") else False

def gate_g3():
    b = blocks["部分-可回答"]
    return b.get("ge_0.5", 0) / b["n"] >= 0.60 if b.get("n") else False

card = {
    "note": "frozen_set_v8 记分卡（答案级口径，预注册 plan/27（校准轮，不设达标线；gates 仅作参考）；库 238 条（v8 扩库，plan/27）；与 v1-v4 条目级口径不可直接比头条）。",
    "frozen_sha256": sha,
    "blocks": blocks,
    "irrelevant_recall": {"hit": len(irr_hits), "denominator": len(irrelevant), "rate": round(len(irr_hits) / len(irrelevant), 4), "qids": irr_hits},
    "empty_relevant": {"count": len(empty_relevant), "qids": empty_relevant, "denominator": len(relevant)},
    "delivered_evidence_hit": {"hit_any": ev_hit, "denominator": len(relevant),
                               "double_both_evidence": ev_both, "double_denominator": n_double},
    "gates": {
        "G1_双记忆直接_ge0.75>=60%": {"pass": gate_g1(), "actual": f"{blocks['双记忆直接'].get('ge_0.75')}/{blocks['双记忆直接']['n']}"},
        "G2_单记忆直接_ge0.5>=85%且ge0.75>=60%": {"pass": gate_g2(), "actual": f"{blocks['单记忆直接'].get('ge_0.5')}/{blocks['单记忆直接']['n']} 与 {blocks['单记忆直接'].get('ge_0.75')}/{blocks['单记忆直接']['n']}"},
        "G3_部分可回答_ge0.5>=60%": {"pass": gate_g3(), "actual": f"{blocks['部分-可回答'].get('ge_0.5')}/{blocks['部分-可回答']['n']}"},
        "护栏1_无关误召回0": {"pass": len(irr_hits) == 0, "actual": f"{len(irr_hits)}/{len(irrelevant)}"},
        "护栏2_相关空返回0": {"pass": len(empty_relevant) == 0, "actual": f"{len(empty_relevant)}/{len(relevant)}"},
    },
}
(WORK / "frozen_v8_t_scorecard.json").write_text(json.dumps(card, ensure_ascii=False, indent=1), encoding="utf-8")
print(json.dumps(card, ensure_ascii=False, indent=1))
