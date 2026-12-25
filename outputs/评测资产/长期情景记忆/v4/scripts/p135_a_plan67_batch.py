# -*- coding: utf-8 -*-
"""plan/67 Phase 1 pilot 批量运行器（可配置并发，默认 2 泳道）。

用法：
    .venv/Scripts/python.exe p135_a_plan67_batch.py --phase 1A
    .venv/Scripts/python.exe p135_a_plan67_batch.py --phase 1B
    .venv/Scripts/python.exe p135_a_plan67_batch.py --phase 69A
    .venv/Scripts/python.exe p135_a_plan67_batch.py --phase 69B --budget-cap 5

每个单元由独立子进程执行 p130_c；工作记忆账本开启、长期记忆关闭；
1A/1B 的 on/off 仅切换 WORKING_MEMORY_PLAN_COVERAGE；
69A（plan/69 验收，形状卷 v3，SV301–SV312，单元名 P69A_<题号>_on/off）
    两组都开着计划覆盖，on/off 仅切换 WORKING_MEMORY_ANSWER_COVERAGE；
69B（plan/69 §3.6 信息量加跑：开启组第 2 遍，单元名 P69B_<题号>_on，输出 p69a_pass2）
    只跑开启组，配置与 69A 的开启单元相同。
产物：<work-root>/<out-root>/<tag>/{report.md, meta.json, server_slice.jsonl}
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
SERVER = "http://127.0.0.1:8766"

PHASES = {
    "1A": {
        "frozen": ROOT / "outputs" / "评测资产" / "工作记忆" / "形状卷" / "v2" / "frozen",
        "work_root": ROOT / "outputs" / "评测资产" / "工作记忆" / "形状卷" / "v2" / "work",
        "out_root": "p67a_r2",
        "prefix": "P67A",
        "tasks": ["SV201", "SV203", "SV205", "SV207", "SV209", "SV211"],
        "passes": [1, 2],
    },
    "1B": {
        "frozen": ROOT / "outputs" / "评测资产" / "工作记忆" / "领域卷" / "frozen",
        "work_root": ROOT / "outputs" / "评测资产" / "工作记忆" / "领域卷" / "work",
        "out_root": "p67b_r2",
        "prefix": "P67B",
        "tasks": ["DM101", "DM103", "DM105", "DM107"],
        "passes": [1],
    },
    # plan/69 §3.3 验收：12 题 × 开/关 2 状态 × 1 遍 = 24 个单元，全跑不挑选。
    "69A": {
        "frozen": ROOT / "outputs" / "评测资产" / "工作记忆" / "形状卷" / "v3" / "frozen",
        "work_root": ROOT / "outputs" / "评测资产" / "工作记忆" / "形状卷" / "v3" / "work",
        "out_root": "p69a",
        "prefix": "P69A",
        "tasks": [f"SV{301 + i}" for i in range(12)],
        "passes": [1],
        "phase_tag": "69a",
        "plan_coverage": "true",          # 两组都开着计划覆盖
        "answer_coverage_by_state": True, # 只由 on/off 切换答案覆盖检查
    },
    # plan/69 §3.6 信息量加跑：开启组第 2 遍（12 题 × 开 1 状态），触发条件与预算由计划写死。
    # 单元名单独用 P69B 前缀：评估员标签按单元名归档，沿用 P69A_<题号>_on 会与第 1 遍串标签。
    "69B": {
        "frozen": ROOT / "outputs" / "评测资产" / "工作记忆" / "形状卷" / "v3" / "frozen",
        "work_root": ROOT / "outputs" / "评测资产" / "工作记忆" / "形状卷" / "v3" / "work",
        "out_root": "p69a_pass2",
        "prefix": "P69B",
        "tasks": [f"SV{301 + i}" for i in range(12)],
        "passes": [1],
        "states": ["on"],                # 只跑开启组；--states 不传时用它
        "phase_tag": "69b",
        "plan_coverage": "true",
        "answer_coverage_by_state": True,
    },
    # plan/70 §2.3(6)：新跑 24 个开启单元（第 1 遍 P70A、第 2 遍 P70B），答案覆盖检查开着。
    # plan/70 v4：声明门不采纳、验收跑的是产品默认形态（只印数量），声明门开关按默认 false，
    # 不按单元打开。评估员标签按前缀各自成套。
    "70A": {
        "frozen": ROOT / "outputs" / "评测资产" / "工作记忆" / "形状卷" / "v3" / "frozen",
        "work_root": ROOT / "outputs" / "评测资产" / "工作记忆" / "形状卷" / "v3" / "work",
        "out_root": "p70a",
        "prefix": "P70A",
        "tasks": [f"SV{301 + i}" for i in range(12)],
        "passes": [1],
        "states": ["on"],
        "phase_tag": "70a",
        "plan_coverage": "true",
        "answer_coverage_by_state": True,
        "declaration_gate": "false",
    },
    "70B": {
        "frozen": ROOT / "outputs" / "评测资产" / "工作记忆" / "形状卷" / "v3" / "frozen",
        "work_root": ROOT / "outputs" / "评测资产" / "工作记忆" / "形状卷" / "v3" / "work",
        "out_root": "p70a_pass2",
        "prefix": "P70B",
        "tasks": [f"SV{301 + i}" for i in range(12)],
        "passes": [1],
        "states": ["on"],
        "phase_tag": "70b",
        "plan_coverage": "true",
        "answer_coverage_by_state": True,
        "declaration_gate": "false",
    },
    # plan/71 §5 第 8 步：新卷 v4 的 24 个开启单元（第 1 遍 P71A、第 2 遍 P71B），
    # 答案覆盖检查开着、声明门按产品默认关闭（逐条列声明，声明门不调用）。
    "71A": {
        "frozen": ROOT / "outputs" / "评测资产" / "工作记忆" / "形状卷" / "v4" / "frozen",
        "work_root": ROOT / "outputs" / "评测资产" / "工作记忆" / "形状卷" / "v4" / "work",
        "out_root": "p71a",
        "prefix": "P71A",
        "tasks": [f"SV{401 + i}" for i in range(12)],
        "passes": [1],
        "states": ["on"],
        "phase_tag": "71a",
        "plan_coverage": "true",
        "answer_coverage_by_state": True,
        "declaration_gate": "false",
    },
    "71B": {
        "frozen": ROOT / "outputs" / "评测资产" / "工作记忆" / "形状卷" / "v4" / "frozen",
        "work_root": ROOT / "outputs" / "评测资产" / "工作记忆" / "形状卷" / "v4" / "work",
        "out_root": "p71a_pass2",
        "prefix": "P71B",
        "tasks": [f"SV{401 + i}" for i in range(12)],
        "passes": [1],
        "states": ["on"],
        "phase_tag": "71b",
        "plan_coverage": "true",
        "answer_coverage_by_state": True,
        "declaration_gate": "false",
    },
    # plan/75 §1：形状卷 v5 两遍 24 个开启单元（P75A/P75B），SV501–SV512；
    # 答案覆盖检查开着、声明门按产品默认关闭（逐条列声明，声明门不调用）。
    "75A": {
        "frozen": ROOT / "outputs" / "评测资产" / "工作记忆" / "形状卷" / "v5" / "frozen",
        "work_root": ROOT / "outputs" / "评测资产" / "工作记忆" / "形状卷" / "v5" / "work",
        "out_root": "p75a",
        "prefix": "P75A",
        "tasks": [f"SV{501 + i}" for i in range(12)],
        "passes": [1],
        "states": ["on"],
        "phase_tag": "75a",
        "plan_coverage": "true",
        "answer_coverage_by_state": True,
        "declaration_gate": "false",
    },
    "75B": {
        "frozen": ROOT / "outputs" / "评测资产" / "工作记忆" / "形状卷" / "v5" / "frozen",
        "work_root": ROOT / "outputs" / "评测资产" / "工作记忆" / "形状卷" / "v5" / "work",
        "out_root": "p75a_pass2",
        "prefix": "P75B",
        "tasks": [f"SV{501 + i}" for i in range(12)],
        "passes": [1],
        "states": ["on"],
        "phase_tag": "75b",
        "plan_coverage": "true",
        "answer_coverage_by_state": True,
        "declaration_gate": "false",
    },
    # plan/76 §12：部分回答卷 v1 两遍 24 个开启单元（P76A/P76B），PA01–PA12；
    # 答案覆盖检查开着、声明门按产品默认关闭。
    "76A": {
        "frozen": ROOT / "outputs" / "评测资产" / "工作记忆" / "部分覆盖卷" / "v1" / "frozen",
        "work_root": ROOT / "outputs" / "评测资产" / "工作记忆" / "部分覆盖卷" / "v1" / "work",
        "out_root": "p76a",
        "prefix": "P76A",
        "tasks": [f"PA{i:02d}" for i in range(1, 13)],
        "passes": [1],
        "states": ["on"],
        "phase_tag": "76a",
        "plan_coverage": "true",
        "answer_coverage_by_state": True,
        "declaration_gate": "false",
    },
    "76B": {
        "frozen": ROOT / "outputs" / "评测资产" / "工作记忆" / "部分覆盖卷" / "v1" / "frozen",
        "work_root": ROOT / "outputs" / "评测资产" / "工作记忆" / "部分覆盖卷" / "v1" / "work",
        "out_root": "p76a_pass2",
        "prefix": "P76B",
        "tasks": [f"PA{i:02d}" for i in range(1, 13)],
        "passes": [1],
        "states": ["on"],
        "phase_tag": "76b",
        "plan_coverage": "true",
        "answer_coverage_by_state": True,
        "declaration_gate": "false",
    },
}

UNIT_TIMEOUT_SEC = 1800


def healthz() -> None:
    import httpx

    resp = httpx.get(SERVER + "/healthz", timeout=5)
    resp.raise_for_status()
    print("[batch] dossier server ok", flush=True)


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--phase", choices=sorted(PHASES), required=True)
    parser.add_argument("--parallel", type=int, default=2, help="并发泳道（默认 2，避免覆盖检查 60s 超时）")
    parser.add_argument("--states", default=None,
                        help="逗号分隔：off,on；不传时用阶段自带的状态（默认 off,on；69B 只有 on）")
    parser.add_argument("--only", default=None, help="逗号分隔任务 ID，调试用")
    parser.add_argument("--out-root", default=None, help="覆盖默认输出目录名")
    parser.add_argument("--coverage-fault", default=None, choices=["timeout", "garbage"])
    parser.add_argument("--resume", action="store_true", help="跳过已有 meta.json 且无 error 的单元")
    parser.add_argument("--budget-cap", type=float, default=None,
                        help="花费熔断线（美元）：已完成单元的累计花费达到后不再启动新单元；结果不算验收读数")
    parser.add_argument("--order", choices=["by_state", "interleaved"], default="by_state",
                        help="单元启动顺序：by_state=先跑完一个状态再跑另一个（默认）；"
                             "interleaved=同一题的开关两个单元相邻开跑（配对比较不受模型服务快慢漂移影响）")
    args = parser.parse_args()

    spec = PHASES[args.phase]
    out_root = args.out_root or spec["out_root"]
    states = [s.strip() for s in (args.states or ",".join(spec.get("states", ["off", "on"]))).split(",")
              if s.strip()]
    assert states and all(s in ("off", "on") for s in states), "states 只支持 off/on"
    tasks = list(spec["tasks"])
    if args.only:
        wanted = {x.strip() for x in args.only.split(",") if x.strip()}
        tasks = [t for t in tasks if t in wanted]
        assert tasks, "未匹配到任务"

    healthz()
    env = dict(os.environ)
    env["NO_PROXY"] = "localhost,127.0.0.1,::1"
    for key in list(env):
        if "PROXY" in key.upper() and key.upper() != "NO_PROXY":
            env.pop(key, None)

    units = []
    for state in states:
        for task in tasks:
            for pass_no in spec["passes"]:
                tag = f"{spec['prefix']}_{task}_{state}" + (f"_p{pass_no}" if len(spec["passes"]) > 1 else "")
                units.append((state, task, pass_no, tag))
    if args.order == "interleaved":
        # 同题、同遍的各状态单元排在一起，状态按 --states 给的先后
        state_rank = {s: i for i, s in enumerate(states)}
        units.sort(key=lambda u: (tasks.index(u[1]), u[2], state_rank[u[0]]))

    print(f"[batch] phase={args.phase} units={len(units)} parallel={args.parallel} "
          f"out_root={out_root} order={args.order}", flush=True)

    # 花费熔断（plan/69 §3.7）：累计花费到线后不再启动新单元。两条泳道同时在跑的单元会跑完，
    # 所以实际花费最多超出线一个泳道批次的量。被跳过的单元标 skipped_reason=budget_cap。
    spent = [0.0]
    budget_lock = threading.Lock()

    def run_unit(unit: tuple[str, str, int, str]) -> dict:
        state, task, pass_no, tag = unit
        with budget_lock:
            over_budget = args.budget_cap is not None and spent[0] >= args.budget_cap
        if over_budget:
            row = {
                "unit": tag, "task": task, "state": state, "pass": pass_no, "exit": -2,
                "error": "", "report_chars": 0, "cost_usd": None,
                "skipped": True, "skipped_reason": "budget_cap",
            }
            print(json.dumps(row, ensure_ascii=False), flush=True)
            return row
        unit_env = dict(env)
        unit_env["WORKING_MEMORY_PLAN_COVERAGE"] = spec.get("plan_coverage") or (
            "true" if state == "on" else "false"
        )
        unit_env["WORKING_MEMORY_ANSWER_COVERAGE"] = (
            "true" if state == "on" else "false"
        ) if spec.get("answer_coverage_by_state") else "false"
        # plan/70：声明门开关按阶段设置（验收期默认关，70A/70B 单元打开）
        unit_env["WORKING_MEMORY_DECLARATION_GATE"] = spec.get("declaration_gate", "false")
        log_dir = spec["work_root"] / out_root
        log_dir.mkdir(parents=True, exist_ok=True)
        log_path = log_dir / f"log_{tag}.log"
        meta_path = spec["work_root"] / out_root / tag / "meta.json"
        cmd = [
            str(PY),
            str(RUNNER),
            "--task", task,
            "--scenario", "smoke",
            "--tag", tag,
            "--out-root", out_root,
            "--work-root", str(spec["work_root"]),
            "--frozen", str(spec["frozen"]),
            "--phase", spec.get("phase_tag") or f"67{args.phase[-1].lower()}-r2",
            "--working-memory",
            "--working-memory-retry",
        ]
        if args.coverage_fault:
            cmd.extend(["--coverage-fault", args.coverage_fault])

        def read_meta() -> dict:
            return json.loads(meta_path.read_text(encoding="utf-8")) if meta_path.exists() else {}

        def answer_fields(existing: dict) -> dict:
            """plan/69：答案覆盖检查的来源与错误，写进逐单元一行，便于分诊。"""
            ts = existing.get("task_state") or {}
            return {
                "answer_coverage_source": ts.get("answer_coverage_source"),
                "answer_coverage_error": ts.get("answer_coverage_error"),
                # plan/70：声明门状态（B7 分诊用；旧数据没有该字段时为 None）
                "declaration_gate_source": ts.get("declaration_gate_source"),
                "declaration_gate_error": ts.get("declaration_gate_error"),
            }

        if args.resume and meta_path.exists():
            existing = read_meta()
            if not existing.get("error"):
                row = {
                    "unit": tag, "task": task, "state": state, "pass": pass_no,
                    "exit": 0, "wall_sec": existing.get("wall_sec"),
                    "error": "", "report_chars": existing.get("report_chars", 0),
                    "cost_usd": existing.get("cost_usd"),
                    "plan_coverage_source": (existing.get("task_state") or {}).get("plan_coverage_source"),
                    "plan_coverage_seconds": (existing.get("task_state") or {}).get("plan_coverage_seconds"),
                    "plan_coverage_error": (existing.get("task_state") or {}).get("plan_coverage_error"),
                    **answer_fields(existing),
                    "skipped": True,
                }
                with budget_lock:
                    spent[0] += row["cost_usd"] or 0
                print(json.dumps(row, ensure_ascii=False), flush=True)
                return row

        started = time.time()
        exit_code = 0
        run_error = ""
        try:
            with log_path.open("wb") as fh:
                proc = subprocess.run(
                    cmd, cwd=str(ROOT), env=unit_env, stdout=fh,
                    stderr=subprocess.STDOUT, timeout=UNIT_TIMEOUT_SEC,
                )
            exit_code = proc.returncode
        except subprocess.TimeoutExpired:
            exit_code = -9
            run_error = "TimeoutExpired"
        except Exception as exc:  # noqa: BLE001
            exit_code = -1
            run_error = f"{type(exc).__name__}: {exc}"
        wall = round(time.time() - started, 1)
        meta = read_meta()
        with budget_lock:
            spent[0] += meta.get("cost_usd") or 0
        row = {
            "unit": tag,
            "task": task,
            "state": state,
            "pass": pass_no,
            "exit": exit_code,
            "wall_sec": wall,
            "error": meta.get("error", "") or run_error,
            "report_chars": meta.get("report_chars", 0),
            "cost_usd": meta.get("cost_usd"),
            "plan_coverage_source": (meta.get("task_state") or {}).get("plan_coverage_source"),
            "plan_coverage_seconds": (meta.get("task_state") or {}).get("plan_coverage_seconds"),
            "plan_coverage_error": (meta.get("task_state") or {}).get("plan_coverage_error"),
            **answer_fields(meta),
        }
        print(json.dumps(row, ensure_ascii=False), flush=True)
        return row

    with ThreadPoolExecutor(max_workers=max(1, args.parallel)) as pool:
        rows = list(pool.map(run_unit, units))

    summary_path = spec["work_root"] / out_root / f"batch_{args.phase}.json"
    summary_path.write_text(json.dumps({
        "parallel": args.parallel, "states": states, "rows": rows,
        "budget_cap": args.budget_cap, "cost_usd": round(spent[0], 4),
        "cost_scope": "本轮已完成单元的累计花费（含 --resume 跳过的既有单元）；触发熔断的单元不计",
    }, ensure_ascii=False, indent=1), encoding="utf-8")
    failures = [r["unit"] for r in rows if r["exit"] != 0 or r["error"]]
    not_run = [r["unit"] for r in rows if r.get("skipped_reason") == "budget_cap"]
    fallbacks = [r for r in rows if r.get("plan_coverage_source") == "fallback"]
    print(f"[batch] done {len(rows) - len(failures)}/{len(rows)} 正常；fallback={len(fallbacks)}；"
          f"花费 ${round(spent[0], 4)}（熔断线 {args.budget_cap}）", flush=True)
    if not_run:
        print(f"[batch] 花费到线，未启动的单元 {len(not_run)} 个:", ", ".join(not_run), flush=True)
    if failures:
        print("[batch] 异常单元:", ", ".join(failures), flush=True)
    sys.exit(0 if not failures else 2)


if __name__ == "__main__":
    main()
