# -*- coding: utf-8 -*-
"""Build the full-200 baseline utility-scoring package (116 top5 entries).

Reference answer = official evidence summary for the query. Rater sees query,
original memory summary, reference, rubric; no labels/group. Key file maps
entry_id -> qid/memory/is_evidence for analysis only.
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
devq = {q["id"]: q for q in dev["queries"]}
evidence = {q["id"]: set(q.get("evidence") or []) for q in dev["queries"]}
disputed = {q["id"] for q in dev["queries"] if q.get("label_status") == "disputed"}


def pool_of(q):
    sm = scores[q["id"]].get("scores", {})
    p = [m for m, s in sorted(sm.items(), key=lambda kv: (-kv[1], kv[0])) if s >= T]
    qy = _extract_years(q["q"])
    if qy:
        p = [m for m in p if not (_extract_years(q["q"] + " " + summary[m])
                                  and qy.isdisjoint(_extract_years(q["q"] + " " + summary[m])))]
    return p[:8]


entries = []
for q in dev["queries"]:
    if q["label"] == "irrelevant" or q["id"] in disputed:
        continue
    pool = pool_of(q)
    if not pool:
        continue
    sig = f"{q['id']}|{'|'.join(pool)}"
    a = base.get(sig)
    kept = pool if a is None else [m for i, m in enumerate(pool) if i in set(a)]
    ev = [m for m in sorted(evidence[q["id"]]) if m in summary]
    reference = "\n\n".join(summary[m] for m in ev) if ev else "（该查询没有标注官方证据）"
    for m in kept[:5]:
        entries.append({"qid": q["id"], "memory_id": m, "query": q["q"],
                        "memory_text": summary[m], "reference_answer": reference,
                        "is_evidence": m in evidence[q["id"]]})

entries.sort(key=lambda e: hashlib.sha1(f"{e['qid']}|{e['memory_id']}".encode()).hexdigest())
rows, key = [], []
for i, e in enumerate(entries, 1):
    eid = f"B{i:03d}"
    rows.append({"entry_id": eid, "query": e["query"], "memory_text": e["memory_text"],
                 "reference_answer": e["reference_answer"]})
    key.append({"entry_id": eid, "qid": e["qid"], "memory_id": e["memory_id"],
                "is_evidence": e["is_evidence"]})

rubric = {
    "scale": {
        "1.0": "完整答案：包含回答查询所需的全部关键事实，且无冲突/过时；用户可直接使用。",
        "0.75": "基本可用：关键结论正确，缺次要细节或需少量补充，不影响行动。",
        "0.5": "部分回答：给出部分关键事实或背景，用户仍需自行检索/核对才能完成。",
        "0.25": "低价值：只沾边，或含明显冲突/过时信息，可能误导。",
        "0": "无关：不能回答查询。",
    },
    "rules": [
        "以 reference_answer 为参考事实，只判断 memory_text 本身对回答查询的价值。",
        "如果 memory_text 的关键数字/口径与 reference_answer 冲突，最高只能给 0.25。",
        "如果 memory_text 只覆盖部分关键事实、缺的是用户必须知道的关键项，给 0.25–0.5。",
        "如果 memory_text 覆盖全部关键事实、仅有措辞/顺序差异，给 1.0。",
        "如果 reference_answer 自身明显矛盾或无法判断，在 reference_ok 填 no，并在 reason 里说明。",
        "不联网、不读项目内其他文件、不猜 memory_text 之外还有没有别的资料。",
    ],
    "output_fields": ["entry_id", "score", "missing", "actionable", "confidence", "reference_ok", "reason"],
}

(DEV / "handoff/utility_scoring_full200_input.json").write_text(json.dumps({
    "note": "全量 200 条基线盲评输入：116 条前五记忆，已打乱。不含证据标签/组别/记忆编号。",
    "rubric": rubric,
    "entries": rows,
}, ensure_ascii=False, indent=1), encoding="utf-8")
(DEV / "p18_n_full200_key.json").write_text(json.dumps(key, ensure_ascii=False, indent=1), encoding="utf-8")

from collections import Counter
print("entries:", len(rows), "queries:", len({k['qid'] for k in key}),
      "evidence entries:", sum(1 for k in key if k['is_evidence']),
      "non-evidence:", sum(1 for k in key if not k['is_evidence']))
