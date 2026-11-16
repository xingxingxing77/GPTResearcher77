# -*- coding: utf-8 -*-
"""Build the input package for offline memory enrichment.

One record per memory: own query, original summary, and the fetched source
pages (path + title + size). No eval labels, evidence, checklists or judge data.
"""
import json
from pathlib import Path

ROOT = Path(r"E:\GPT Researcher")
DEV = ROOT / "outputs/memory_eval_v4/dev"
HAND = DEV / "handoff"

memories = json.loads((HAND / "holdout_pack/memories.json").read_text(encoding="utf-8"))["memories"]
corpus = {c["query"]: c for c in json.loads(
    (ROOT / "outputs/memory_eval_v3/corpus_v3.json").read_text(encoding="utf-8"))["corpus"]}
manifest = {r["url"]: r for r in json.loads(
    (DEV / "source_pages_manifest.json").read_text(encoding="utf-8"))}

records = []
missing = []
for m in memories:
    c = corpus.get(m["own_query"], {})
    urls = c.get("source_urls") or []
    sources = []
    for u in urls:
        row = manifest.get(u, {})
        if not row.get("ok"):
            sources.append({"url": u, "ok": False, "title": "", "chars": 0, "text_path": ""})
            continue
        p = ROOT / row["path"]
        if not p.exists():
            p = ROOT / ".tmp/pages" / Path(row["path"]).name
        if not p.exists():
            sources.append({"url": u, "ok": False, "title": row.get("title", ""), "chars": 0, "text_path": ""})
            continue
        sources.append({"url": u, "ok": True, "title": row.get("title", ""),
                        "chars": row.get("chars", 0), "text_path": str(p)})
    ok_n = sum(1 for s in sources if s["ok"])
    if ok_n == 0:
        missing.append(m["memory_id"])
    records.append({
        "memory_id": m["memory_id"],
        "topic": m.get("topic", ""),
        "own_query": m["own_query"],
        "original_summary": m["summary"],
        "sources": sources,
    })

out = {
    "note": "离线扩写输入。只含记忆自身查询、原摘要与已抓取来源页；不含评测标签、证据、候选清单、判定结果或指标。",
    "count": len(records),
    "memories_without_sources": missing,
    "records": records,
}
(HAND / "enrich_input.json").write_text(json.dumps(out, ensure_ascii=False, indent=1), encoding="utf-8")
print("records:", len(records), "without sources:", missing,
      "source pages ok:", sum(1 for r in records for s in r["sources"] if s["ok"]))
