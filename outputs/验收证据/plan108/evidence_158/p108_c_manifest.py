# -*- coding: utf-8 -*-
"""plan/108 任务 7：为证据目录生成 MANIFEST.json（路径、字节、SHA256）。"""
from __future__ import annotations

import hashlib
import json
from datetime import datetime
from pathlib import Path

HERE = Path(__file__).resolve().parent


def main() -> int:
    files = []
    for path in sorted(HERE.rglob("*")):
        if not path.is_file():
            continue
        if "__pycache__" in path.parts or path.name == "MANIFEST.json":
            continue
        rel = path.relative_to(HERE).as_posix()
        data = path.read_bytes()
        files.append(
            {
                "path": rel,
                "bytes": len(data),
                "sha256": hashlib.sha256(data).hexdigest(),
            }
        )
    manifest = {
        "prepared_at": datetime.now().isoformat(timespec="seconds"),
        "files": files,
    }
    (HERE / "MANIFEST.json").write_text(
        json.dumps(manifest, ensure_ascii=False, indent=1), encoding="utf-8"
    )
    print(f"manifest files: {len(files)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
