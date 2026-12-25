# -*- coding: utf-8 -*-
"""Build handoff packages for the three externally-generated artifacts.

Outputs under outputs/评测资产/长期情景记忆/v4/dev/handoff/:
  adjudication_input.json / .md   (24 A-class bad pairs, no judge outputs)
  oracle_input.json               (50 queries + constraint cards, no labels/evidence)
  holdout_pack/memories.json      (50 memory records)
  holdout_pack/existing_queries.txt (200 query texts only, shuffled)
"""
import hashlib
import json
import sys
from pathlib import Path

ROOT = Path(r"E:\GPT Researcher")
DEV = ROOT / "outputs/评测资产/长期情景记忆/v4/dev"
OUT = DEV / "handoff"
sys.path.insert(0, str(ROOT))
from gpt_researcher.memory.episodic_memory import _extract_years  # noqa: E402

T = 3.0
dev = json.loads((DEV / "dev_set_draft.json").read_text(encoding="utf-8"))
scores = json.loads((DEV / "rerank_scores_k20_10.json").read_text(encoding="utf-8"))
mft = json.loads((DEV / "memory_full_text.json").read_text(encoding="utf-8"))
summary = {m["memory_id"]: m["summary"] for m in mft}
mquery = {m["memory_id"]: m["query"] for m in mft}
base = json.loads((DEV / "p18_b_judge_cache.json").read_text(encoding="utf-8"))
cards = json.loads((DEV / "e1_rewrite_cards.json").read_text(encoding="utf-8"))
corpus = json.loads((ROOT / "outputs/评测资产/长期情景记忆/v3/corpus_v3.json").read_text(encoding="utf-8"))["corpus"]
mtopic = {m["memory_id"]: c["topic"] for m in mft for c in corpus if c["query"] == m["query"]}

OUT.mkdir(parents=True, exist_ok=True)


def pool_of(q):
    sm = scores[q["id"]].get("scores", {})
    passing = [m for m, s in sorted(sm.items(), key=lambda kv: (-kv[1], kv[0])) if s >= T]
    qy = _extract_years(q["q"])
    if qy:
        passing = [m for m in passing
                   if not (_extract_years(q["q"] + " " + summary[m])
                           and qy.isdisjoint(_extract_years(q["q"] + " " + summary[m])))]
    return passing[:8]


# ---------- A. adjudication input (24 pairs) ----------
adj_rows = []
seen_qids = set()
for q in dev["queries"]:
    if q["label"] == "irrelevant":
        continue
    pool = pool_of(q)
    sig = f"{q['id']}|{'|'.join(pool)}"
    appr = base.get(sig)
    kept = pool if appr is None else [m for i, m in enumerate(pool) if i in set(appr)]
    top5 = kept[:5]
    ev = set(q.get("evidence") or [])
    if not any(m in ev for m in top5):
        continue
    ev_mem = next(m for m in top5 if m in ev)
    for m in top5:
        if m in ev:
            continue
        adj_rows.append({
            "row_id": len(adj_rows) + 1,
            "qid": q["id"],
            "query": q["q"],
            "official_evidence": {"memory_id": ev_mem, "summary": summary[ev_mem]},
            "disputed_memory": {
                "memory_id": m,
                "topic": mtopic.get(m, ""),
                "own_query": mquery.get(m, ""),
                "summary": summary[m],
            },
        })
        seen_qids.add(q["id"])

adj_pack = {
    "note": "独立裁定输入。只含查询、官方证据摘要、争议记忆摘要；不含判定器输出、指标或任何结论。",
    "count": len(adj_rows),
    "rows": adj_rows,
}
(OUT / "adjudication_input.json").write_text(json.dumps(adj_pack, ensure_ascii=False, indent=1), encoding="utf-8")

lines = [
    "# 裁定输入（24 条，含官方证据对照）",
    "",
    "| # | 查询编号 | 查询 | 争议记忆 | 该记忆自身查询 |",
    "|---|---|---|---|---|",
]
for r in adj_rows:
    lines.append(f"| {r['row_id']} | {r['qid']} | {r['query']} | {r['disputed_memory']['memory_id']} "
                 f"| {r['disputed_memory']['own_query']} |")
lines += ["", "## 逐条材料（摘要全文）", ""]
for r in adj_rows:
    lines += [
        f"### {r['row_id']}. {r['qid']} {r['query']}",
        f"- 官方证据 {r['official_evidence']['memory_id']}：{r['official_evidence']['summary']}",
        f"- 争议记忆 {r['disputed_memory']['memory_id']}（主题 {r['disputed_memory']['topic']}，"
        f"自身查询「{r['disputed_memory']['own_query']}」）：{r['disputed_memory']['summary']}",
        "",
    ]
(OUT / "adjudication_input.md").write_text("\n".join(lines), encoding="utf-8")

# ---------- B. oracle checklist input (50 queries, shuffled, no labels) ----------
bad_qids = sorted({r["qid"] for r in adj_rows})
# group2: direct hit misses (evidence in pool, rejected)
hit_miss_qids = []
for q in dev["queries"]:
    if q["label"] != "direct":
        continue
    pool = pool_of(q)
    sig = f"{q['id']}|{'|'.join(pool)}"
    appr = base.get(sig)
    kept = pool if appr is None else [m for i, m in enumerate(pool) if i in set(appr)]
    ev = set(q.get("evidence") or [])
    if not any(m in ev for m in kept[:5]):
        hit_miss_qids.append(q["id"])
# group3: baseline fully correct (top5 non-empty, all correct)
correct_qids = []
for q in dev["queries"]:
    if q["label"] == "irrelevant":
        continue
    pool = pool_of(q)
    sig = f"{q['id']}|{'|'.join(pool)}"
    appr = base.get(sig)
    kept = pool if appr is None else [m for i, m in enumerate(pool) if i in set(appr)]
    top5 = kept[:5]
    ev = set(q.get("evidence") or [])
    if top5 and all(m in ev for m in top5):
        correct_qids.append(q["id"])

sample = list(bad_qids) + list(hit_miss_qids)
need = 50 - len(sample)
extra = [qid for qid in sorted(correct_qids) if qid not in sample][:need]
sample += extra

card_fields = ("subject", "metric", "time_scope", "answer_form", "rewritten", "sub_queries")
oracle_rows = []
for qid in sample:
    q = next(x for x in dev["queries"] if x["id"] == qid)
    card = cards.get(qid)
    oracle_rows.append({
        "qid": qid,
        "query": q["q"],
        "constraint_card": {k: card.get(k) for k in card_fields} if card else None,
    })
# deterministic shuffle so group membership is not inferable from order
oracle_rows.sort(key=lambda r: hashlib.sha1(r["qid"].encode()).hexdigest())
(OUT / "oracle_input.json").write_text(json.dumps({
    "note": "只含查询与查询约束卡；不含标签、证据记忆、候选记忆、判定结果或指标。请按查询独立生成校验清单。",
    "count": len(oracle_rows),
    "rows": oracle_rows,
}, ensure_ascii=False, indent=1), encoding="utf-8")

# ---------- C. holdout pack ----------
hold = OUT / "holdout_pack"
hold.mkdir(exist_ok=True)
memories = [{"memory_id": m["memory_id"], "topic": mtopic.get(m["memory_id"], ""),
             "own_query": m["query"], "summary": m["summary"]} for m in mft]
(hold / "memories.json").write_text(json.dumps({
    "note": "评测记忆池（50 条）。标注新查询的 evidence 时只能引用这里的 memory_id。",
    "count": len(memories),
    "memories": memories,
}, ensure_ascii=False, indent=1), encoding="utf-8")
queries = [q["q"] for q in dev["queries"]]
queries.sort(key=lambda t: hashlib.sha1(t.encode()).hexdigest())
(hold / "existing_queries.txt").write_text("\n".join(queries), encoding="utf-8")

(hold / "labeling_rules.md").write_text("""# 标注规则（与现有 200 条评测集同一套语义）

## 标签

- `direct`：记忆中有可直接回答查询核心问题的完整事实（数字、名称、结论、条款内容）。
- `partial`：记忆只提供部分要素、背景或相邻事实，单独不能完整回答。
- `irrelevant`：同领域但无法回答该查询（另一条款、另一年份、另一对象、另一子问题）。

## evidence 字段

- `direct` / `partial`：填写**所有**能回答或部分回答该查询的记忆 `memory_id`（可以多条）；
  现有 200 条只标了一条主证据，导致"等价答案"被算成错误，新集不要重复这个问题。
- `irrelevant`：留空数组 `[]`。

## 判定口径

- 只看记忆摘要能否回答查询本身，不看主题是否相近。
- 同一事实的多种表述都算能回答（例如不同措辞的同一组数字/人名）。
- 不把"需要一步推理才能得到答案"算作能回答，除非记忆中已给出该推理所需的全部事实。
- 查询自身要清楚、单一；模糊或多子问题的查询不要收。

## 难度与主题

- 主题沿用现有 10 个：`T01` RAG/嵌入模型、`T02` 电动车销量、`T03` 欧盟 AI 法案、
  `T04` 中国新能源、`T05` 韦伯望远镜、`T06` 诺贝尔物理学奖、`T07` 量子计算、
  `T08` 半导体供应链、`T09` 气候政策、`T10` 基因编辑。
- 每主题 5–10 条；不要改写现有 200 条查询，不要只换数字/年份。
""", encoding="utf-8")

print("adjudication rows:", len(adj_rows), "unique qids:", len(bad_qids))
print("oracle sample:", len(oracle_rows), "(bad", len(bad_qids), "+ hitmiss", len(hit_miss_qids), "+ correct", len(extra), ")")
print("holdout memories:", len(memories), "existing queries:", len(queries))
