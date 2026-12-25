# -*- coding: utf-8 -*-
"""Baseline (summary judge) residual-error audit at threshold 3.0.

Buckets per the user's A–E taxonomy:
  A: evidence IS in top5, interference approved alongside -> judge rules could help
  E: evidence in pool but rejected by judge -> judge false kill (hit loss)
  C: evidence approved but ranked outside top5 -> sorting/metric
  B: evidence not in pool at all -> retrieval, judge input cannot fix
  D: possible label dispute (partial-label query with unlisted relevant memory)
"""
import json
import sys
from collections import Counter
from pathlib import Path

ROOT = Path(r"E:\GPT Researcher")
DEV = ROOT / "outputs/评测资产/长期情景记忆/v4/dev"
sys.path.insert(0, str(ROOT))
from gpt_researcher.memory.episodic_memory import _extract_years  # noqa: E402

T = 3.0
base_cache = json.loads((DEV / "p18_b_judge_cache.json").read_text(encoding="utf-8"))
dev = json.loads((DEV / "dev_set_draft.json").read_text(encoding="utf-8"))
scores = json.loads((DEV / "rerank_scores_k20_10.json").read_text(encoding="utf-8"))
mft = json.loads((DEV / "memory_full_text.json").read_text(encoding="utf-8"))
summary = {m["memory_id"]: m["summary"] for m in mft}


def pools(q):
    sm = scores[q["id"]].get("scores", {})
    ordered = [m for m, s in sorted(sm.items(), key=lambda kv: (-kv[1], kv[0])) if s >= T]
    qy = _extract_years(q["q"])
    if qy:
        ordered = [m for m in ordered
                   if not (_extract_years(q["q"] + " " + summary[m])
                           and qy.isdisjoint(_extract_years(q["q"] + " " + summary[m])))]
    return ordered, ordered[:8]


qstate = Counter()
bad_entries = []
hit_misses = []
rows = []
for q in dev["queries"]:
    if q["label"] == "irrelevant":
        continue
    full_ranked, pool = pools(q)
    ev = set(q.get("evidence") or [])
    if not pool:
        rows.append({"qid": q["id"], "label": q["label"], "state": "no_pool"})
        qstate["no_pool"] += 1
        continue
    sig = f"{q['id']}|{'|'.join(pool)}"
    appr = base_cache.get(sig)
    kept = pool if appr is None else [m for i, m in enumerate(pool) if i in set(appr)]
    top5 = kept[:5]
    ev_top5 = [m for m in top5 if m in ev]
    ev_approved = [m for m in kept if m in ev]
    ev_rejected = [m for m in pool if m in ev and m not in kept]
    ev_not_pool = [m for m in ev if m not in pool]
    if ev_top5:
        state = "A_ev_in_top5"
    elif ev_approved:
        state = "C_ev_rank_gt5"
    elif ev_rejected:
        state = "E_ev_rejected"
    else:
        state = "B_ev_not_in_pool"
    qstate[state] += 1
    rows.append({"qid": q["id"], "label": q["label"], "state": state,
                 "n_top5": len(top5), "n_correct": len(ev_top5)})
    for m in top5:
        if m in ev:
            continue
        bad_entries.append({"qid": q["id"], "label": q["label"], "state": state, "memory": m})
    if q["label"] == "direct" and not ev_top5:
        hit_misses.append({"qid": q["id"], "state": state, "pool": pool,
                           "approved": appr, "evidence": sorted(ev)})

bad_by_state = Counter(b["state"] for b in bad_entries)
bad_by_label = Counter(b["label"] for b in bad_entries)

# headroom math (micro over returned top5, baseline run's own denominator)
total_top5 = sum(r.get("n_top5", 0) for r in rows)
correct = sum(r.get("n_correct", 0) for r in rows)
bad_total = total_top5 - correct
a_bad = bad_by_state.get("A_ev_in_top5", 0)
hit = len([r for r in rows if r["label"] == "direct" and r.get("n_correct", 0) > 0])
direct_n = len([r for r in rows if r["label"] == "direct"])

# memory-level concentration of bad entries
bad_mem = Counter(b["memory"] for b in bad_entries)

audit = {
    "threshold": T,
    "queries": {"non_irrelevant": len([r for r in rows if r["label"] != "irrelevant"]),
                "state_counts": dict(qstate)},
    "bad_entries_total": bad_total,
    "bad_entries_by_query_state": dict(bad_by_state),
    "bad_entries_by_label": dict(bad_by_label),
    "headroom": {
        "current": f"{correct}/{total_top5} = {correct/total_top5:.1%}",
        "need_bad_le": round(correct / 0.95 - correct, 1),
        "if_only_A_fixed": f"{correct}/{total_top5 - a_bad} = {correct/(total_top5-a_bad):.1%}",
        "if_all_bad_rejected": f"{correct}/{correct} = 100%（但空返回与命中需另算）",
    },
    "hit": f"{hit}/{direct_n} = {hit/direct_n:.1%}",
    "hit_misses": hit_misses,
    "bad_memory_top": bad_mem.most_common(12),
    "bad_memory_unique": len(bad_mem),
}
(ROOT / ".tmp/baseline_audit.json").write_text(json.dumps(audit, ensure_ascii=False, indent=1), encoding="utf-8")

# markdown digest
lines = [
    f"# 基线判定剩余错误审计（门槛 {T}，摘要判定）",
    "",
    "## 查询状态分布（140 条相关查询）",
    "| 状态 | 条数 | 含义 |",
    "|---|---|---|",
    f"| A 证据在前五 | {qstate.get('A_ev_in_top5', 0)} | 证据已进前五，错误来自并存的干扰 |",
    f"| C 证据被放行但排在前五之外 | {qstate.get('C_ev_rank_gt5', 0)} | 判定放行、排序截断 |",
    f"| E 证据在池中被判定拒绝 | {qstate.get('E_ev_rejected', 0)} | 判定误杀真证据 |",
    f"| B 证据不在候选池 | {qstate.get('B_ev_not_in_pool', 0)} | 门槛/年份门控/前8截断，判定改不了 |",
    f"| 无候选池 | {qstate.get('no_pool', 0)} | 门槛下无候选 |",
    "",
    "## 前五错误条目的归属（共 %d 条）" % bad_total,
    "| 所属查询状态 | 错误条目数 |",
    "|---|---|",
]
for k, v in bad_by_state.most_common():
    lines.append(f"| {k} | {v} |")
lines += [
    "",
    f"- 错误条目按查询标签：直接 {bad_by_label.get('direct',0)}、部分 {bad_by_label.get('partial',0)}",
    f"- 涉及唯一记忆：{len(bad_mem)} 条；出现最多：{bad_mem.most_common(6)}",
    "",
    "## 头寸计算（微平均，分母=实际返回的前五条数）",
    f"- 当前：{correct}/{total_top5} = {correct/total_top5:.1%}",
    f"- 到 95% 需要错误条目 ≤ {correct/0.95 - correct:.1f} 条（当前 {bad_total} 条，需再消掉约 {bad_total - (correct/0.95 - correct):.0f} 条）",
    f"- 只修 A 类（证据仍在时剔除并存干扰）：{correct}/{total_top5 - a_bad} = {correct/(total_top5-a_bad):.1%}",
    "",
    f"## 命中率：{hit}/{direct_n} = {hit/direct_n:.1%}；未命中明细见 JSON 的 hit_misses",
]
(ROOT / ".tmp/baseline_audit.md").write_text("\n".join(lines), encoding="utf-8")
print("wrote baseline_audit.json / .md")
