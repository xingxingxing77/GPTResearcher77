# -*- coding: utf-8 -*-
"""Reconciliation for report 13: candidate identity, P@5 denominators, bridge table,
unit definitions, clustering of newly admitted interference, cost comparison.
"""
import json
import hashlib
import sys
from collections import Counter, defaultdict
from pathlib import Path

ROOT = Path(r"E:\GPT Researcher")
DEV = ROOT / "outputs/评测资产/长期情景记忆/v4/dev"
sys.path.insert(0, str(ROOT))
from gpt_researcher.memory.episodic_memory import _extract_years  # noqa: E402

CAP = 2400
T = 3.0
dev = json.loads((DEV / "dev_set_draft.json").read_text(encoding="utf-8"))
scores = json.loads((DEV / "rerank_scores_k20_10.json").read_text(encoding="utf-8"))
mft = json.loads((DEV / "memory_full_text.json").read_text(encoding="utf-8"))
summary = {m["memory_id"]: m["summary"] for m in mft}
base = json.loads((DEV / "p18_b_judge_cache.json").read_text(encoding="utf-8"))
ft = json.loads((DEV / f"p18_d_cache_fulltext_{CAP}.json").read_text(encoding="utf-8"))
run_meta = json.loads((DEV / f"p18_d_fulltext_{CAP}.json").read_text(encoding="utf-8"))["meta"]
base_meta = json.loads((DEV / "p18_b_full_rescan.json").read_text(encoding="utf-8"))["meta"]

# memory -> theme (from corpus by query match)
corpus = json.loads((ROOT / "outputs/评测资产/长期情景记忆/v3/corpus_v3.json").read_text(encoding="utf-8"))["corpus"]
mem_topic = {}
for m in mft:
    for c in corpus:
        if c["query"] == m["query"]:
            mem_topic[m["memory_id"]] = c["topic"]
            break


def pool_of(q):
    sm = scores[q["id"]].get("scores", {})
    passing = [m for m, s in sorted(sm.items(), key=lambda kv: (-kv[1], kv[0])) if s >= T]
    qy = _extract_years(q["q"])
    if qy:
        kept = []
        for m in passing:
            my = _extract_years(q["q"] + " " + summary[m])
            if my and qy.isdisjoint(my):
                continue
            kept.append(m)
        passing = kept
    return passing[:8]


rows = []
pool_mismatch = 0
sig_missing = {"base": 0, "ft": 0}
for q in dev["queries"]:
    pool = pool_of(q)
    if not pool:
        rows.append({"qid": q["id"], "label": q["label"], "pool": [], "base": None, "ft": None})
        continue
    sig = f"{q['id']}|{'|'.join(pool)}"
    b, f = base.get(sig), ft.get(sig)
    if b is None:
        sig_missing["base"] += 1
    if f is None:
        sig_missing["ft"] += 1
    rows.append({"qid": q["id"], "label": q["label"], "q": q["q"], "pool": pool, "base": b, "ft": f,
                 "evidence": set(q.get("evidence", []))})

# 1) candidate identity: rebuild both caches' pools from their own signatures, compare
def sig_pool(sig):
    parts = sig.split("|")
    return parts[1:]

base_pools = defaultdict(set)
ft_pools = defaultdict(set)
for sig in base:
    qid, rest = sig.split("|", 1)
    base_pools[qid].add(tuple(sig_pool(sig)))
for sig in ft:
    qid, rest = sig.split("|", 1)
    ft_pools[qid].add(tuple(sig_pool(sig)))

mismatch_detail = []
for qid in base_pools:
    if len(base_pools[qid]) != 1 or len(ft_pools.get(qid, set())) != 1:
        mismatch_detail.append((qid, "multi"))
        continue
    if list(base_pools[qid])[0] != list(ft_pools[qid])[0]:
        mismatch_detail.append((qid, "diff", list(base_pools[qid])[0], list(ft_pools.get(qid, set()))[:1]))
        pool_mismatch += 1

# 2) exact P@5 fractions, returned counts, empty results
def metrics(which):
    correct = total = 0
    returned = 0
    empty = 0
    for r in rows:
        if not r["pool"] or r["label"] == "irrelevant":
            continue
        appr = r[which]
        kept = r["pool"] if appr is None else [m for i, m in enumerate(r["pool"]) if i in set(appr)]
        top5 = kept[:5]
        returned += len(top5)
        if not top5:
            empty += 1
        correct += len([m for m in top5 if m in r["evidence"]])
        total += len(top5)
    return correct, total, returned, empty

b_c, b_t, b_ret, b_empty = metrics("base")
f_c, f_t, f_ret, f_empty = metrics("ft")
rel_n = len([r for r in rows if r["pool"] and r["label"] != "irrelevant"])

# 3) bridge: per query-memory pair classification (non-irrelevant)
cat = Counter()
pairs = []
for r in rows:
    if not r["pool"] or r["label"] == "irrelevant":
        continue
    b_kept = r["pool"] if r["base"] is None else [m for i, m in enumerate(r["pool"]) if i in set(r["base"])]
    f_kept = r["pool"] if r["ft"] is None else [m for i, m in enumerate(r["pool"]) if i in set(r["ft"])]
    b5, f5 = b_kept[:5], f_kept[:5]
    for m in b5:
        if m in r["evidence"] and m not in f5:
            cat["基线正确、原文剔除（误杀真证据）"] += 1
            pairs.append((r["qid"], m, "误杀", True))
        elif m not in r["evidence"] and m not in f5:
            cat["基线干扰、原文剔除"] += 1
            pairs.append((r["qid"], m, "剔除干扰", False))
    for m in f5:
        if m in r["evidence"] and m not in b5:
            cat["原文新增正确"] += 1
        elif m not in r["evidence"] and m not in b5:
            cat["原文新增干扰"] += 1
            pairs.append((r["qid"], m, "新增干扰", False))
    if set(b5) == set(f5) and b5 != f5:
        cat["集合相同仅排序变化"] += 1
    elif set(b5) == set(f5):
        cat["前五完全一致"] += 1
    elif set(f5) < set(b5):
        cat["原文删减（子集）"] += 1
    elif set(b5) < set(f5):
        cat["原文扩充（超集）"] += 1
    else:
        cat["互有增删"] += 1

# per-query better/worse/same by correct count in top5
qstat = Counter()
for r in rows:
    if not r["pool"] or r["label"] == "irrelevant":
        continue
    b_kept = r["pool"] if r["base"] is None else [m for i, m in enumerate(r["pool"]) if i in set(r["base"])]
    f_kept = r["pool"] if r["ft"] is None else [m for i, m in enumerate(r["pool"]) if i in set(r["ft"])]
    bg = len([m for m in b_kept[:5] if m in r["evidence"]])
    fg = len([m for m in f_kept[:5] if m in r["evidence"]])
    qstat["变好" if fg > bg else ("变差" if fg < bg else "持平")] += 1

# 4) clustering of newly admitted interference
new_bad = [(qid, m) for qid, m, kind, is_good in pairs if kind == "新增干扰"]
new_bad_mems = Counter(m for _q, m in new_bad)
new_bad_topics = Counter(mem_topic.get(m, "?") for _q, m in new_bad)
killed_good = [(qid, m) for qid, m, kind, is_good in pairs if kind == "误杀"]
killed_good_mems = Counter(m for _q, m in killed_good)

# unique memory counts
uniq = {
    "误杀_唯一记忆数": len({m for _q, m in killed_good}),
    "误杀_查询记忆对数": len(killed_good),
    "新增干扰_唯一记忆数": len(new_bad_mems),
    "新增干扰_查询记忆对数": len(new_bad),
}

out = {
    "pool_signature_mismatch_queries": pool_mismatch,
    "pool_mismatch_detail": mismatch_detail[:10],
    "cache_sig_missing": sig_missing,
    "p5": {
        "baseline": {"correct": b_c, "top5_total": b_t, "frac": round(b_c / b_t, 4) if b_t else None,
                     "avg_returned": round(b_ret / rel_n, 3), "empty_queries": b_empty, "denominator": "非无关查询实际返回的前五条总数（微平均）"},
        "fulltext": {"correct": f_c, "top5_total": f_t, "frac": round(f_c / f_t, 4) if f_t else None,
                     "avg_returned": round(f_ret / rel_n, 3), "empty_queries": f_empty},
    },
    "bridge": dict(cat),
    "query_level": dict(qstat),
    "units": uniq,
    "new_bad_mem_top": new_bad_mems.most_common(10),
    "new_bad_topic": new_bad_topics.most_common(),
    "killed_good_mem_top": killed_good_mems.most_common(10),
    "cost": {
        "fulltext": {"calls": run_meta["stats"]["calls"], "fail": run_meta["stats"]["fail"],
                     "in": run_meta["stats"]["in"], "out": run_meta["stats"]["out"],
                     "elapsed_s": run_meta["elapsed_s"], "note": "含 24 次额度失败（不计费）与 1 次解析失败"},
        "baseline_source": {k: base_meta.get(k) for k in ("thresholds",) },
        "p18_b_meta": base_meta,
    },
}
(ROOT / ".tmp/reconcile_13.json").write_text(json.dumps(out, ensure_ascii=False, indent=1), encoding="utf-8")

# prompt / pool hashes for comparability
tmpl_base = "用户查询：{q}\n\n候选记忆：\n{lines}\n\n判定规则：\n1. 只保留\"记忆内容包含回答该查询所需事实\"的条目；\n2. 拒绝：仅话题相似但无法回答（如查询问的是另一年份/另一对象/未覆盖的细节）；\n3. 不确定即拒绝。\n只输出 JSON 数组，例如 [0,2]；全部拒绝输出 []。不要解释。"
print(json.dumps(out, ensure_ascii=False, indent=1))
