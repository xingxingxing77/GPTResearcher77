# -*- coding: utf-8 -*-
"""两阶段判定验证：M17（两条证据都在池里，判定只放行一条）。

阶段 1：现有判定结果；阶段 2：用多事实选择器在完整池上补覆盖（只加不减）。
生成新答案，与旧答案 + 8 条 W1 锚点同包盲评。
"""
import io
import json
import os
import re
import sqlite3
import sys
from pathlib import Path

sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding="utf-8")
os.environ["NO_PROXY"] = "localhost,127.0.0.1,::1"
import httpx

ROOT = Path(r"E:\GPT Researcher")
W = ROOT / "outputs/memory_eval_v4/frozen/work"
H = ROOT / "outputs/memory_eval_v4/dev/handoff"
DB = ROOT / "outputs/memory_eval_v4/data_gap_expanded2/mem_v3_expanded2.sqlite3"

v = {q["id"]: q for q in json.loads((W / "frozen_set_m.json").read_text(encoding="utf-8"))["queries"]}
j = {r["qid"]: r for r in json.loads((W / "frozen_m_judge_result.json").read_text(encoding="utf-8"))["rows"]}
old = json.loads((W / "frozen_m_answers.json").read_text(encoding="utf-8"))
conn = sqlite3.connect("file:" + str(DB).replace("\\", "/") + "?mode=ro", uri=True)
conn.row_factory = sqlite3.Row
summary = {r["id"][:8]: r["summary"] for r in conn.execute("SELECT id, summary FROM episodic_memories")}
conn.close()
qid = "M17"
q = v[qid]
ev = set(q["evidence"])
pool = j[qid]["pool"]
ret = j[qid]["returned"]
missing = [m for m in q["evidence"] if m not in ret]
print("evidence", q["evidence"], "pool", pool, "returned", ret, "missing", missing)
assert missing and all(m in pool for m in missing), "missing evidence not in pool"


def load_key():
    for line in (ROOT / ".env").read_text(encoding="utf-8").splitlines():
        m = re.match(r"^(ARK_API_KEY|ARK_BASE_URL|ARK_GATE_MODEL)=(.*)$", line.strip())
        if m:
            os.environ.setdefault(m.group(1), m.group(2).strip())
    return (os.environ["ARK_API_KEY"],
            os.environ.get("ARK_BASE_URL", "https://ark.cn-beijing.volces.com/api/coding"),
            os.environ.get("ARK_GATE_MODEL", "glm-5.3-flash"))


KEY, BASE, MODEL = load_key()
# 阶段 2：完整池多事实选择
lines = [f"[{m}] {summary.get(m, '')}" for m in pool]
user = (f"查询：{q['q']}\n\n候选记忆：\n" + "\n\n".join(lines) + "\n\n"
        "查询包含两个事实问题。请选出最多 3 条最能回答查询的记忆；两个子问题分别由两条记忆覆盖时，两条都要选；"
        "同事实不同数字时选与查询口径一致的。只输出 JSON：{\"selected\": [\"8位编号\"], \"reason\": \"一句话\"}")
body = {"model": MODEL, "max_tokens": 16384, "temperature": 0.0,
        "system": "你是记忆交付选择器，只输出 JSON。", "messages": [{"role": "user", "content": user}]}
with httpx.Client(trust_env=False, timeout=180.0) as client:
    r = client.post(f"{BASE}/v1/messages", headers={"x-api-key": KEY, "anthropic-version": "2023-06-01"},
                    json=body, timeout=180.0)
text = "".join(b.get("text", "") for b in r.json().get("content", []) if isinstance(b, dict) and b.get("type") == "text") if r.status_code == 200 else ""
m = re.search(r"\{[\s\S]*\}", text)
sel = json.loads(m.group(0))["selected"] if m else []
print("stage2 selected", sel)

# 生成新答案
blocks = "\n\n".join(f"[记忆{i+1}] {summary[x]}" for i, x in enumerate(sel[:3]))
ans_user = f"用户查询：{q['q']}\n\n可用记忆：\n{blocks}\n\n请只依据上述记忆回答。"
ans_body = {"model": MODEL, "max_tokens": 4096, "temperature": 0.0,
            "system": "你是记忆问答助手。只依据提供的记忆回答；没有所问事实时明确说没有，不要编造。",
            "messages": [{"role": "user", "content": ans_user}]}
with httpx.Client(trust_env=False, timeout=200.0) as client:
    ar = client.post(f"{BASE}/v1/messages", headers={"x-api-key": KEY, "anthropic-version": "2023-06-01"},
                     json=ans_body, timeout=200.0)
new_answer = "".join(b.get("text", "") for b in ar.json().get("content", []) if isinstance(b, dict) and b.get("type") == "text") if ar.status_code == 200 else ""
print("new answer", "ok" if new_answer else f"fail {ar.status_code}")

ref = "\n\n".join(summary[x] for x in q["evidence"])
jkey = json.loads((W / "v8_joint2_key.json").read_text(encoding="utf-8"))
jent = {}
for p in (1, 2, 3, 4):
    for e in json.loads((H / f"v8_joint2_part{p}.json").read_text(encoding="utf-8"))["entries"]:
        jent[e["entry_id"]] = e
rows = [
    {"entry_id": "D01", "query": q["q"], "answer": old[qid]["answer"], "reference_answer": ref},
    {"entry_id": "D02", "query": q["q"], "answer": new_answer, "reference_answer": ref},
]
keyrows = [{"entry_id": "D01", "arm": "old", "qid": qid}, {"entry_id": "D02", "arm": "new", "qid": qid}]
for k in jkey["key"]:
    if k["arm"] != "anchor":
        continue
    e = jent[k["entry_id"]]
    eid = f"D{len(rows)+1:02d}"
    rows.append({"entry_id": eid, "query": e["query"], "answer": e["answer"], "reference_answer": e["reference_answer"]})
    keyrows.append({"entry_id": eid, "arm": "anchor", "qid": k["qid"], "known_score": k["known_score"]})
(H / "m17_two_stage_pkg.json").write_text(json.dumps({"note": "M17 两阶段覆盖旧/新答案 + 8 锚点",
                                                       "rubric": jkey["rubric"], "entries": rows},
                                                      ensure_ascii=False, indent=1), encoding="utf-8")
(W / "m17_two_stage_key.json").write_text(json.dumps({"key": keyrows}, ensure_ascii=False, indent=1), encoding="utf-8")
(W / "m17_two_stage_answer.json").write_text(json.dumps({"qid": qid, "selected": sel, "answer": new_answer},
                                                         ensure_ascii=False, indent=1), encoding="utf-8")
print("package", len(rows))
