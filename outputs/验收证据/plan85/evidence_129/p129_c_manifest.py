"""plan85 附1 探针：生成 MANIFEST.json（路径、字节、SHA-256）。"""
from __future__ import annotations

import hashlib
import json
from pathlib import Path

HERE = Path(__file__).resolve().parent


def main() -> int:
    files = []
    for path in sorted(HERE.rglob("*")):
        if not path.is_file():
            continue
        if path.name == "MANIFEST.json":
            continue
        data = path.read_bytes()
        files.append(
            {
                "path": str(path.relative_to(HERE)).replace("\\", "/"),
                "bytes": len(data),
                "sha256": hashlib.sha256(data).hexdigest(),
            }
        )
    manifest = {"root": "outputs/plan85/evidence_129", "file_count": len(files), "files": files}
    (HERE / "MANIFEST.json").write_text(json.dumps(manifest, ensure_ascii=False, indent=1), encoding="utf-8")
    print(f"files={len(files)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
