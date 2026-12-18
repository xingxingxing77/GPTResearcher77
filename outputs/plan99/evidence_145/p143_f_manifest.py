# -*- coding: utf-8 -*-
"""plan/99：生成证据目录 MANIFEST.json。"""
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
        if relative.parts[0] == "work":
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
        "evidence_dir": "outputs/plan99/evidence_145",
        "note": "计划 99 多智能体研究通道接入工作记忆验收证据",
        "files": rows,
    }
    (HERE / "MANIFEST.json").write_text(
        json.dumps(manifest, ensure_ascii=False, indent=1), encoding="utf-8"
    )
    print(json.dumps({"files": len(rows)}, ensure_ascii=False))


if __name__ == "__main__":
    main()
