# -*- coding: utf-8 -*-
"""完整判定池选择器的并集版：现有交付 ∪ 池选择，只加不减，按重排分取前 3。

输出：frozen/work/v8_pool_union_selector_doubles.json
"""
import io
import json
import sys
from pathlib import Path

sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding="utf-8")
W = Path(r"E:\GPT Researcher\outputs\memory_eval_v4\frozen\work")
v = {q["id"]: q for q in json.loads((W / "frozen_set_v8.json").read_text(encoding="utf-8"))["queries"]}
t2 = json.loads((W / "frozen_v8_t2_s3_deliver.json").read_text(encoding="utf-8"))["rows"]
pool = json.loads((W / "v8_pool_selector_doubles.json").read_text(encoding="utf-8"))
scores = json.loads((W / "frozen_v8_rerank_scores_k20_10.json").read_text(encoding="utf-8"))

out = {}
changed = []
for qid, q in v.items():
    if q["label"] != "direct_double":
        continue
    old = [x["memory_id"] for x in t2[qid]["delivered"]]
    add = (pool.get(qid) or {}).get("selected") or []
    union = list(dict.fromkeys(old + add))
    sm = scores.get(qid, {}).get("scores", {})
    ordered = sorted(union, key=lambda m: (-sm.get(m, 0), m))[:3]
    rank = {m: i + 1 for i, m in enumerate(sorted(sm, key=lambda x: (-sm[x], x)))}
    out[qid] = {"selected": ordered, "old": old, "pool_add": add,
                "reason": (pool.get(qid) or {}).get("reason")}
    if set(ordered) != set(old):
        changed.append((qid, sorted(q["evidence"]), old, ordered))
(W / "v8_pool_union_selector_doubles.json").write_text(json.dumps(out, ensure_ascii=False, indent=1), encoding="utf-8")
print("changed", len(changed))
for c in changed:
    print(c)
