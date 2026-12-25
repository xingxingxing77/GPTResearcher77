# -*- coding: utf-8 -*-
"""plan/39：本地 Qdrant 全部集合迁移到云端集群（开发工作副本）。

- 凭据从用户桌面 API Key.txt 读取（端点+JWT 密钥），只在本进程使用，不打印；
- 本地只读（scroll 带向量），云端按原 vectors 配置建集合后分批 upsert；
- 校验：逐集合点数对账；expanded2/expanded3 逐点比对（点 ID+载荷 11 字段+
  向量逐维，容差 1e-6）；其余集合抽 3 点核对；
- 本地数据全程不动。回滚=.env 切回本机 + docker start gptr-qdrant。
"""
import io
import json
import math
import re
import sys
from pathlib import Path

sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding="utf-8", line_buffering=True)
ROOT = Path(r"E:\GPT Researcher")

import httpx

LOCAL = "http://127.0.0.1:6333"
OUT = ROOT / "outputs/评测资产/长期情景记忆/v4/frozen/work/qdrant_cloud_migration_report.json"
CRED_FILE = Path(r"C:\Users\LUBIYUE\Desktop\API Key.txt")
PAYLOAD_FIELDS = ("memory_id", "run_id", "query", "summary", "source_urls", "scope",
                  "embedding_model", "embedding_dim", "status", "created_at",
                  "summary_hash", "use_count", "last_used_at", "format_version",
                  "document_length", "lexical_profile_id", "term_frequencies")

# ---- 读取云端凭据（不回显） ----
cred_text = CRED_FILE.read_text(encoding="utf-8", errors="replace")
m_url = re.search(r"(https://[a-z0-9\-\.]+\.aws\.cloud\.qdrant\.io)", cred_text)
m_key = re.search(r"(eyJ[A-Za-z0-9_\-]+\.[A-Za-z0-9_\-]+\.[A-Za-z0-9_\-]+)", cred_text)
assert m_url and m_key, "桌面凭据文件里没找到端点或 JWT 密钥"
CLOUD = m_url.group(1).rstrip("/")
CLOUD_KEY = m_key.group(1)

lc = httpx.Client(trust_env=False, timeout=60)            # local
cc = httpx.Client(trust_env=False, timeout=120,           # cloud
                  headers={"api-key": CLOUD_KEY})


def jget(client, path):
    r = client.get(path)
    r.raise_for_status()
    return r.json()


def scroll_all(client, coll, with_vector):
    points, offset = [], None
    while True:
        body = {"limit": 100, "with_payload": True, "with_vector": with_vector}
        if offset is not None:
            body["offset"] = offset
        r = client.post(f"{path_base(client)}/collections/{coll}/points/scroll",
                        json=body)
        r.raise_for_status()
        res = r.json()["result"]
        points.extend(res["points"])
        offset = res.get("next_page_offset")
        if offset is None:
            return points


def path_base(client):
    return LOCAL if client is lc else CLOUD


def vec_close(a, b, tol=1e-6):
    if len(a) != len(b):
        return False
    return all(math.isclose(float(x), float(y), rel_tol=0.0, abs_tol=tol)
               for x, y in zip(a, b))


def main():
    # 0. 云端连通
    cloud_cols = jget(cc, f"{CLOUD}/collections")["result"]["collections"]
    assert not cloud_cols, f"云端集群非空（{[c['name'] for c in cloud_cols]}），先确认再迁"
    print("云端连通 OK，集群为空", flush=True)

    local_cols = [c["name"] for c in jget(lc, f"{LOCAL}/collections")["result"]["collections"]]
    print(f"本地集合 {len(local_cols)} 个", flush=True)

    report = {"cloud": CLOUD, "collections": [], "all_ok": True}
    for name in local_cols:
        cfg = jget(lc, f"{LOCAL}/collections/{name}")["result"]
        vec_cfg = cfg["config"]["params"]["vectors"]
        local_pts = scroll_all(lc, name, with_vector=True)
        # 云端建集合（原 vectors 配置）
        r = cc.put(f"{CLOUD}/collections/{name}", json={"vectors": vec_cfg})
        if r.status_code not in (200, 409):
            r.raise_for_status()
        # 分批写入
        for i in range(0, len(local_pts), 100):
            batch = [{"id": p["id"], "vector": p["vector"], "payload": p.get("payload") or {}}
                     for p in local_pts[i:i + 100]]
            rr = cc.put(f"{CLOUD}/collections/{name}/points",
                        json={"points": batch})
            rr.raise_for_status()
        cloud_pts = scroll_all(cc, name, with_vector=True)
        ok_count = len(cloud_pts) == len(local_pts)
        entry = {"name": name, "local_points": len(local_pts),
                 "cloud_points": len(cloud_pts), "count_ok": ok_count}
        # 校验
        cloud_by_id = {p["id"]: p for p in cloud_pts}
        deep = name in ("gptr_memory_eval_v4_expanded2", "gptr_memory_eval_v4_expanded3")
        sample = local_pts if deep else local_pts[:3]
        mism = []
        for p in sample:
            q = cloud_by_id.get(p["id"])
            if q is None:
                mism.append({"id": str(p["id"])[:8], "issue": "missing_on_cloud"})
                continue
            pl_src, pl_dst = p.get("payload") or {}, q.get("payload") or {}
            field_diffs = [f for f in PAYLOAD_FIELDS if pl_src.get(f) != pl_dst.get(f)]
            vec_ok = vec_close(p["vector"], q["vector"])
            if field_diffs or not vec_ok:
                mism.append({"id": str(p["id"])[:8],
                             "fields": field_diffs[:5], "vector_ok": vec_ok})
        entry["verify_mode"] = "full" if deep else "sample3"
        entry["mismatches"] = mism
        entry["ok"] = ok_count and not mism
        report["all_ok"] = report["all_ok"] and entry["ok"]
        report["collections"].append(entry)
        print(f"{name}: local={len(local_pts)} cloud={len(cloud_pts)} "
              f"verify={entry['verify_mode']} mismatches={len(mism)} "
              f"{'OK' if entry['ok'] else 'FAIL'}", flush=True)

    OUT.write_text(json.dumps(report, ensure_ascii=False, indent=1), encoding="utf-8")
    print("ALL_OK" if report["all_ok"] else "HAS_FAILURES", "| saved", OUT, flush=True)


main()
