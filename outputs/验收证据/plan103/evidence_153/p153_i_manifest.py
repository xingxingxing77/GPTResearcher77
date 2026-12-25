# -*- coding: utf-8 -*-
"""plan/103：生成 evidence_153/MANIFEST.json（排除临时 work/、构造替身运行日志与缓存）。"""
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
        "evidence_dir": "outputs/plan103/evidence_153",
        "note": "计划 103 工作记忆稳定性与退化边界验收（改动前/后答案、受控异常、盲评与复核）",
        "files": rows,
    }
    (HERE / "MANIFEST.json").write_text(
        json.dumps(manifest, ensure_ascii=False, indent=1), encoding="utf-8"
    )
    print(json.dumps({"files": len(rows)}, ensure_ascii=False))


if __name__ == "__main__":
    main()
