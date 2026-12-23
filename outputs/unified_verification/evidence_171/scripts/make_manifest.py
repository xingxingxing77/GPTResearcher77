# -*- coding: utf-8 -*-
"""为证据目录生成 MANIFEST.json（排除 __pycache__ 与 MANIFEST 自身）。"""
from __future__ import annotations

import hashlib
import json
import sys
from datetime import datetime
from pathlib import Path


def main() -> int:
    if len(sys.argv) < 2:
        print("usage: make_manifest.py <evidence_dir>")
        return 2
    base = Path(sys.argv[1]).resolve()
    files = []
    for path in sorted(base.rglob("*")):
        if not path.is_file() or "__pycache__" in path.parts or path.name == "MANIFEST.json":
            continue
        rel = str(path.relative_to(base)).replace(chr(92), "/")
        files.append({
            "path": rel,
            "bytes": path.stat().st_size,
            "sha256": hashlib.sha256(path.read_bytes()).hexdigest(),
        })
    manifest = {
        "evidence_dir": str(base),
        "generated_at": datetime.now().isoformat(timespec="seconds"),
        "count": len(files),
        "files": files,
    }
    (base / "MANIFEST.json").write_text(json.dumps(manifest, ensure_ascii=False, indent=1), encoding="utf-8")
    print(json.dumps({"count": len(files), "manifest": str(base / "MANIFEST.json")}, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
