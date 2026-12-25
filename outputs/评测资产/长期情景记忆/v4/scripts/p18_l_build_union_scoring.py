# -*- coding: utf-8 -*-
"""Build the 89-entry union re-label package (option 2, label-only, old pools).

Union of baseline top5 and enriched-only top5 across the 50-query sample; the
rater sees enriched memory text + query + must-have facts, no arm/group labels.
"""
import hashlib, json, sys
from pathlib import Path

ROOT = Path(r"E:\GPT Researcher")
DEV = ROOT / "outputs/评测资产/长期情景记忆/v4/dev"
sys.path.insert(0, str(ROOT))
from gpt_researcher.memory.episodic_memory import _extract_years  # noqa: E402

T = 3.0
dev = json.loads((DEV / "dev_set_v2.json").read_text(encoding="utf-8"))
scores = json.loads((DEV / "rerank_scores_k20_10.json").read_text(encoding="utf-8"))
mft = json.loads((DEV / "memory_full_text.json").read_text(encoding="utf-8"))
summary = {m["memory_id"]: m["summary"] for m in mft}
base = json.loads((DEV / "p18_b_judge_cache.json").read_text(encoding="utf-8"))
hcache = json.loads((DEV / "p18_h_enrich_only_cache.json").read_text(encoding="utf-8"))
checklists = json.loads((DEV / "handoff/oracle_checklists.json").read_text(encoding="utf-8"))["checklists"]
enr = {r["memory_id"]: r["enriched_text"] for r in
       json.loads((DEV / "handoff/enriched_memories.json").read_text(encoding="utf-8"))["records"]}
sample = [r["qid"] for r in json.loads((DEV / "handoff/oracle_input_v2.json").read_text(encoding="utf-8"))["rows"]]
devq = {q["id"]: q for q in dev["queries"]}


def pool_of(q):
    sm = scores[q["id"]].get("scores", {})
    p = [m for m, s in sorted(sm.items(), key=lambda kv: (-kv[1], kv[0])) if s >= T]
    qy = _extract_years(q["q"])
    if qy:
        p = [m for m in p if not (_extract_years(q["q"] + " " + summary[m])
                                  and qy.isdisjoint(_extract_years(q["q"] + " " + summary[m])))]
    return p[:8]


union = {}
for qid in sample:
    q = devq[qid]
    pool = pool_of(q)
    if not pool:
        continue
    sig = f"{qid}|{'|'.join(pool)}"
    for arm, cache in (("base", base), ("enr", hcache)):
        a = cache.get(sig)
        kept = pool if a is None else [m for i, m in enumerate(pool) if i in set(a)]
        for m in kept[:5]:
            union.setdefault((qid, m), set()).add(arm)

items = sorted(union, key=lambda x: hashlib.sha1(f"{x[0]}|{x[1]}".encode()).hexdigest())
rows, key = [], []
for i, (qid, mid) in enumerate(items, 1):
    eid = f"U{i:02d}"
    rows.append({
        "entry_id": eid,
        "query": devq[qid]["q"],
        "memory_text": enr[mid],
        "must_have_facts": checklists[qid]["facts"],
    })
    key.append({"entry_id": eid, "qid": qid, "memory_id": mid,
                "in_baseline_top5": "base" in union[(qid, mid)],
                "in_enriched_top5": "enr" in union[(qid, mid)]})

(DEV / "handoff/utility_scoring_enriched_union_input.json").write_text(json.dumps({
    "note": "盲评输入（50 条查询的候选条目，89 条，已打乱）。不含组别/来源臂/记忆编号/评测标签。",
    "rubric": json.loads((DEV / "handoff/utility_scoring_input.json").read_text(encoding="utf-8"))["rubric"],
    "entries": rows,
}, ensure_ascii=False, indent=1), encoding="utf-8")
(DEV / "p18_l_union_key.json").write_text(json.dumps(key, ensure_ascii=False, indent=1), encoding="utf-8")
print("entries:", len(rows), "queries:", len({k['qid'] for k in key}),
      "baseline:", sum(1 for k in key if k["in_baseline_top5"]),
      "enriched:", sum(1 for k in key if k["in_enriched_top5"]))
