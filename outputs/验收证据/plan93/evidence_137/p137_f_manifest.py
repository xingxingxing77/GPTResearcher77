# -*- coding: utf-8 -*-
"""plan/93：生成证据目录 MANIFEST.json，并记录第 1 次验收目录的指纹（确认未改动）。"""
from __future__ import annotations

import hashlib
import json
from pathlib import Path

HERE = Path(__file__).resolve().parent
OLD = HERE.parent / "evidence_136"


def body_hash(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def collect(root: Path) -> list[dict]:
    rows = []
    for path in sorted(root.rglob("*")):
        if not path.is_file():
            continue
        if "__pycache__" in path.parts:
            continue
        rel = path.relative_to(root).as_posix()
        rows.append(
            {
                "path": rel,
                "bytes": path.stat().st_size,
                "sha256": body_hash(path),
            }
        )
    return rows


def main() -> None:
    files = collect(HERE)
    manifest = {
        "evidence_dir": "outputs/plan93/evidence_137",
        "note": "阶段 22 第 2 次验收（修复 PE02 追问 C 空响应后整条流程重跑）",
        "files": files,
    }
    (HERE / "MANIFEST.json").write_text(
        json.dumps(manifest, ensure_ascii=False, indent=1), encoding="utf-8"
    )
    if OLD.is_dir():
        old_rows = collect(OLD)
        (HERE / "old_evidence_136_hashes.json").write_text(
            json.dumps(
                {
                    "note": "第 1 次验收目录只读未改动；记录当前指纹供核对",
                    "evidence_dir": "outputs/plan93/evidence_136",
                    "files": old_rows,
                },
                ensure_ascii=False,
                indent=1,
            ),
            encoding="utf-8",
        )
    print(json.dumps({"files": len(files), "old_files": len(old_rows) if OLD.is_dir() else 0}, ensure_ascii=False))


if __name__ == "__main__":
    main()
