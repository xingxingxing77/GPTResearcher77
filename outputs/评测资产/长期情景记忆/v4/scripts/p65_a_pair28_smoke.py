# -*- coding: utf-8 -*-
"""3 条被 pair28 变体救回的双记忆题：生成答案 + 盲评小包（冒烟，n=3，不作能力结论）。

输入：frozen_set_v8、frozen_v8_rerank_scores、frozen_v8_judge_pair28_focus
输出：frozen_v8_answers_pair28_focus.json、dev/handoff/v8_pair28_smoke_pkg.json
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
QIDS = ["Z099", "Z123", "Z125"]

v = {q["id"]: q for q in json.loads((W / "frozen_set_v8.json").read_text(encoding="utf-8"))["queries"]}
scores = json.loads((W / "frozen_v8_rerank_scores_k20_10.json").read_text(encoding="utf-8"))
pair = json.loads((W / "frozen_v8_judge_pair28_focus.json").read_text(encoding="utf-8"))["rows"]
conn = sqlite3.connect("file:" + str(DB).replace("\\", "/") + "?mode=ro", uri=True)
conn.row_factory = sqlite3.Row
summary = {r["id"][:8]: r["summary"] for r in conn.execute("SELECT id, summary FROM episodic_memories")}
conn.close()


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
    for qid in QIDS:
        q = v[qid]
        ranked = sorted(pair[qid]["returned"], key=lambda m: -scores[qid]["scores"].get(m, 0))[:3]
        if not ranked:
            ranked = q["evidence"]
        blocks = "\n\n".join(f"[记忆{i+1}] {summary[m]}" for i, m in enumerate(ranked))
        user = f"用户查询：{q['q']}\n\n可用记忆：\n{blocks}\n\n请只依据上述记忆回答。"
        body = {"model": MODEL, "max_tokens": 4096, "temperature": 0.0, "system": SYSTEM,
                "messages": [{"role": "user", "content": user}]}
        r = client.post(f"{BASE}/v1/messages", headers={"x-api-key": KEY, "anthropic-version": "2023-06-01"},
                        json=body, timeout=200.0)
        text = ""
        if r.status_code == 200:
            text = "".join(b.get("text", "") for b in r.json().get("content", [])
                           if isinstance(b, dict) and b.get("type") == "text").strip()
        items.append({"qid": qid, "query": q["q"], "delivered": ranked, "answer": text,
                      "reference_answer": "\n\n".join(summary[m] for m in q["evidence"])})
        print(qid, "answer", "ok" if text else f"fail {r.status_code}")

(W / "frozen_v8_answers_pair28_focus.json").write_text(json.dumps(items, ensure_ascii=False, indent=1), encoding="utf-8")

RUBRIC = ("评分档位：1.0 完整回答（查询所需关键事实都在，且无明显冲突）；0.75 基本可用（关键事实基本都在，缺次要细节）；"
          "0.5 部分回答（只答了一部分/只有背景）；0.25 只沾边或有冲突；0 无关。"
          "记忆/回答中没有所问事实时，明确说“没有该信息”算缺失声明，不按编造扣分，但仍按回答问题程度打分。"
          "不要按回答长度评分。")
entries = [{"entry_id": f"P{i:02d}", "query": it["query"], "answer": it["answer"],
            "reference_answer": it["reference_answer"]} for i, it in enumerate(items, 1)]
(H / "v8_pair28_smoke_pkg.json").write_text(json.dumps({"note": "pair28 救回 3 条双记忆题的答案冒烟包（n=3）",
                                                        "rubric": RUBRIC, "entries": entries},
                                                       ensure_ascii=False, indent=1), encoding="utf-8")
print("package ->", H / "v8_pair28_smoke_pkg.json")
