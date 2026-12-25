# -*- coding: utf-8 -*-
"""plan/104：生成 evidence_154/MANIFEST.json（排除 work/ 与缓存）。"""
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
    manifest = {"evidence_dir": "outputs/plan104/evidence_154", "note": "计划 104 短期对话记忆现状基线（16 会话×2 遍，机器判分）", "files": rows}
    (HERE / "MANIFEST.json").write_text(json.dumps(manifest, ensure_ascii=False, indent=1), encoding="utf-8")
    print(json.dumps({"files": len(rows)}, ensure_ascii=False))


if __name__ == "__main__":
    main()
