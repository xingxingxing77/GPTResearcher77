# -*- coding: utf-8 -*-
"""Z093 并集补证据：生成新答案 + 旧/新+8 锚点盲评小包。"""
import io
import json
import os
import sys
from pathlib import Path

sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding="utf-8")
os.environ["NO_PROXY"] = "localhost,127.0.0.1,::1"
import httpx
import sqlite3

ROOT = Path(r"E:\GPT Researcher")
W = ROOT / "outputs/评测资产/长期情景记忆/v4/frozen/work"
H = ROOT / "outputs/评测资产/长期情景记忆/v4/dev/handoff"
DB = ROOT / "outputs/评测资产/长期情景记忆/v4/data_gap_expanded2/mem_v3_expanded2.sqlite3"

v = {q["id"]: q for q in json.loads((W / "frozen_set_v8.json").read_text(encoding="utf-8"))["queries"]}
t2 = json.loads((W / "frozen_v8_t2_answers.json").read_text(encoding="utf-8"))
union = json.loads((W / "v8_pool_union_selector_doubles.json").read_text(encoding="utf-8"))
conn = sqlite3.connect("file:" + str(DB).replace("\\", "/") + "?mode=ro", uri=True)
conn.row_factory = sqlite3.Row
summary = {r["id"][:8]: r["summary"] for r in conn.execute("SELECT id, summary FROM episodic_memories")}
conn.close()
qid = "Z093"
q = v[qid]
selected = union[qid]["selected"]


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
blocks = "\n\n".join(f"[记忆{i+1}] {summary[m]}" for i, m in enumerate(selected))
user = f"用户查询：{q['q']}\n\n可用记忆：\n{blocks}\n\n请只依据上述记忆回答。"
with httpx.Client(trust_env=False, timeout=200.0) as client:
    r = client.post(f"{BASE}/v1/messages", headers={"x-api-key": KEY, "anthropic-version": "2023-06-01"},
                    json={"model": MODEL, "max_tokens": 4096, "temperature": 0.0, "system": SYSTEM,
                          "messages": [{"role": "user", "content": user}]}, timeout=200.0)
new_answer = ""
if r.status_code == 200:
    new_answer = "".join(b.get("text", "") for b in r.json().get("content", [])
                         if isinstance(b, dict) and b.get("type") == "text").strip()
print("new answer", "ok" if new_answer else f"fail {r.status_code}")
ref = "\n\n".join(summary[m] for m in q["evidence"])
rows = [
    {"entry_id": "D01", "query": q["q"], "answer": t2[qid]["answer"], "reference_answer": ref},
    {"entry_id": "D02", "query": q["q"], "answer": new_answer, "reference_answer": ref},
]
keyrows = [{"entry_id": "D01", "arm": "old", "qid": qid}, {"entry_id": "D02", "arm": "new", "qid": qid}]
# 8 条 joint2 包内锚点
jkey = json.loads((W / "v8_joint2_key.json").read_text(encoding="utf-8"))
jentries = {}
for p in (1, 2, 3, 4):
    for e in json.loads((H / f"v8_joint2_part{p}.json").read_text(encoding="utf-8"))["entries"]:
        jentries[e["entry_id"]] = e
for k in jkey["key"]:
    if k["arm"] != "anchor":
        continue
    e = jentries[k["entry_id"]]
    eid = f"D{len(rows)+1:02d}"
    rows.append({"entry_id": eid, "query": e["query"], "answer": e["answer"], "reference_answer": e["reference_answer"]})
    keyrows.append({"entry_id": eid, "arm": "anchor", "qid": k["qid"], "known_score": k["known_score"]})
(H / "v8_z093_union_pkg.json").write_text(json.dumps({"note": "Z093 并集补证据旧/新答案 + 8 锚点",
                                                      "rubric": jkey["rubric"], "entries": rows},
                                                     ensure_ascii=False, indent=1), encoding="utf-8")
(W / "v8_z093_union_key.json").write_text(json.dumps({"key": keyrows}, ensure_ascii=False, indent=1), encoding="utf-8")
(W / "v8_z093_union_answer.json").write_text(json.dumps({"qid": qid, "selected": selected,
                                                         "answer": new_answer}, ensure_ascii=False, indent=1),
                                              encoding="utf-8")
print("package", len(rows))
