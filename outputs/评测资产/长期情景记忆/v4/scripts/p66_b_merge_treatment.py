# -*- coding: utf-8 -*-
"""合并 T1 全量判定 + meta-check，生成处理臂最终判定 frozen_v8_judge_t_final.json。

- 单记忆/部分：用 T1 全量结果；
- 双记忆/无关：用 T1 + 库级组合前提核验后的结果。
输出 rows 为列表（与官方 frozen_v8_judge_result.json 同形），供交付/答案/评分链直接使用。
"""
import io
import json
import sys
from pathlib import Path

sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding="utf-8")
W = Path(r"E:\GPT Researcher\outputs\memory_eval_v4\frozen\work")
t1 = json.loads((W / "frozen_v8_judge_t.json").read_text(encoding="utf-8"))["rows"]
meta = json.loads((W / "frozen_v8_judge_meta_focus.json").read_text(encoding="utf-8"))["rows"]
v = {q["id"]: q for q in json.loads((W / "frozen_set_v8.json").read_text(encoding="utf-8"))["queries"]}

merged = {}
for qid, row in t1.items():
    merged[qid] = row
for qid, row in meta.items():
    merged[qid] = row
rows = []
for qid in sorted(merged):
    r = merged[qid]
    rows.append({"qid": qid, "label": v[qid]["label"], "layer": v[qid].get("layer"),
                 "pool": r["pool"], "kept_indices": [], "returned": r["returned"],
                 "empty": not r["returned"],
                 "meta_decision": (r.get("meta") or {}).get("decision")})
(W / "frozen_v8_judge_t_final.json").write_text(json.dumps({
    "note": "处理臂判定：T1（门槛2.8+池12+双事实互补）+ 库级组合前提核验（双记忆/无关）。",
    "rows": rows,
}, ensure_ascii=False, indent=1), encoding="utf-8")

# 判定层门
doubles = [qid for qid in v if v[qid]["label"] == "direct_double"]
irr = [qid for qid in v if v[qid]["label"] == "irrelevant"]
rel = [qid for qid in v if v[qid]["label"] != "irrelevant"]
both = sum(1 for qid in doubles if set(v[qid]["evidence"]) <= set(merged[qid]["returned"]))
false = sum(1 for qid in irr if merged[qid]["returned"])
empty_rel = sum(1 for qid in rel if not merged[qid]["returned"])
single_hit = sum(1 for qid in v if v[qid]["label"] == "direct_single" and
                 set(v[qid]["evidence"]) & set(merged[qid]["returned"]))
double_empty = sum(1 for qid in doubles if not merged[qid]["returned"])
print(f"double both {both}/{len(doubles)}  irr false {false}/{len(irr)}  rel empty {empty_rel}/{len(rel)}  "
      f"single hit {single_hit}/80  double empty {double_empty}/{len(doubles)}")
