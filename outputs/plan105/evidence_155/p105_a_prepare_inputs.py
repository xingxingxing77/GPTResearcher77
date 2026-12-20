# -*- coding: utf-8 -*-
"""plan/105：核对 inputs/ 与计划 104 冻结输入一致并记录指纹（不重新改写 inputs）。"""
from __future__ import annotations

import hashlib
import json
from datetime import datetime
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
SOURCE = ROOT / "outputs" / "plan104" / "evidence_154" / "inputs"
INPUTS = HERE / "inputs"


def sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def main() -> int:
    rows = []
    src_files = sorted(p for p in SOURCE.rglob("*") if p.is_file())
    for src in src_files:
        rel = src.relative_to(SOURCE)
        dst = INPUTS / rel
        rows.append(
            {
                "source": str(src.relative_to(ROOT)).replace("\\", "/"),
                "copy": str(dst.relative_to(HERE)).replace("\\", "/"),
                "exists": dst.is_file(),
                "bytes": dst.stat().st_size if dst.is_file() else None,
                "sha256": sha256(dst) if dst.is_file() else None,
                "source_sha256": sha256(src),
            }
        )
    extra = [str(p.relative_to(INPUTS)).replace("\\", "/") for p in sorted(INPUTS.rglob("*")) if p.is_file() and not (SOURCE / p.relative_to(INPUTS)).is_file()]
    match = all(r["exists"] and r["sha256"] == r["source_sha256"] for r in rows) and not extra
    manifest = {
        "prepared_at": datetime.now().isoformat(timespec="seconds"),
        "source": "outputs/plan104/evidence_154/inputs",
        "files": rows,
        "extra_files": extra,
        "all_sha_match": match,
    }
    (HERE / "frozen_inputs.json").write_text(json.dumps(manifest, ensure_ascii=False, indent=1), encoding="utf-8")
    print(json.dumps({"files": len(rows), "all_sha_match": match, "extra": len(extra)}, ensure_ascii=False))
    return 0 if match else 1


if __name__ == "__main__":
    raise SystemExit(main())
