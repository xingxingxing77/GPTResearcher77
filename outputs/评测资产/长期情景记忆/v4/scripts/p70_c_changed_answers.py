# -*- coding: utf-8 -*-
"""对多事实交付选择器改动的双记忆题：生成新答案 + 旧/新联合盲评小包。

输出：frozen/work/v8_multifact_changed_answers.json、dev/handoff/v8_multifact_changed_pkg.json
"""
import io
import json
import os
import sqlite3
import sys
from pathlib import Path

sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding="utf-8")
os.environ["NO_PROXY"] = "localhost,127.0.0.1,::1"
import httpx

ROOT = Path(r"E:\GPT Researcher")
W = ROOT / "outputs/评测资产/长期情景记忆/v4/frozen/work"
H = ROOT / "outputs/评测资产/长期情景记忆/v4/dev/handoff"
DB = ROOT / "outputs/评测资产/长期情景记忆/v4/data_gap_expanded2/mem_v3_expanded2.sqlite3"

v = {q["id"]: q for q in json.loads((W / "frozen_set_v8.json").read_text(encoding="utf-8"))["queries"]}
sel = json.loads((W / "v8_multifact_selector_doubles.json").read_text(encoding="utf-8"))
deliver = json.loads((W / "frozen_v8_t_s3_deliver.json").read_text(encoding="utf-8"))["rows"]
old_answers = json.loads((W / "frozen_v8_t_answers.json").read_text(encoding="utf-8"))
conn = sqlite3.connect("file:" + str(DB).replace("\\", "/") + "?mode=ro", uri=True)
conn.row_factory = sqlite3.Row
summary = {r["id"][:8]: r["summary"] for r in conn.execute("SELECT id, summary FROM episodic_memories")}
conn.close()

changed = []
for qid, q in v.items():
    if q["label"] != "direct_double":
        continue
    old = [x["memory_id"] for x in deliver[qid]["delivered"]]
    new = sel[qid]["selected"] or []
    if set(old) != set(new):
        changed.append({"qid": qid, "old": old, "new": new, "query": q["q"], "evidence": q["evidence"]})
print("changed", [(c["qid"], c["old"], c["new"]) for c in changed])


def load_key():
    for line in (ROOT / ".env").read_text(encoding="utf-8").splitlines():
        m = __import__("re").match(r"^(ARK_API_KEY|ARK_BASE_URL|ARK_GATE_MODEL)=(.*)$", line.strip())
        if m:
            os.environ.setdefault(m.group(1), m.group(2).strip())
    return (os.environ["ARK_API_KEY"],
            os.environ.get("ARK_BASE_URL", "https://ark.cn-beijing.volces.com/api/coding"),
            os.environ.get("ARK_GATE_MODEL", "glm-5.3-flash"))


KEY, BASE, MODEL = load_key()
SYSTEM = ("你是记忆问答助手。只依据提供的记忆回答用户查询；记忆没有所问事实时，明确说“记忆中没有该信息”，不要编造。"
          "回答要简洁，保留关键数字、年份、实体名。")

items = []
with httpx.Client(trust_env=False, timeout=200.0) as client:
    for c in changed:
        blocks = "\n\n".join(f"[记忆{i+1}] {summary[m]}" for i, m in enumerate(c["new"][:3]))
        user = f"用户查询：{c['query']}\n\n可用记忆：\n{blocks}\n\n请只依据上述记忆回答。"
        body = {"model": MODEL, "max_tokens": 4096, "temperature": 0.0, "system": SYSTEM,
                "messages": [{"role": "user", "content": user}]}
        r = client.post(f"{BASE}/v1/messages", headers={"x-api-key": KEY, "anthropic-version": "2023-06-01"},
                        json=body, timeout=200.0)
        text = ""
        if r.status_code == 200:
            text = "".join(b.get("text", "") for b in r.json().get("content", [])
                           if isinstance(b, dict) and b.get("type") == "text").strip()
        ref = "\n\n".join(summary[m] for m in c["evidence"])
        items.append({**c, "new_answer": text, "old_answer": old_answers[c["qid"]]["answer"],
                      "reference_answer": ref})
        print(c["qid"], "new", "ok" if text else f"fail {r.status_code}")

(W / "v8_multifact_changed_answers.json").write_text(json.dumps(items, ensure_ascii=False, indent=1), encoding="utf-8")

# 旧/新配对 + 8 条 W1 锚点
w1_entries = {}
for p in (1, 2):
    for e in json.loads((H / f"w1_answers_scoring_part{p}.json").read_text(encoding="utf-8"))["entries"]:
        w1_entries[e["entry_id"]] = e
jkey = json.loads((W / "v8_joint_key.json").read_text(encoding="utf-8"))
anchor_ids = [k["entry_id"] for k in jkey["key"] if k["arm"] == "anchor"]
# 从 joint part 找锚点条目
jentries = {}
for p in (1, 2, 3, 4):
    for e in json.loads((H / f"v8_joint_part{p}.json").read_text(encoding="utf-8"))["entries"]:
        jentries[e["entry_id"]] = e
rows, keymap = [], []
for it in items:
    for arm in ("old", "new"):
        eid = f"K{len(rows)+1:03d}"
        rows.append({"entry_id": eid, "query": it["query"], "answer": it[f"{arm}_answer"],
                     "reference_answer": it["reference_answer"]})
        keymap.append({"entry_id": eid, "arm": arm, "qid": it["qid"], "known_score": None})
for aid in anchor_ids:
    ke = next(k for k in jkey["key"] if k["entry_id"] == aid)
    e = jentries[aid]
    eid = f"K{len(rows)+1:03d}"
    rows.append({"entry_id": eid, "query": e["query"], "answer": e["answer"],
                 "reference_answer": e["reference_answer"]})
    keymap.append({"entry_id": eid, "arm": "anchor", "qid": ke["qid"], "known_score": ke["known_score"]})

(H / "v8_multifact_changed_pkg.json").write_text(json.dumps({
    "note": "多事实交付选择器改动题的旧/新答案联合盲评小包（含 8 条 W1 锚点，打乱匿名）",
    "rubric": jkey["rubric"], "entries": rows,
}, ensure_ascii=False, indent=1), encoding="utf-8")
(W / "v8_multifact_changed_key.json").write_text(json.dumps({"key": keymap}, ensure_ascii=False, indent=1),
                                                  encoding="utf-8")
print("package", len(rows), "entries")
