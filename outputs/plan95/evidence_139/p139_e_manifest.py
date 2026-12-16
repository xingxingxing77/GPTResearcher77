# -*- coding: utf-8 -*-
"""plan/95：生成证据目录 MANIFEST.json（排除历史失败留档 attempts/ 之外的缓存）。"""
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
        rows.append(
            {
                "path": path.relative_to(HERE).as_posix(),
                "bytes": path.stat().st_size,
                "sha256": hashlib.sha256(path.read_bytes()).hexdigest(),
            }
        )
    (HERE / "MANIFEST.json").write_text(
        json.dumps({"evidence_dir": "outputs/plan95/evidence_139", "files": rows}, ensure_ascii=False, indent=1),
        encoding="utf-8",
    )
    print(json.dumps({"files": len(rows)}, ensure_ascii=False))


if __name__ == "__main__":
    main()
