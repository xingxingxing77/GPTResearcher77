# -*- coding: utf-8 -*-
"""Recompute MANIFEST.json after the process exits.

Shell redirection files (run_stdout.txt) are still growing while the runner writes
its summary, so the in-process manifest can record a stale size. This script is the
last step of an evidence directory: it rewrites MANIFEST.json from the final files
and writes manifest_check.json with a self-verification result.
"""
from __future__ import annotations

import hashlib
import json
from datetime import datetime, timezone
from pathlib import Path

OUT = Path(__file__).resolve().parent


def sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def main() -> int:
    files = []
    for path in sorted(OUT.rglob("*")):
        if not path.is_file():
            continue
        if "__pycache__" in path.parts or path.name in {"MANIFEST.json", "manifest_check.json"}:
            continue
        files.append(
            {
                "path": str(path.relative_to(OUT.parents[2])).replace("\\", "/"),
                "bytes": path.stat().st_size,
                "sha256": sha256(path),
            }
        )
    payload = {
        "generated_utc": datetime.now(timezone.utc).isoformat(),
        "file_count": len(files),
        "files": files,
    }
    (OUT / "MANIFEST.json").write_text(
        json.dumps(payload, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
        newline="\n",
    )
    bad = []
    for row in files:
        path = OUT.parents[2] / row["path"]
        if sha256(path) != row["sha256"] or path.stat().st_size != row["bytes"]:
            bad.append(row["path"])
    check = {
        "generated_utc": datetime.now(timezone.utc).isoformat(),
        "file_count": len(files),
        "verified": not bad,
        "mismatch": bad,
    }
    (OUT / "manifest_check.json").write_text(
        json.dumps(check, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
        newline="\n",
    )
    print(json.dumps(check, ensure_ascii=False))
    return 0 if not bad else 1


if __name__ == "__main__":
    raise SystemExit(main())
