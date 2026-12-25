"""plan/69 第 2 步核对 3：检索预检（可解性）。

自起资料袋服务（p130_b，端口 8767，加载草稿目录），对每条事实用其 probe_query
检索一次；返回的前 3 篇里必须包含该事实所在的资料。不过的题退回重造，不存档。
本地 BM25，不花钱、不调模型。
"""

from __future__ import annotations

import json
import subprocess
import sys
import time
from pathlib import Path
from urllib.parse import quote, urlencode

import httpx

ROOT = Path(__file__).resolve().parents[5]
sys.path.insert(0, str(ROOT / "outputs" / "评测资产" / "长期情景记忆" / "v4" / "scripts"))
DRAFT = ROOT / "outputs/评测资产/工作记忆/形状卷/v3/draft"
OUT = ROOT / "outputs/验收证据/plan69/check_probe_v3.json"
PORT = 8767
ENV = {"NO_PROXY": "localhost,127.0.0.1,::1"}


def wait_healthz(client: httpx.Client, deadline_s: float = 20.0) -> None:
    end = time.monotonic() + deadline_s
    while time.monotonic() < end:
        try:
            if client.get(f"http://127.0.0.1:{PORT}/healthz", timeout=2).status_code == 200:
                return
        except Exception:
            time.sleep(0.4)
    raise RuntimeError("dossier server healthz 超时")


def main() -> int:
    global DRAFT, OUT, PORT
    import argparse
    ap = argparse.ArgumentParser()
    ap.add_argument("--base", default=str(ROOT / "outputs/评测资产/工作记忆/形状卷/v3"),
                    help="卷根目录（含 draft/），默认 v3")
    ap.add_argument("--out", default=str(OUT))
    ap.add_argument("--port", type=int, default=PORT)
    args = ap.parse_args()
    DRAFT, OUT, PORT = Path(args.base) / "draft", Path(args.out), args.port
    problems: list[str] = []
    detail = []
    proc = subprocess.Popen(
        [str(ROOT / ".venv/Scripts/python.exe"), str(ROOT / "outputs/评测资产/长期情景记忆/v4/scripts/p130_b_wm_dossier_server.py"),
         "--port", str(PORT), "--frozen-dir", str(DRAFT)],
        cwd=str(ROOT), env={**__import__("os").environ, **ENV},
        stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    try:
        with httpx.Client(timeout=10) as client:
            wait_healthz(client)
            tasks = json.loads((DRAFT / "tasks.json").read_text(encoding="utf-8"))["tasks"]
            for t in tasks:
                tid = t["task_id"]
                for f in t.get("facts", []):
                    q = f.get("probe_query", "")
                    resp = client.get(
                        f"http://127.0.0.1:{PORT}/search?" +
                        urlencode({"task": tid, "query": q, "stage": "subquery", "role": "planned", "sq": "probe"}),
                    )
                    if resp.status_code != 200:
                        problems.append(f"{tid}/{f['id']}: search HTTP {resp.status_code}")
                        detail.append({"task": tid, "fact": f["id"], "ok": False, "why": f"HTTP {resp.status_code}"})
                        continue
                    doc_ids = [u.rsplit("/", 1)[-1] for u in
                               (r.get("url", "") for r in resp.json())]
                    ok = f.get("doc", "") in doc_ids[:3]
                    if not ok:
                        problems.append(f"{tid}/{f['id']}: probe 前 3 篇 {doc_ids} 不含 {f.get('doc')}")
                    detail.append({"task": tid, "fact": f["id"], "probe": q[:40],
                                   "top3": doc_ids, "need": f.get("doc"), "ok": ok})
    finally:
        proc.terminate()
        try:
            proc.wait(timeout=10)
        except Exception:
            proc.kill()
    result = {"pass": not problems, "probes": len(detail), "problems": problems[:40], "detail": detail}
    OUT.write_text(json.dumps(result, ensure_ascii=False, indent=1), encoding="utf-8")
    print(json.dumps({"pass": result["pass"], "probes": len(detail), "fail": len(problems)}, ensure_ascii=False))
    for p in problems[:20]:
        print(" -", p)
    return 0 if not problems else 1


if __name__ == "__main__":
    sys.exit(main())
