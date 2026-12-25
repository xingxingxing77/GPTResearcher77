# -*- coding: utf-8 -*-
"""生成 evidence_187 的 MANIFEST.json（跳过字节码与 MANIFEST 自身）。"""
from __future__ import annotations

import hashlib
import json
import time
from pathlib import Path

BASE = Path(__file__).resolve().parent


def main() -> int:
    files = []
    for p in sorted(BASE.rglob("*")):
        if not p.is_file():
            continue
        if "__pycache__" in p.parts or p.name == "MANIFEST.json":
            continue
        rel = p.relative_to(BASE).as_posix()
        files.append({
            "path": rel,
            "bytes": p.stat().st_size,
            "sha256": hashlib.sha256(p.read_bytes()).hexdigest(),
        })
    manifest = {
        "created_at": time.strftime("%Y-%m-%dT%H:%M:%S"),
        "dir": BASE.as_posix(),
        "files": files,
    }
    (BASE / "MANIFEST.json").write_text(
        json.dumps(manifest, ensure_ascii=False, indent=1), encoding="utf-8"
    )
    print("manifest files=", len(files))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
