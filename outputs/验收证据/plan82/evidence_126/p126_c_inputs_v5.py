# -*- coding: utf-8 -*-
"""plan/82 旧卷验收：生成对号和盲评的输入文件（不打印题面）。

输入：第五版卷 frozen/tasks.json、work/p81_v5_plan82 里每道题的产品账本和报告。
输出：mapping/mapping_input.json、pipeline_eval/p81_v5_plan82/ratings_input.json。
"""
from __future__ import annotations

import json
import re
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
FROZEN = ROOT / "outputs" / "wm_eval_partial_v5" / "frozen"
WORK = HERE / "work" / "p81_v5_plan82"
PREFIX = "P81V5PLAN82"
DECL_RE = re.compile(r"\n##\s*(?:未覆盖/未完成方面|需要确认的信息)", re.S)


def report_body(text: str) -> str:
    match = DECL_RE.search(text or "")
    return (text[: match.start()] if match else text or "").rstrip()


def main() -> None:
    tasks = json.loads((FROZEN / "tasks.json").read_text(encoding="utf-8"))["tasks"]
    mapping, ratings = [], []
    for task in tasks:
        tid = task["task_id"]
        meta = json.loads((WORK / f"{PREFIX}_{tid}_on" / "meta.json").read_text(encoding="utf-8"))
        facets = (meta.get("task_state") or {}).get("facets") or []
        subs = [{"subq_id": s["subq_id"], "text": s["text"]} for s in task["sub_questions"]]
        mapping.append({
            "task_id": tid,
            "sub_questions": subs,
            "facets": [{"facet_index": i, "text": f.get("text", "")} for i, f in enumerate(facets)],
        })
        report = (WORK / f"{PREFIX}_{tid}_on" / "report.md").read_text(encoding="utf-8")
        ratings.append({"task_id": tid, "sub_questions": subs, "report_body": report_body(report)})
    (HERE / "mapping").mkdir(exist_ok=True)
    (HERE / "pipeline_eval" / "p81_v5_plan82").mkdir(parents=True, exist_ok=True)
    (HERE / "mapping" / "mapping_input.json").write_text(json.dumps(mapping, ensure_ascii=False, indent=1), encoding="utf-8")
    (HERE / "pipeline_eval" / "p81_v5_plan82" / "ratings_input.json").write_text(json.dumps(ratings, ensure_ascii=False, indent=1), encoding="utf-8")
    print(json.dumps({
        "tasks": len(mapping),
        "sub_questions": sum(len(x["sub_questions"]) for x in mapping),
        "facets": sum(len(x["facets"]) for x in mapping),
        "report_chars": sum(len(x["report_body"]) for x in ratings),
    }, ensure_ascii=False, indent=1))


if __name__ == "__main__":
    main()
