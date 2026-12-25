# -*- coding: utf-8 -*-
"""plan/102：冻结固定材料到 evidence_152/inputs（只读引用 evidence_150 与冻结资料袋）。"""
from __future__ import annotations

import hashlib
import json
import shutil
from datetime import datetime
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
EVIDENCE_150 = ROOT / "outputs" / "plan101" / "evidence_150"
FROZEN = ROOT / "outputs" / "wm_eval_partial_v5r2" / "frozen"
INPUTS = HERE / "inputs"


def sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def copy_file(src: Path, dst: Path) -> dict:
    dst.parent.mkdir(parents=True, exist_ok=True)
    shutil.copyfile(src, dst)
    return {
        "source": str(src.relative_to(ROOT)).replace("\\", "/"),
        "copy": str(dst.relative_to(HERE)).replace("\\", "/"),
        "bytes": dst.stat().st_size,
        "sha256": sha256(dst),
        "source_sha256": sha256(src),
    }


def main() -> None:
    if INPUTS.exists():
        shutil.rmtree(INPUTS)
    INPUTS.mkdir(parents=True, exist_ok=True)
    rows = []
    for task in ("PE02", "PE07"):
        for name in (
            "backend_turn1_report.md",
            "backend_turn1_snapshot.json",
            "backend_turn2_report.md",
            "backend_turn2_snapshot.json",
        ):
            rows.append(
                copy_file(
                    EVIDENCE_150 / task / name,
                    INPUTS / task / name,
                )
            )
        for doc in sorted((FROZEN / "dossier" / task).glob("*.md")):
            rows.append(
                copy_file(doc, INPUTS / "dossier" / task / doc.name)
            )
    # LangGraph 第一轮报告与快照取自冻结最终状态（不调用产品）
    lg_state = json.loads(
        (EVIDENCE_150 / "PE07" / "langgraph_turn1_final_state.json").read_text(
            encoding="utf-8"
        )
    )
    lg_report = INPUTS / "PE07" / "langgraph_turn1_report.md"
    lg_report.write_text(str(lg_state.get("report") or ""), encoding="utf-8")
    lg_snapshot = INPUTS / "PE07" / "langgraph_turn1_snapshot.json"
    lg_snapshot.write_text(
        json.dumps(lg_state.get("task_memory") or {}, ensure_ascii=False, indent=1),
        encoding="utf-8",
    )
    rows.append(
        {
            "source": "outputs/plan101/evidence_150/PE07/langgraph_turn1_final_state.json",
            "copy": "inputs/PE07/langgraph_turn1_report.md",
            "bytes": lg_report.stat().st_size,
            "sha256": sha256(lg_report),
        }
    )
    rows.append(
        {
            "source": "outputs/plan101/evidence_150/PE07/langgraph_turn1_final_state.json",
            "copy": "inputs/PE07/langgraph_turn1_snapshot.json",
            "bytes": lg_snapshot.stat().st_size,
            "sha256": sha256(lg_snapshot),
        }
    )
    frozen_tasks = json.loads((FROZEN / "tasks.json").read_text(encoding="utf-8"))
    selected = {
        "meta": frozen_tasks.get("meta", {}),
        "tasks": [
            item
            for item in frozen_tasks.get("tasks", [])
            if item.get("task_id") in {"PE02", "PE07"}
        ],
    }
    tasks_copy = INPUTS / "frozen_tasks.json"
    tasks_copy.write_text(
        json.dumps(selected, ensure_ascii=False, indent=1), encoding="utf-8"
    )
    rows.append(
        {
            "source": "outputs/wm_eval_partial_v5r2/frozen/tasks.json",
            "copy": "inputs/frozen_tasks.json",
            "bytes": tasks_copy.stat().st_size,
            "sha256": sha256(tasks_copy),
        }
    )
    # 计划 101 中保存的固定查询与任务记忆（只作元数据）
    for src_name, dst_name in (
        ("expectations.json", "inputs/plan101_expectations.json"),
        ("baseline_metrics.json", "inputs/plan101_baseline_metrics.json"),
    ):
        rows.append(
            copy_file(EVIDENCE_150 / src_name, INPUTS / dst_name)
        )
    manifest = {
        "prepared_at": datetime.now().isoformat(timespec="seconds"),
        "source_evidence_150": "outputs/plan101/evidence_150",
        "frozen_dir": "outputs/wm_eval_partial_v5r2/frozen",
        "files": rows,
    }
    (HERE / "frozen_inputs.json").write_text(
        json.dumps(manifest, ensure_ascii=False, indent=1), encoding="utf-8"
    )
    print(json.dumps({"files": len(rows), "inputs": str(INPUTS)}, ensure_ascii=False))


if __name__ == "__main__":
    main()
