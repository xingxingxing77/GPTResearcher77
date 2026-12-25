# -*- coding: utf-8 -*-
"""plan/101：生成证据目录 MANIFEST.json。"""
from __future__ import annotations

import hashlib
import json
from pathlib import Path

HERE = Path(__file__).resolve().parent


def main() -> None:
    rows = []
    for path in sorted(HERE.rglob("*")):
        relative = path.relative_to(HERE)
        if not path.is_file() or "__pycache__" in path.parts:
            continue
        if "work" in relative.parts:
            continue
        if path.name == "MANIFEST.json":
            continue
        rows.append(
            {
                "path": relative.as_posix(),
                "bytes": path.stat().st_size,
                "sha256": hashlib.sha256(path.read_bytes()).hexdigest(),
            }
        )
    manifest = {
        "evidence_dir": "outputs/plan101/evidence_150",
        "note": "计划 101 多智能体事实核查循环收敛修复验收证据",
        "files": rows,
    }
    (HERE / "MANIFEST.json").write_text(
        json.dumps(manifest, ensure_ascii=False, indent=1), encoding="utf-8"
    )
    print(json.dumps({"files": len(rows)}, ensure_ascii=False))


if __name__ == "__main__":
    main()
