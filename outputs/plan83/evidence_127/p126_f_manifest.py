# -*- coding: utf-8 -*-
"""plan/83 证据清单：每个文件的路径、字节、指纹。"""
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
        "evidence": "outputs/plan83/evidence_127",
        "plan": "plan/83（对号固定与 GLM 旧卷基线重采，进行中）",
        "written_at": time.strftime("%Y-%m-%dT%H:%M:%S"),
        "head_at_write": head,
        "result": "对号固定完成；GLM 旧卷基线：计划覆盖 36/36，零报错/空报告/备用做法/丢弃，60 次调用全 glm-5.3-flash；花费 5.3651 美元（含两题超时补跑）。",
        "file_count": len(files),
        "files": files,
    }
    (HERE / "MANIFEST.json").write_text(json.dumps(manifest, ensure_ascii=False, indent=1), encoding="utf-8")
    print(json.dumps({"files": len(files), "bytes": sum(f["bytes"] for f in files), "head": head}, ensure_ascii=False))

if __name__ == "__main__":
    main()
