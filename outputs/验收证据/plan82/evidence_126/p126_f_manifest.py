# -*- coding: utf-8 -*-
"""plan/82 证据清单：每个文件的路径、字节、指纹。"""
from __future__ import annotations
import hashlib, json, subprocess, time
from pathlib import Path
ROOT = Path(__file__).resolve().parents[3]
HERE = Path(__file__).resolve().parent

def sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()

def main() -> None:
    head = subprocess.run(["git", "-C", str(ROOT), "rev-parse", "HEAD"], capture_output=True, text=True, check=True).stdout.strip()
    files = []
    for path in sorted(HERE.rglob("*")):
        if not path.is_file() or path.name == "MANIFEST.json":
            continue
        files.append({"path": str(path.relative_to(HERE)).replace("\\", "/"), "bytes": path.stat().st_size, "sha256": sha(path)})
    manifest = {
        "evidence": "outputs/plan82/evidence_126",
        "plan": "plan/82（第二版，执行后未采纳）",
        "written_at": time.strftime("%Y-%m-%dT%H:%M:%S"),
        "head_at_write": head,
        "result": "主判据不过（旧卷计划覆盖 30/36 < 31），计划 82 产品改动已回滚（dd5fcd2）；计划 81 保留。",
        "file_count": len(files),
        "files": files,
    }
    (HERE / "MANIFEST.json").write_text(json.dumps(manifest, ensure_ascii=False, indent=1), encoding="utf-8")
    print(json.dumps({"files": len(files), "bytes": sum(f["bytes"] for f in files), "head": head}, ensure_ascii=False))

if __name__ == "__main__":
    main()
