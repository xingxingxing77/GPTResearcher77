# -*- coding: utf-8 -*-
"""Compare baseline (summary judge) vs full-text judge per query.

Reads dev/p18_d_fulltext_<cap>.json plus both caches; writes a markdown digest
at .tmp/p18_d_digest.md for the report.
"""
import json
import math
import sys
from pathlib import Path

ROOT = Path(r"E:\GPT Researcher")
DEV = ROOT / "outputs/评测资产/长期情景记忆/v4/dev"
sys.path.insert(0, str(ROOT))
from gpt_researcher.memory.episodic_memory import _extract_years  # noqa: E402

CAP = sys.argv[1] if len(sys.argv) > 1 else "2400"
THRESHOLD = float(sys.argv[2]) if len(sys.argv) > 2 else 3.0
CAP_TOP = 8

dev = json.loads((DEV / "dev_set_draft.json").read_text(encoding="utf-8"))
scores = json.loads((DEV / "rerank_scores_k20_10.json").read_text(encoding="utf-8"))
mft = json.loads((DEV / "memory_full_text.json").read_text(encoding="utf-8"))
summary = {m["memory_id"]: m["summary"] for m in mft}
base_cache = json.loads((DEV / "p18_b_judge_cache.json").read_text(encoding="utf-8"))
ft_cache = json.loads((DEV / f"p18_d_cache_fulltext_{CAP}.json").read_text(encoding="utf-8"))
devq = {q["id"]: q for q in dev["queries"]}

rows = []
for q in dev["queries"]:
    qid = q["id"]
    sm = scores[qid].get("scores", {})
    ordered = sorted(sm.items(), key=lambda kv: (-kv[1], kv[0]))
    passing = [m for m, s in ordered if s >= THRESHOLD]
    qy = _extract_years(q["q"])
    if qy:
        kept = []
        for m in passing:
            my = _extract_years(q["q"] + " " + summary[m])
            if my and qy.isdisjoint(my):
                continue
            kept.append(m)
        passing = kept
    passing = passing[:CAP_TOP]
    if not passing:
        continue
    sig = f"{qid}|{'|'.join(passing)}"
    base = base_cache.get(sig)
    ft = ft_cache.get(sig)

    def apply(approved):
        if approved is None:
            return list(passing), True
        return [m for i, m in enumerate(passing) if i in set(approved)], False

    base_top5, base_fo = apply(base)
    ft_top5, ft_fo = apply(ft)
    ev = set(q.get("evidence", []))
    label = q["label"]

    def stats(top5):
        if label == "irrelevant":
            return {"n": len(top5), "good": 0, "bad": len(top5)}
        good = len([m for m in top5 if m in ev])
        return {"n": len(top5), "good": good, "bad": len(top5) - good}

    b, f = stats(base_top5[:5]), stats(ft_top5[:5])
    rows.append({
        "qid": qid, "label": label, "q": q["q"][:60],
        "base_n": b["n"], "base_good": b["good"], "base_bad": b["bad"],
        "ft_n": f["n"], "ft_good": f["good"], "ft_bad": f["bad"],
        "removed": [m for m in base_top5[:5] if m not in ft_top5[:5]],
        "added": [m for m in ft_top5[:5] if m not in base_top5[:5]],
        "base_fo": base_fo, "ft_fo": ft_fo,
        "eligible": base is not None and ft is not None,
    })

elig = [r for r in rows if r["eligible"]]
rel = [r for r in elig if r["label"] != "irrelevant"]
irr = [r for r in elig if r["label"] == "irrelevant"]
bg = sum(r["base_good"] for r in rel)
fg = sum(r["ft_good"] for r in rel)
bt = sum(r["base_n"] for r in rel)
ftt = sum(r["ft_n"] for r in rel)
irr_base = sum(1 for r in irr if r["base_n"] > 0)
irr_ft = sum(1 for r in irr if r["ft_n"] > 0)
direct = [r for r in elig if r["label"] == "direct"]
hit_base = sum(1 for r in direct if r["base_good"] > 0)
hit_ft = sum(1 for r in direct if r["ft_good"] > 0)

lines = [
    f"# 全文判定 vs 摘要判定 · 门槛 {THRESHOLD} · 全文上限 {CAP} 字",
    "",
    f"- 可对照查询数：{len(elig)} / {len(rows)}",
    f"- 前五精确率：摘要 {bg}/{bt} = {bg/bt:.1%} → 全文 {fg}/{ftt} = {fg/ftt:.1%}",
    f"- 命中率（直接查询）：摘要 {hit_base}/{len(direct)} = {hit_base/len(direct):.1%} → "
    f"全文 {hit_ft}/{len(direct)} = {hit_ft/len(direct):.1%}",
    f"- 无关误召回率：摘要 {irr_base}/{len(irr)} = {irr_base/len(irr):.1%} → "
    f"全文 {irr_ft}/{len(irr)} = {irr_ft/len(irr):.1%}",
    "",
    "## 判定差异明细（仅列 top5 有变化的查询）",
    "",
    "| 查询 | 类型 | 摘要(正确/错误) | 全文(正确/错误) | 被剔除记忆 | 新增记忆 |",
    "|---|---|---|---|---|---|",
]
for r in elig:
    if r["base_good"] == r["ft_good"] and r["base_bad"] == r["ft_bad"]:
        continue
    lines.append(
        f"| {r['qid']} | {r['label']} | {r['base_good']}/{r['base_bad']} | {r['ft_good']}/{r['ft_bad']} "
        f"| {','.join(r['removed']) or '-'} | {','.join(r['added']) or '-'} |"
    )

nojudge = [r for r in rows if not r["eligible"]]
lines += ["", f"## 缺判定记录的查询：{len(nojudge)}"]
for r in nojudge[:20]:
    lines.append(f"- {r['qid']} base_missing={r['base_fo']} ft_missing={r['ft_fo']}")

(ROOT / ".tmp/p18_d_digest.md").write_text("\n".join(lines), encoding="utf-8")
print(f"wrote .tmp/p18_d_digest.md rows={len(rows)} eligible={len(elig)} p5 {bg/bt:.3f}->{fg/ftt:.3f}")
