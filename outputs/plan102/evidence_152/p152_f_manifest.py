# -*- coding: utf-8 -*-
"""plan/102：生成 evidence_152/MANIFEST.json（排除临时 work/ 与缓存）。"""
from __future__ import annotations

import hashlib
import json
from pathlib import Path

HERE = Path(__file__).resolve().parent


def main() -> None:
    rows = []
    for path in sorted(HERE.rglob("*")):
        if not path.is_file():
            continue
        rel = path.relative_to(HERE)
        if "work" in rel.parts or "__pycache__" in rel.parts or path.name == "MANIFEST.json":
            continue
        rows.append(
            {
                "path": rel.as_posix(),
                "bytes": path.stat().st_size,
                "sha256": hashlib.sha256(path.read_bytes()).hexdigest(),
            }
        )
    manifest = {
        "evidence_dir": "outputs/plan102/evidence_152",
        "note": "计划 102 工作记忆效果对照验收（开/关配对：追问 28 答案、复用 4 报告、通道 4 答案、隔离 2 次、双盲评）",
        "files": rows,
    }
    (HERE / "MANIFEST.json").write_text(
        json.dumps(manifest, ensure_ascii=False, indent=1), encoding="utf-8"
    )
    print(json.dumps({"files": len(rows)}, ensure_ascii=False))


if __name__ == "__main__":
    main()
