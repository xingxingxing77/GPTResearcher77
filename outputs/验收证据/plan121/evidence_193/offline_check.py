#!/usr/bin/env python
# -*- coding: utf-8 -*-
import asyncio, json
from pathlib import Path
from types import SimpleNamespace
import sys
sys.path.insert(0, str(Path.cwd()))
from gpt_researcher.context.evidence_relevance import rank_evidence_entries

ROOT = Path(".")
OUT = ROOT / "outputs" / "验收证据" / "plan121" / "evidence_193"


class ScoreRerank:
    def __init__(self, scores):
        self.scores = scores

    async def rerank(self, query, candidates):
        return SimpleNamespace(
            scores={cid: self.scores.get(cid, 0.0) for cid, _ in candidates},
            model_revision="recorded@evidence_191",
        )


async def eval_exam(exam, tasks, scores_by_task, out_name):
    rows = []
    tot = {"ev": 0, "ev_keep": 0, "ds": 0, "ds_keep": 0, "fact": 0, "fact_keep": 0}
    for t in tasks:
        tid = t["task_id"]
        docs = t["dossier"]
        raw_scores = scores_by_task[tid]
        entries = [(d, "", "content-" + d) for d in docs]
        idx_scores = {str(i): float(raw_scores[str(i)]) for i in range(len(docs)) if str(i) in raw_scores}
        # missing score positions (over rank_limit) are not scored by design; for offline we score up to rank_limit=20
        facet_groups = []
        for f in (t.get("facts") or []):
            doc = f.get("doc")
            if doc:
                facet_groups.append({doc})
        outcome = await rank_evidence_entries(
            entries, t.get("query", ""), ScoreRerank(idx_scores),
            rank_limit=20, top_n=10, facet_sources=facet_groups,
        )
        kept = {src for src, _, _ in outcome.kept}
        ev = [d for d in docs if "-E" in d]
        ds = [d for d in docs if "-D" in d]
        facts = {f["doc"] for f in (t.get("facts") or []) if f.get("doc")}
        tot["ev"] += len(ev); tot["ev_keep"] += sum(1 for d in ev if d in kept)
        tot["ds"] += len(ds); tot["ds_keep"] += sum(1 for d in ds if d in kept)
        tot["fact"] += len(facts); tot["fact_keep"] += sum(1 for d in facts if d in kept)
        rows.append({
            "task_id": tid,
            "kept_n": len(outcome.kept), "dropped_n": len(outcome.dropped),
            "evidence_dropped": [d for d in ev if d not in kept],
            "distractor_dropped_n": sum(1 for d in ds if d not in kept),
            "fact_docs_missing": sorted(facts - kept),
            "top_n": outcome.top_n, "protected_n": len(outcome.protected),
        })
    (OUT / out_name).write_text(json.dumps({"exam": exam, "totals": tot, "rows": rows}, ensure_ascii=False, indent=1), encoding="utf-8")
    print(exam, tot, "rows with fact missing:", [(r["task_id"], r["fact_docs_missing"]) for r in rows if r["fact_docs_missing"]])


async def main():
    mf = json.loads((ROOT / "outputs/验收证据/plan121/evidence_191/measure_other_exams_product_format.json").read_text(encoding="utf-8"))
    rows = {(r["exam"], r["task_id"]): r["scores"] for r in mf["rows"]}
    for exam, path in [
        ("领域卷", "outputs/考卷/工作记忆/领域卷/frozen/tasks.json"),
        ("长任务卷", "outputs/考卷/工作记忆/长任务卷/frozen/tasks.json"),
        ("标准卷", "outputs/考卷/工作记忆/标准卷/frozen/tasks.json"),
    ]:
        tasks = json.loads((ROOT / path).read_text(encoding="utf-8"))["tasks"]
        scores = {t["task_id"]: rows[(exam, t["task_id"])] for t in tasks}
        await eval_exam(exam, tasks, scores, f"offline_{exam}.json")
    v5 = json.loads((ROOT / "outputs/验收证据/plan121/evidence_191/measure_12_tasks.json").read_text(encoding="utf-8"))
    tasks = []
    scores = {}
    for t in v5["tasks"]:
        docs = [x["doc_id"] for x in t["detail"]]
        tasks.append({"task_id": t["task_id"], "dossier": docs, "query": "", "facts": []})
        scores[t["task_id"]] = {str(i): x["score"] for i, x in enumerate(t["detail"])}
    await eval_exam("v5r2", tasks, scores, "offline_v5r2.json")


if __name__ == "__main__":
    asyncio.run(main())
