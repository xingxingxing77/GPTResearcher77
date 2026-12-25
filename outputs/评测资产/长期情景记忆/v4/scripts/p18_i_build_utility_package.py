# -*- coding: utf-8 -*-
"""Build the blind utility-scoring package for option 1 (graded metric).

27 entries = 9 adjudicated partial answers + 9 complete controls + 9 irrelevant
controls, shuffled; the rater sees only query, memory text, must-have facts and
the rubric. Group labels live in a separate key file (not for raters).

Writes:
  dev/handoff/utility_scoring_input.json   (rater-facing, 27 entries)
  dev/handoff/utility_scoring_input.md     (same content, readable)
  dev/p18_i_utility_key.json               (private: entry_id -> group/qid/memory)
"""
import hashlib
import json
import sys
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
mquery = {m["memory_id"]: m["query"] for m in mft}
base = json.loads((DEV / "p18_b_judge_cache.json").read_text(encoding="utf-8"))
checklists = json.loads((DEV / "handoff/oracle_checklists.json").read_text(encoding="utf-8"))["checklists"]
adj = json.loads((DEV / "handoff/adjudication_result.json").read_text(encoding="utf-8"))
sample_qids = [r["qid"] for r in json.loads((DEV / "handoff/oracle_input_v2.json").read_text(encoding="utf-8"))["rows"]]
devq = {q["id"]: q for q in dev["queries"]}
evidence = {q["id"]: set(q.get("evidence") or []) for q in dev["queries"]}
disputed = {q["id"] for q in dev["queries"] if q.get("label_status") == "disputed"}
corpus = json.loads((ROOT / "outputs/评测资产/长期情景记忆/v3/corpus_v3.json").read_text(encoding="utf-8"))["corpus"]
mtopic = {m["memory_id"]: c["topic"] for m in mft for c in corpus if c["query"] == m["query"]}
qtheme = {q["id"]: q["theme"] for q in dev["queries"]}

# ---- 9 partial entries from the independent adjudication ----
partials = [(r["qid"], r["disputed_memory_id"]) for r in adj["rows"] if r["verdict"] == "部分相关"]
assert len(partials) == 9, len(partials)
partial_qids = {q for q, _ in partials}

# ---- 9 complete controls: official/confirmed complete answers, distinct query & memory ----
complete_candidates = [
    ("D001", "49c6a2d7"), ("D004", "62800267"), ("D009", "0254252e"),
    ("D024", "e9b9dfc2"), ("D027", "720485b5"), ("D029", "22b9c36a"),
    ("D043", "4d139c43"), ("D046", "8f2029b8"), ("D067", "73f3751e"),
]
# sanity: not in partial queries, evidence present, distinct memories
seen_mem = set()
for qid, mid in complete_candidates:
    q = devq[qid]
    pool = [m for m, s in sorted(scores[qid].get("scores", {}).items(), key=lambda kv: (-kv[1], kv[0])) if s >= T]
    qy = _extract_years(q["q"])
    if qy:
        pool = [m for m in pool if not (_extract_years(q["q"] + " " + summary[m]) and qy.isdisjoint(_extract_years(q["q"] + " " + summary[m])))]
    pool = pool[:8]
    assert mid in pool and mid in evidence[qid] and mid not in seen_mem and qid not in partial_qids
    seen_mem.add(mid)

# ---- 9 irrelevant controls: query + memory from a different topic, not in evidence ----
irrelevant_candidates = []
used_q = {q for q, _ in partials} | {q for q, _ in complete_candidates}
memory_by_topic = {}
for m in mft:
    memory_by_topic.setdefault(mtopic.get(m["memory_id"], "?"), []).append(m["memory_id"])
for qid in ["D005", "D006", "D007", "D008", "D010", "D022", "D025", "D026", "D030"]:
    q = devq[qid]
    assert qid in sample_qids and qid not in used_q
    t = qtheme[qid]
    other_topics = [x for x in memory_by_topic if x != t and memory_by_topic[x]]
    # deterministic pick: first memory of the alphabetically first other topic not in evidence
    for ot in sorted(other_topics):
        mid = next((m for m in sorted(memory_by_topic[ot]) if m not in evidence[qid]), None)
        if mid:
            irrelevant_candidates.append((qid, mid))
            break
    used_q.add(qid)
assert len(irrelevant_candidates) == 9

# ---- build entries (no labels) ----
entries = []
for qid, mid in partials:
    entries.append({"group": "partial", "qid": qid, "memory_id": mid})
for qid, mid in complete_candidates:
    entries.append({"group": "complete", "qid": qid, "memory_id": mid})
for qid, mid in irrelevant_candidates:
    entries.append({"group": "irrelevant", "qid": qid, "memory_id": mid})

entries.sort(key=lambda e: hashlib.sha1(f"{e['qid']}|{e['memory_id']}".encode()).hexdigest())
rater_rows = []
key_rows = []
for i, e in enumerate(entries, 1):
    eid = f"R{i:02d}"
    q = devq[e["qid"]]
    rater_rows.append({
        "entry_id": eid,
        "query": q["q"],
        "memory_text": summary[e["memory_id"]],
        "must_have_facts": checklists[e["qid"]]["facts"],
    })
    key_rows.append({"entry_id": eid, "group": e["group"], "qid": e["qid"], "memory_id": e["memory_id"]})

rubric = {
    "scale": {
        "1.0": "完整答案：包含回答查询所需的全部关键事实，且无冲突/过时；用户可直接使用。",
        "0.75": "基本可用：关键结论正确，缺次要细节或需少量补充，不影响行动。",
        "0.5": "部分回答：给出部分关键事实或背景，用户仍需自行检索/核对才能完成。",
        "0.25": "低价值：只沾边，或含明显冲突/过时信息，可能误导。",
        "0": "无关：不能回答查询。",
    },
    "rules": [
        "只依据给出的记忆文本和 must_have_facts 判断，不联网、不读项目内其他文件。",
        "如果记忆中的关键数字/口径与 must_have_facts 冲突，最高只能给 0.25。",
        "如果记忆只覆盖 must_have_facts 的一部分，且缺的是用户必须知道的关键项，给 0.25–0.5。",
        "如果记忆覆盖全部关键事实、仅有措辞/顺序差异，给 1.0。",
        "不要猜测记忆之外还有没有别的资料；只评这条记忆本身。",
    ],
    "output_fields": ["entry_id", "score", "missing", "actionable", "confidence", "reason"],
}

(DEV / "handoff/utility_scoring_input.json").write_text(json.dumps({
    "note": "盲评输入：27 条，已打乱，不含组别、记忆编号或评测标签。请按 rubric 对每条打分。",
    "rubric": rubric,
    "entries": rater_rows,
}, ensure_ascii=False, indent=1), encoding="utf-8")

lines = [
    "# 盲评输入（27 条，已打乱）",
    "",
    "## 评分标准",
    "",
]
for k, v in rubric["scale"].items():
    lines.append(f"- **{k}**：{v}")
lines += ["", "## 规则", ""] + [f"{i+1}. {r}" for i, r in enumerate(rubric["rules"])]
lines += ["", "## 条目", ""]
for row in rater_rows:
    lines += [
        f"### {row['entry_id']}",
        f"- 查询：{row['query']}",
        f"- 记忆：{row['memory_text']}",
        "- 必含事实：",
    ]
    for f in row["must_have_facts"]:
        lines.append(f"  - {f}")
    lines.append("")
(DEV / "handoff/utility_scoring_input.md").write_text("\n".join(lines), encoding="utf-8")
(DEV / "p18_i_utility_key.json").write_text(json.dumps(key_rows, ensure_ascii=False, indent=1), encoding="utf-8")

from collections import Counter
print("entries:", len(rater_rows), Counter(r["group"] for r in key_rows))
print("round-trip check:", all(r["entry_id"] == k["entry_id"] for r, k in zip(rater_rows, key_rows)))
