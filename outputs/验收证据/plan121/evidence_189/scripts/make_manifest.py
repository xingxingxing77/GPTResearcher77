#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""为一个证据目录生成 MANIFEST.json（路径、字节数、SHA-256），跳过 MANIFEST 本身。"""
import hashlib, json, sys
from pathlib import Path

root = Path(sys.argv[1]).resolve()
entries = []
for p in sorted(root.rglob("*")):
    if not p.is_file() or p.name == "MANIFEST.json":
        continue
    data = p.read_bytes()
    entries.append({"path": p.relative_to(root).as_posix(), "bytes": len(data),
                    "sha256": hashlib.sha256(data).hexdigest()})
out = root / "MANIFEST.json"
out.write_text(json.dumps({"root": root.name, "files": entries, "count": len(entries)},
                          ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
print(f"manifest entries={len(entries)} -> {out}")
