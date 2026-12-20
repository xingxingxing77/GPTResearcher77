# -*- coding: utf-8 -*-
"""plan/105：生成 evidence_155/MANIFEST.json（排除 work/ 与缓存）。"""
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
    manifest = {"evidence_dir": "outputs/plan105/evidence_155", "note": "计划 105 短期对话记忆轻量实现（新会话卷 2 遍＋基线卷回归，机器判分）", "files": rows}
    (HERE / "MANIFEST.json").write_text(json.dumps(manifest, ensure_ascii=False, indent=1), encoding="utf-8")
    print(json.dumps({"files": len(rows)}, ensure_ascii=False))


if __name__ == "__main__":
    main()
