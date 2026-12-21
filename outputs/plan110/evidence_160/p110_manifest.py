# -*- coding: utf-8 -*-
"""plan/110 任务 6：为证据目录生成 MANIFEST.json。"""
from __future__ import annotations

import hashlib
import json
from datetime import datetime
from pathlib import Path

HERE = Path(__file__).resolve().parent


def main() -> int:
    files = []
    for path in sorted(HERE.rglob("*")):
        if not path.is_file() or "__pycache__" in path.parts or path.name == "MANIFEST.json":
            continue
        data = path.read_bytes()
        files.append({
            "path": path.relative_to(HERE).as_posix(),
            "bytes": len(data),
            "sha256": hashlib.sha256(data).hexdigest(),
        })
    (HERE / "MANIFEST.json").write_text(
        json.dumps({"prepared_at": datetime.now().isoformat(timespec="seconds"), "files": files}, ensure_ascii=False, indent=1),
        encoding="utf-8",
    )
    print(f"manifest files: {len(files)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
