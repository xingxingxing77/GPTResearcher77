# -*- coding: utf-8 -*-
"""构建多记忆合成盲评包：answers.json（baseline vs treatment）→ 两份匿名评分包 + key。"""
import hashlib, json, random, sqlite3, sys
from pathlib import Path
ROOT = Path(r"E:\GPT Researcher")
W = ROOT / "outputs/memory_eval_v4/frozen/work"
DB = ROOT / "outputs/memory_eval_v4/data_gap_expanded2/mem_v3_expanded2.sqlite3"
OUT = ROOT / "outputs/memory_eval_v4/data_gap_expanded2/multimem"
HANDOFF = ROOT / "outputs/memory_eval_v4/dev/handoff"

answers_path = Path(sys.argv[1]) if len(sys.argv) > 1 else OUT / "answers.json"
prefix = sys.argv[2] if len(sys.argv) > 2 else "M"
v4 = json.loads((W / "frozen_set_v4.json").read_text(encoding="utf-8"))
qmap = {q["id"]: q for q in v4["queries"]}
conn = sqlite3.connect("file:" + str(DB).replace("\\", "/") + "?mode=ro", uri=True)
conn.row_factory = sqlite3.Row
summary = {r["id"][:8]: r["summary"] for r in conn.execute("SELECT id, summary FROM episodic_memories")}
conn.close()
ans = json.loads(answers_path.read_text(encoding="utf-8"))

items = []
for qid, r in ans.items():
    q = qmap[qid]
    ev = list(dict.fromkeys(q.get("evidence") or []))
    ref = "\n\n".join(summary.get(m, "") for m in ev)
    for arm in ("baseline", "treatment"):
        if r.get(arm):
            items.append({"qid": qid, "arm": arm, "query": r["query"], "answer": r[arm], "reference_answer": ref})
random.seed(20261113)
random.shuffle(items)
rows, key = [], []
for i, it in enumerate(items, 1):
    eid = f"{prefix}{i:03d}"
    rows.append({"entry_id": eid, "query": it["query"], "answer": it["answer"], "reference_answer": it["reference_answer"]})
    key.append({"entry_id": eid, "qid": it["qid"], "arm": it["arm"]})
rubric = ("评分档位：1.0 完整回答（查询所需关键事实都在，且无明显冲突）；0.75 基本可用（关键事实基本都在，缺次要细节）；"
          "0.5 部分回答（只答了一部分/只有背景）；0.25 只沾边或有冲突；0 无关。"
          "记忆/回答中没有所问事实时，明确说“没有该信息”算缺失声明，不按编造扣分，但仍按回答问题程度打分。"
          "不要按回答长度评分。")
parts = 2
size = (len(rows) + parts - 1) // parts
for p in range(parts):
    sub = rows[p*size:(p+1)*size]
    out = HANDOFF / f"multimem_scoring_{prefix}_part{p+1}.json"
    out.write_text(json.dumps({"note": f"多记忆合成盲评包 {prefix} 第 {p+1}/{parts} 部分（匿名，baseline/treatment 已打乱）", "rubric": rubric, "entries": sub}, ensure_ascii=False, indent=1), encoding="utf-8")
    arms = [key[[r["entry_id"] for r in rows].index(e["entry_id"])]["arm"] for e in sub]
    print(p+1, len(sub), "baseline", arms.count("baseline"), "treatment", arms.count("treatment"), out)
(HANDOFF / f"multimem_scoring_{prefix}_key.json").write_text(json.dumps(key, ensure_ascii=False, indent=1), encoding="utf-8")
print("total", len(rows), "key ->", HANDOFF / f"multimem_scoring_{prefix}_key.json")
