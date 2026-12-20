# -*- coding: utf-8 -*-
"""plan/104：把固定材料（计划 102 冻结的报告/任务记忆快照/资料袋）只读复制到 evidence_154/inputs 并记指纹。"""
from __future__ import annotations

import hashlib
import json
import shutil
from datetime import datetime
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
SOURCE = ROOT / "outputs" / "plan102" / "evidence_152" / "inputs"
INPUTS = HERE / "inputs"


def sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def main() -> None:
    if INPUTS.exists():
        shutil.rmtree(INPUTS)
    INPUTS.mkdir(parents=True, exist_ok=True)
    rows = []
    for src in sorted(p for p in SOURCE.rglob("*") if p.is_file()):
        rel = src.relative_to(SOURCE)
        dst = INPUTS / rel
        dst.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(src, dst)
        rows.append(
            {
                "source": str(src.relative_to(ROOT)).replace("\\", "/"),
                "copy": str(dst.relative_to(HERE)).replace("\\", "/"),
                "bytes": dst.stat().st_size,
                "sha256": sha256(dst),
                "source_sha256": sha256(src),
            }
        )
    bad = [r for r in rows if r["sha256"] != r["source_sha256"]]
    manifest = {
        "prepared_at": datetime.now().isoformat(timespec="seconds"),
        "source": "outputs/plan102/evidence_152/inputs",
        "files": rows,
        "all_sha_match": not bad,
    }
    (HERE / "frozen_inputs.json").write_text(json.dumps(manifest, ensure_ascii=False, indent=1), encoding="utf-8")
    print(json.dumps({"files": len(rows), "all_sha_match": not bad}, ensure_ascii=False))
    if bad:
        raise SystemExit("sha mismatch")


if __name__ == "__main__":
    main()
