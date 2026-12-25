# -*- coding: utf-8 -*-
"""plan/60：多轮追问题批跑器（MT001–MT003 × 3 轮 × 2 遍）。

并行约束：
- 不同单元（不同 base_task）可并行；同一单元的 3 轮必须顺序执行（共享注入状态）。
- 每轮日志带 run_id，运行器按 run_id 过滤服务日志，避免并发串扰。

用法（资料袋服务已在 8766 运行，且加载 wm_eval_long/frozen 与 wm_eval/frozen 两卷）：
    .venv/Scripts/python.exe p131_b_multiturn_batch.py --pass 1 [--parallel 3]
"""
from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

ROOT = Path(__file__).resolve().parents[5]
PY = ROOT / ".venv" / "Scripts" / "python.exe"
RUNNER = ROOT / "outputs" / "评测资产" / "长期情景记忆" / "v4" / "scripts" / "p130_c_wm_runner.py"
CONFIG = ROOT / "outputs" / "评测资产" / "工作记忆" / "长任务卷" / "multiturn.json"
BASE_FROZEN = ROOT / "outputs" / "评测资产" / "工作记忆" / "标准卷" / "frozen"
WORK = ROOT / "outputs" / "评测资产" / "工作记忆" / "长任务卷" / "work" / "p2m"
SERVER = "http://127.0.0.1:8766"
UNIT_TIMEOUT_SEC = 1800

_PRINT_LOCK = threading.Lock()


def run_base(out_root: str) -> Path:
    return WORK if out_root == "p2m" else WORK.parent / out_root


def healthz() -> None:
    import httpx

    resp = httpx.get(SERVER + "/healthz", timeout=5)
    resp.raise_for_status()
    print("[mt-batch] dossier server ok", flush=True)


def run_unit(
    unit: dict, pass_no: int, env: dict, working_memory: bool = False, out_root: str = "p2m"
) -> list[dict]:
    base = run_base(out_root)
    rows = []
    for turn in unit["turns"]:
        tag = f"{unit['unit']}_t{turn['turn']}_p{pass_no}"
        log_path = base / f"log_{tag}.log"
        started = time.time()
        with log_path.open("wb") as fh:
            proc = subprocess.run(
                [
                    str(PY),
                    str(RUNNER),
                    "--task",
                    unit["base_task"],
                    "--scenario",
                    "smoke",
                    "--query",
                    turn["query"],
                    "--exclude-docs",
                    ",".join(turn["exclude_docs"]),
                    "--phase",
                    f"t{turn['turn']}",
                    "--frozen",
                    str(BASE_FROZEN),
                    "--tag",
                    tag,
                    "--out-root",
                    out_root,
                    "--work-root",
                    str(ROOT / "outputs" / "评测资产" / "工作记忆" / "长任务卷" / "work"),
                    "--pass",
                    str(pass_no),
                ]
                + (["--working-memory"] if working_memory else []),
                cwd=str(ROOT),
                env=env,
                stdout=fh,
                stderr=subprocess.STDOUT,
                timeout=UNIT_TIMEOUT_SEC,
            )
        wall = round(time.time() - started, 1)
        meta_path = base / tag / "meta.json"
        meta = json.loads(meta_path.read_text(encoding="utf-8")) if meta_path.exists() else {}
        row = {
            "unit": unit["unit"],
            "turn": turn["turn"],
            "tag": tag,
            "base_task": unit["base_task"],
            "exclude_docs": turn["exclude_docs"],
            "target_facts": turn["target_facts"],
            "exit": proc.returncode,
            "wall_sec": wall,
            "error": meta.get("error", ""),
            "report_chars": meta.get("report_chars", 0),
            "plan_n": len(meta.get("plan", [])),
            "cost_usd": meta.get("cost_usd"),
        }
        rows.append(row)
        with _PRINT_LOCK:
            print(json.dumps(row, ensure_ascii=False), flush=True)
    return rows


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--pass", dest="pass_no", type=int, choices=[1, 2], required=True)
    parser.add_argument("--only", default=None, help="逗号分隔单元（如 MT001）")
    parser.add_argument("--parallel", type=int, default=3, help="并行单元数（默认 3）")
    parser.add_argument("--working-memory", action="store_true", help="plan/61 P0 打开账本")
    parser.add_argument("--out-root", default="p2m", help="产物子目录（默认 p2m）")
    args = parser.parse_args()

    healthz()
    base = run_base(args.out_root)
    base.mkdir(parents=True, exist_ok=True)
    config = json.loads(CONFIG.read_text(encoding="utf-8"))
    units = config["tasks"]
    if args.only:
        wanted = {x.strip() for x in args.only.split(",") if x.strip()}
        units = [u for u in units if u["unit"] in wanted]
        assert units, "未匹配到单元"

    env = dict(os.environ)
    env["NO_PROXY"] = "localhost,127.0.0.1,::1"
    for key in list(env):
        if "PROXY" in key.upper() and key.upper() != "NO_PROXY":
            env.pop(key, None)

    workers = max(1, min(args.parallel, len(units)))
    rows_by_unit: dict[str, list[dict]] = {}
    with ThreadPoolExecutor(max_workers=workers) as pool:
        futures = {
            pool.submit(
                run_unit, unit, args.pass_no, env, args.working_memory, args.out_root
            ): unit["unit"]
            for unit in units
        }
        for future, unit_name in futures.items():
            rows_by_unit[unit_name] = future.result()

    rows = [row for unit in units for row in rows_by_unit[unit["unit"]]]
    summary = base / f"batch_pass{args.pass_no}.json"
    summary.write_text(json.dumps(rows, ensure_ascii=False, indent=1), encoding="utf-8")
    failures = [r["tag"] for r in rows if r["exit"] != 0 or r["error"]]
    print(f"[mt-batch] done pass{args.pass_no}: {len(rows) - len(failures)}/{len(rows)} 正常 (parallel={workers})")
    if failures:
        print("[mt-batch] 异常:", ", ".join(failures))
    sys.exit(0 if not failures else 2)


if __name__ == "__main__":
    main()
