# -*- coding: utf-8 -*-
"""plan/100：生成证据目录 MANIFEST.json。"""
from __future__ import annotations

import hashlib
import json
from pathlib import Path

HERE = Path(__file__).resolve().parent


def main() -> None:
    rows = []
    for path in sorted(HERE.rglob("*")):
        if not path.is_file() or "__pycache__" in path.parts:
            continue
        if path.name == "MANIFEST.json":
            continue
        rows.append(
            {
                "path": path.relative_to(HERE).as_posix(),
                "bytes": path.stat().st_size,
                "sha256": hashlib.sha256(path.read_bytes()).hexdigest(),
            }
        )
    manifest = {
        "evidence_dir": "outputs/plan100/evidence_144",
        "note": "计划 100 跨轮复用上下文去重与来源选择验收证据",
        "files": rows,
    }
    (HERE / "MANIFEST.json").write_text(json.dumps(manifest, ensure_ascii=False, indent=1), encoding="utf-8")
    print(json.dumps({"files": len(rows)}, ensure_ascii=False))


if __name__ == "__main__":
    main()
