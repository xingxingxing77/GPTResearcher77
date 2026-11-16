# -*- coding: utf-8 -*-
"""设计实验：v5 上比较判定层变体的交付层结果（V-B1 重判定 / V-B2 结构保底），并生成配对答案。

交付规则（检索/重排/门槛/年份门控/前8池/答案提示词全部不动）：
- A（现状）：判定放行按重排取前 3（frozen_v5_judge_result.json）；
- V-B1：B1 放行按重排取前 3（frozen_v5_judge_result_b1.json）；
- V-B2：交付 =（重排前 2 ∪ 判定放行）按重排序取前 3，判定放行 =0 不加保底。

输出：frozen/work/frozen_v5_variant_deliver.json（三变体交付 + 变化清单）
"""
import hashlib
import io
import json
import sys
from collections import Counter
from pathlib import Path

sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding="utf-8")
ROOT = Path(r"E:\GPT Researcher")
WORK = ROOT / "outputs/memory_eval_v4/frozen/work"

sha = hashlib.sha256((WORK / "frozen_set_v5.json").read_bytes()).hexdigest()
expect = json.loads((ROOT / "outputs/memory_eval_v4/frozen/frozen_set_v5_manifest.json").read_text(encoding="utf-8"))["sha256"]
assert sha == expect, f"SHA256 mismatch {sha} != {expect}"

v5 = json.loads((WORK / "frozen_set_v5.json").read_text(encoding="utf-8"))
v5q = {q["id"]: q for q in v5["queries"]}
scores = json.loads((WORK / "frozen_v5_rerank_scores_k20_10.json").read_text(encoding="utf-8"))
judge_a = json.loads((WORK / "frozen_v5_judge_result.json").read_text(encoding="utf-8"))
judge_b1 = json.loads((WORK / "frozen_v5_judge_result_b1.json").read_text(encoding="utf-8"))
judge_b3 = json.loads((WORK / "frozen_v5_judge_result_b3.json").read_text(encoding="utf-8"))
TOP_K = 3

rank_order = {}
for qid, entry in scores.items():
    rank_order[qid] = [m for m, _ in sorted(entry.get("scores", {}).items(), key=lambda kv: (-kv[1], kv[0]))]

def deliver_judge(row, qid):
    if row["empty"]:
        return None  # 选择器路径：三变体一致，沿用 v5 现状，不参与配对
    ordered = rank_order.get(qid, [])
    return [m for m in sorted(row["returned"], key=lambda m: ordered.index(m) if m in ordered else 99)][:TOP_K]

def deliver_b2(row, qid):
    if row["empty"]:
        return None
    ordered = rank_order.get(qid, [])
    top2 = ordered[:2]
    merged = [m for m in ordered if (m in top2 or m in row["returned"])][:TOP_K]
    return merged

variants = {}
changed = {"B1": [], "B2": [], "B3": []}
for row_a, row_b1, row_b3 in zip(judge_a["rows"], judge_b1["rows"], judge_b3["rows"]):
    qid = row_a["qid"]
    assert row_b1["qid"] == qid and row_b3["qid"] == qid
    label = row_a["label"]
    A = deliver_judge(row_a, qid)
    B1 = deliver_judge(row_b1, qid)
    B2 = deliver_b2(row_a, qid)  # B2 用现状判定结果 + 保底
    B3 = deliver_judge(row_b3, qid)  # B3 截断修复重判定
    variants[qid] = {"label": label, "A": A, "B1": B1, "B2": B2, "B3": B3}
    for name, V in (("B1", B1), ("B2", B2), ("B3", B3)):
        if A is not None and V is not None and set(A) != set(V):
            changed[name].append(qid)

# 判定/交付层设计指标
def layer_stats(judge_result, name):
    rows = judge_result["rows"]
    irr_hit = [r["qid"] for r in rows if r["label"] == "irrelevant" and not r["empty"]]
    rel_empty = [r["qid"] for r in rows if r["label"] != "irrelevant" and r["empty"]]
    dd_both = 0
    n_dd = 0
    for q in v5["queries"]:
        if q["label"] != "direct_double":
            continue
        n_dd += 1
        row = next(r for r in rows if r["qid"] == q["id"])
        if row["empty"]:
            continue
        ev = set(q.get("evidence") or [])
        ordered = rank_order.get(q["id"], [])
        got = {m for m in sorted(row["returned"], key=lambda m: ordered.index(m) if m in ordered else 99)[:TOP_K]}
        if ev <= got:
            dd_both += 1
    fail_open = judge_result["meta"].get("fail_open")
    print(f"[{name}] 无关误召回 {len(irr_hit)}/24 {irr_hit or ''} | 相关空返回(判定层) {len(rel_empty)} | 双记忆证据双放行 {dd_both}/{n_dd} | fail_open {fail_open}")
    return {"irrelevant_false_recall": irr_hit, "relevant_empty_judge": rel_empty, "double_both": dd_both, "double_n": n_dd}

stats_a = layer_stats(judge_a, "A 现状")
stats_b1 = layer_stats(judge_b1, "B1 放宽提示词")
stats_b3 = layer_stats(judge_b3, "B3 截断800")

# B2 判定层不变，交付层算双证据
b2_both = 0
for q in v5["queries"]:
    if q["label"] != "direct_double":
        continue
    row = judge_a["rows"][[r["qid"] for r in judge_a["rows"]].index(q["id"])]
    if row["empty"]:
        continue
    ev = set(q.get("evidence") or [])
    if ev <= set(variants[q["id"]]["B2"] or []):
        b2_both += 1
print(f"[B2 结构保底] 交付层双记忆证据双交付 {b2_both}/20（判定层与 A 相同：无关 0/24）")
b2_irr = sum(1 for r in judge_a["rows"] if r["label"] == "irrelevant" and (variants[r["qid"]]["B2"] or set()))
print(f"[B2 结构保底] 无关误召回（交付层）{b2_irr}/24")

out = {
    "note": "v5 设计实验：判定层变体交付对比（A 现状 / B1 提示词放宽 / B2 结构保底 / B3 输入截断 360→800）。None = 判定空返回走选择器的路径，各变体一致。",
    "meta": {"top_k": TOP_K, "sha256": sha,
             "layer_stats": {"A": stats_a, "B1": stats_b1, "B3": stats_b3}},
    "changed_vs_A": {k: sorted(v) for k, v in changed.items()},
    "variants": variants,
}
(WORK / "frozen_v5_variant_deliver.json").write_text(json.dumps(out, ensure_ascii=False, indent=1), encoding="utf-8")
print("changed_vs_A:", dict(changed.items()))
print("done -> frozen_v5_variant_deliver.json")
