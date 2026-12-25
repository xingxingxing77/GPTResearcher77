# -*- coding: utf-8 -*-
"""plan/83 基线：从跑批工作目录生成对号输入（每题的冻结标准小问 + 产品小问题）。

用法：
    .venv/Scripts/python.exe p127_b_mapping_inputs.py --work outputs/plan83/evidence_127/work --out-root p81_v5_plan83glm --prefix P81V5PLAN83GLM --out outputs/plan83/evidence_127/mapping/baseline_materials.json
"""
from __future__ import annotations

import argparse
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
FROZEN = ROOT / "outputs" / "wm_eval_partial_v5" / "frozen"


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--work", required=True)
    parser.add_argument("--out-root", required=True)
    parser.add_argument("--prefix", required=True)
    parser.add_argument("--out", required=True)
    parser.add_argument("--tasks", default=",".join(f"PE{i:02d}" for i in range(1, 13)))
    args = parser.parse_args()

    tasks_doc = json.loads((FROZEN / "tasks.json").read_text(encoding="utf-8-sig"))
    tasks = tasks_doc if isinstance(tasks_doc, list) else tasks_doc.get("tasks", tasks_doc)
    subs = {
        t["task_id"]: [
            {"subq_id": s.get("id") or s.get("subq_id"), "text": s.get("text") or s.get("question")}
            for s in t.get("sub_questions", [])
        ]
        for t in tasks
    }

    work = Path(args.work)
    materials = []
    for task in [x.strip() for x in args.tasks.split(",") if x.strip()]:
        meta_path = work / args.out_root / f"{args.prefix}_{task}_on" / "meta.json"
        if not meta_path.is_file():
            raise SystemExit(f"缺少 {meta_path}")
        meta = json.loads(meta_path.read_text(encoding="utf-8-sig"))
        facets = (meta.get("task_state") or {}).get("facets") or []
        materials.append(
            {
                "task_id": task,
                "sub_questions": subs[task],
                "facets": [{"facet_index": i, "text": f["text"]} for i, f in enumerate(facets)],
            }
        )

    out = Path(args.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(materials, ensure_ascii=False, indent=0), encoding="utf-8")
    print(json.dumps({"tasks": len(materials), "facets": sum(len(m["facets"]) for m in materials),
                      "sub_questions": sum(len(m["sub_questions"]) for m in materials),
                      "out": str(out)}, ensure_ascii=False))


if __name__ == "__main__":
    main()
