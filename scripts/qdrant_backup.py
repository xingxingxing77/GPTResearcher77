# -*- coding: utf-8 -*-
"""云端 Qdrant 全量备份 / 校验 / 恢复（防免费档闲置 7 天清空集合）。

用法（仓库 .venv Python）：
  python scripts/qdrant_backup.py backup            # 导出全部集合到 outputs/备份保活/qdrant_backup/<时间戳>/
  python scripts/qdrant_backup.py verify <目录>      # 对照云端核对备份是否完整（只读）
  python scripts/qdrant_backup.py restore <目录> --yes # 往当前 .env 指向的集群恢复（集群须为空或缺集合）

备份内容：每个集合的配置（向量参数）+ 全部点（id / vector / payload），
以及 manifest.json（集合名单、点数、逐点摘要 SHA256）。密钥只从 .env 读，不打印。
"""
import hashlib
import json
import os
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

import httpx
from dotenv import load_dotenv

load_dotenv(ROOT / ".env")
BASE_URL = (os.environ.get("MEMORY_QDRANT_URL") or "").rstrip("/")
API_KEY = os.environ.get("QDRANT_API_KEY") or None
BACKUP_ROOT = ROOT / "outputs" / "备份保活" / "qdrant_backup"
PAGE = 100


def client():
    if not BASE_URL:
        raise SystemExit("缺少 MEMORY_QDRANT_URL，检查 .env")
    headers = {"api-key": API_KEY} if API_KEY else {}
    return httpx.Client(base_url=BASE_URL, headers=headers, timeout=120, trust_env=False)


def list_collections(c: httpx.Client):
    r = c.get("/collections")
    r.raise_for_status()
    return [x["name"] for x in r.json()["result"]["collections"]]


def scroll_all(c: httpx.Client, coll: str):
    pts, offset = [], None
    while True:
        body = {"limit": PAGE, "with_payload": True, "with_vector": True}
        if offset is not None:
            body["offset"] = offset
        r = c.post(f"/collections/{coll}/points/scroll", json=body)
        r.raise_for_status()
        res = r.json()["result"]
        pts.extend(res["points"])
        offset = res.get("next_page_offset")
        if offset is None:
            return pts


def points_digest(points):
    h = hashlib.sha256()
    for p in sorted(points, key=lambda x: str(x["id"])):
        h.update(json.dumps(p, ensure_ascii=False, sort_keys=True).encode("utf-8"))
    return h.hexdigest()


def cmd_backup():
    c = client()
    stamp = time.strftime("%Y%m%d_%H%M%S")
    out = BACKUP_ROOT / stamp
    out.mkdir(parents=True, exist_ok=False)
    manifest = {
        "created_at": time.strftime("%Y-%m-%d %H:%M:%S"),
        "source": BASE_URL,
        "collections": [],
    }
    for name in list_collections(c):
        cfg = c.get(f"/collections/{name}").json()["result"]["config"]
        pts = scroll_all(c, name)
        d = out / name
        d.mkdir(parents=True, exist_ok=True)
        (d / "config.json").write_text(
            json.dumps(cfg, ensure_ascii=False, indent=1), encoding="utf-8")
        (d / "points.json").write_text(
            json.dumps(pts, ensure_ascii=False), encoding="utf-8")
        manifest["collections"].append({
            "name": name,
            "points": len(pts),
            "sha256": points_digest(pts),
            "vectors": cfg.get("params", {}).get("vectors"),
        })
        print(f"{name}: {len(pts)} points", flush=True)
    (out / "manifest.json").write_text(
        json.dumps(manifest, ensure_ascii=False, indent=1), encoding="utf-8")
    print(f"OK -> {out}", flush=True)


def cmd_verify(bdir: Path):
    c = client()
    manifest = json.loads((bdir / "manifest.json").read_text(encoding="utf-8"))
    ok = True
    for entry in manifest["collections"]:
        name = entry["name"]
        pts = json.loads((bdir / name / "points.json").read_text(encoding="utf-8"))
        digest_ok = points_digest(pts) == entry["sha256"]
        if name not in list_collections(c):
            print(f"{name}: MISSING on cloud (backup has {len(pts)})", flush=True)
            ok = False
            continue
        cloud_pts = scroll_all(c, name)
        same = (len(cloud_pts) == len(pts)) and points_digest(cloud_pts) == entry["sha256"]
        print(f"{name}: backup={len(pts)} cloud={len(cloud_pts)} "
              f"digest={'OK' if digest_ok else 'BAD'} {'OK' if same else 'DIFF'}", flush=True)
        ok = ok and same
    print("VERIFY_OK" if ok else "VERIFY_DIFF", flush=True)
    raise SystemExit(0 if ok else 1)


def cmd_restore(bdir: Path):
    c = client()
    manifest = json.loads((bdir / "manifest.json").read_text(encoding="utf-8"))
    existing = set(list_collections(c))
    for entry in manifest["collections"]:
        name = entry["name"]
        cfg = json.loads((bdir / name / "config.json").read_text(encoding="utf-8"))
        pts = json.loads((bdir / name / "points.json").read_text(encoding="utf-8"))
        if name in existing:
            cur = c.get(f"/collections/{name}").json()["result"].get("points_count", 0)
            if cur == len(pts) or cur > 0:
                print(f"{name}: EXISTS ({cur} points), skip", flush=True)
                continue
        vectors = cfg.get("params", {}).get("vectors")
        r = c.put(f"/collections/{name}", json={"vectors": vectors})
        if r.status_code not in (200, 409):
            r.raise_for_status()
        for i in range(0, len(pts), 100):
            batch = [{"id": p["id"], "vector": p["vector"], "payload": p.get("payload") or {}}
                     for p in pts[i:i + 100]]
            rr = c.put(f"/collections/{name}/points", json={"points": batch})
            rr.raise_for_status()
        got = scroll_all(c, name)
        same = len(got) == len(pts) and points_digest(got) == entry["sha256"]
        print(f"{name}: restored={len(got)}/{len(pts)} {'OK' if same else 'MISMATCH'}", flush=True)


def main():
    if len(sys.argv) < 2:
        raise SystemExit("用法: backup | verify <dir> | restore <dir> --yes")
    cmd = sys.argv[1]
    if cmd == "backup":
        cmd_backup()
    elif cmd == "verify":
        cmd_verify(Path(sys.argv[2]))
    elif cmd == "restore":
        if "--yes" not in sys.argv:
            raise SystemExit("恢复会写云端，必须加 --yes 明确确认")
        cmd_restore(Path(sys.argv[2]))
    else:
        raise SystemExit(f"未知命令: {cmd}")


if __name__ == "__main__":
    main()
