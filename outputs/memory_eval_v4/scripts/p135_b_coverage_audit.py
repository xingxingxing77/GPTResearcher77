# -*- coding: utf-8 -*-
"""plan/67 Phase 1 复跑：从运行日志恢复覆盖检查来源（LLM / fallback）。

p130_c 只在 --working-memory 时把 task_state 写进 meta；本脚本作为补充审计，
不修改 meta，只产出 coverage_audit.json。
"""
from __future__ import annotations

import argparse
import json
import re
from pathlib import Path

FAIL_RE = re.compile(r"计划覆盖检查失败（([\d.]+)s）")

ROOT = Path(__file__).resolve().parents[3]


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--batch-dir", required=True)
    args = parser.parse_args()

    batch_dir = Path(args.batch_dir)
    if not batch_dir.is_absolute():
        batch_dir = ROOT / batch_dir
    rows = []
    for log in sorted(batch_dir.glob("log_*.log")):
        text = log.read_text(encoding="utf-8", errors="replace")
        unit = log.stem[len("log_"):]
        state = "on" if "_on" in unit else "off"
        m = FAIL_RE.search(text)
        rows.append(
            {
                "unit": unit,
                "state": state,
                "fallback": bool(m),
                "seconds": float(m.group(1)) if m else None,
                "error": "TimeoutError" if m else "",
            }
        )
    out = batch_dir / "coverage_audit.json"
    out.write_text(json.dumps(rows, ensure_ascii=False, indent=1), encoding="utf-8")
    on_rows = [r for r in rows if r["state"] == "on"]
    fallback = [r for r in on_rows if r["fallback"]]
    print(f"units={len(rows)} on={len(on_rows)} fallback={len(fallback)}")
    for r in fallback:
        print(f"  {r['unit']} {r['seconds']}s {r['error']}")
    print(f"out: {out}")


if __name__ == "__main__":
    main()
