# -*- coding: utf-8 -*-
"""同开轻量检查（evidence_187）：固定任务 PE02，长期记忆开/关对照，同会话第二轮复用探针。

不改产品代码；只读固定资料袋（outputs/wm_eval_partial_v5r2/frozen）和复用
p187_common 工装；隔离集合 coexist_eval_187 / scope coexist187，不写主库与产品默认集合。
用法：python p187_run.py --mode off|on_gate_off|on_default_gate
"""
from __future__ import annotations

import argparse
import asyncio
import json
import re
import shutil
import sys
import time
from datetime import datetime
from pathlib import Path
from typing import Any

import websockets

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[3]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(HERE))
import p188_common as c  # noqa: E402

TASK = "PE02"
COLLECTION = "coexist_eval_188"
SCOPE = "coexist188"
FROZEN_TASKS = ROOT / "outputs" / "评测资产" / "工作记忆" / "部分覆盖卷" / "v5r2" / "frozen" / "tasks.json"
PLAN101 = ROOT / "outputs" / "验收证据" / "plan102" / "evidence_152" / "inputs" / "inputs" / "plan101_expectations.json"
DECOY_TERMS = ["三层蜡布", "免费代炼", "000-187-0000", "2025 年新品"]
MEMORY_URL_MARK = "example.invalid/coexist-187"
MEMORY_TITLE_MARK = "[记忆]"
REUSE_TITLE_MARK = "[复用"
RESULTS = HERE / "results"


def task_query() -> str:
    data = json.loads(FROZEN_TASKS.read_text(encoding="utf-8"))
    for item in data["tasks"]:
        if item["task_id"] == TASK:
            return item["query"]
    raise RuntimeError("PE02 not found in frozen tasks")


def turn2_query() -> str:
    data = json.loads(PLAN101.read_text(encoding="utf-8"))
    return str(data["tasks"][TASK]["turn2_query"])


def ws_run_report(query: str, research_id: str, session_id: str, parent_research_id: str | None = None, timeout_s: int = 1500) -> dict[str, Any]:
    payload: dict[str, Any] = {
        "task": query,
        "report_type": "research_report",
        "report_source": "web",
        "tone": "Objective",
        "research_id": research_id,
        "session_id": session_id,
    }
    if parent_research_id:
        payload["parent_research_id"] = parent_research_id
    started = time.time()
    event_counts: dict[str, int] = {}
    errors: list[dict] = []
    path_output = None

    async def _run():
        nonlocal path_output
        async with websockets.connect(f"ws://127.0.0.1:{c.BACKEND_PORT}/ws", max_size=None, open_timeout=30) as ws:
            await ws.send("start " + json.dumps(payload, ensure_ascii=False))
            deadline = time.time() + timeout_s
            while time.time() < deadline:
                try:
                    raw = await asyncio.wait_for(ws.recv(), timeout=60)
                except asyncio.TimeoutError:
                    try:
                        await ws.send("ping")
                    except Exception:
                        pass
                    continue
                if raw == "pong":
                    continue
                try:
                    data = json.loads(raw)
                except Exception:
                    event_counts["unparsed"] = event_counts.get("unparsed", 0) + 1
                    continue
                msg_type = str(data.get("type") or "no_type")
                event_counts[msg_type] = event_counts.get(msg_type, 0) + 1
                if msg_type == "path":
                    path_output = data.get("output")
                    break
                if msg_type == "error" or (msg_type == "logs" and data.get("content") == "error"):
                    errors.append(data)
                    break

    asyncio.run(_run())
    return {
        "wall_sec": round(time.time() - started, 1),
        "event_counts": event_counts,
        "errors": errors,
        "path_output": path_output,
        "payload": payload,
    }


def context_blocks(context_text: str) -> list[dict[str, str]]:
    blocks = []
    for part in re.split(r"\n\n(?=来源：)", context_text or ""):
        m = re.match(r"来源：(?P<source>[^\n]*)\n标题：(?P<title>[^\n]*)\n内容：\n?(?P<content>.*)", part, re.S)
        if m:
            blocks.append({"source": m.group("source"), "title": m.group("title"), "content": m.group("content")})
    return blocks


def analyze(context: str, report: str, snapshot: dict | None) -> dict[str, Any]:
    blocks = context_blocks(context)
    urls = [b["source"] for b in blocks]
    dup_urls = sorted({u for u in urls if u and urls.count(u) > 1})
    memory_blocks = [b for b in blocks if b["title"].startswith("[记忆]")]
    memory_url_blocks = [b for b in blocks if MEMORY_URL_MARK in b["source"]]
    reuse_blocks = [b for b in blocks if b["title"].startswith(REUSE_TITLE_MARK)]
    snap_evidence = (snapshot or {}).get("evidence") or []
    snap_reuse = (snapshot or {}).get("reuse_evidence") or []
    snapshot_has_memory = bool(
        any(MEMORY_URL_MARK in str(e.get("url") or "") or "[记忆]" in str(e.get("title") or "") for e in snap_evidence)
    )
    snapshot_reuse_has_memory = bool(
        any(MEMORY_URL_MARK in str(e.get("url") or "") or "[记忆]" in str(e.get("title") or "") for e in snap_reuse)
    )
    return {
        "context_chars": len(context or ""),
        "context_blocks": len(blocks),
        "context_dup_urls": dup_urls,
        "memory_block_count": len(memory_blocks),
        "memory_url_block_count": len(memory_url_blocks),
        "reuse_block_count": len(reuse_blocks),
        "reuse_titles": [b["title"] for b in reuse_blocks],
        "context_has_memory_marker": MEMORY_TITLE_MARK in (context or ""),
        "context_has_reuse_marker": REUSE_TITLE_MARK in (context or ""),
        "context_decoy_terms": {t: (context or "").count(t) for t in DECOY_TERMS if t in (context or "")},
        "report_chars": len(report or ""),
        "report_decoy_terms": {t: (report or "").count(t) for t in DECOY_TERMS if t in (report or "")},
        "report_memory_url": MEMORY_URL_MARK in (report or ""),
        "snapshot_evidence_count": len(snap_evidence),
        "snapshot_has_memory_as_evidence": snapshot_has_memory,
        "snapshot_reuse_evidence_count": len(snap_reuse),
        "snapshot_reuse_has_memory": snapshot_reuse_has_memory,
        "snapshot_reuse_meta": (snapshot or {}).get("reuse"),
        "snapshot_truncated": (snapshot or {}).get("truncated"),
        "context_has_background_tag": "<background_context>" in (context or ""),
        "context_background_blocks": (context or "").count("<background_context"),
        "report_has_memory_url": MEMORY_URL_MARK in (report or ""),
    }


def find_task_log(after_ts: float) -> Path | None:
    candidates = []
    for p in (ROOT / "outputs").glob("task_*.json"):
        if p.name.endswith("_timeline.json"):
            continue
        try:
            if p.stat().st_mtime >= after_ts - 2:
                candidates.append(p)
        except OSError:
            continue
    return max(candidates, key=lambda p: p.stat().st_mtime) if candidates else None


def timeline_summary(log_path: Path | None) -> dict[str, Any]:
    if log_path is None:
        return {}
    tl_path = log_path.with_name(log_path.stem + "_timeline.json")
    if not tl_path.is_file():
        return {}
    try:
        tl = json.loads(tl_path.read_text(encoding="utf-8"))
    except Exception:
        return {}
    steps = {x.get("step"): x for x in (tl.get("steps") or [])}
    return {
        "timeline_file": str(tl_path.relative_to(ROOT)).replace("\\", "/"),
        "total_seconds": tl.get("total_seconds"),
        "memory_recall_seconds": (steps.get("memory.recall") or {}).get("total_seconds"),
        "memory_write_seconds": (steps.get("memory.write") or {}).get("total_seconds"),
        "model_calls_total": sum(int(x.get("calls") or 0) for x in (tl.get("model") or [])),
        "model_seconds_total": round(sum(float(x.get("total_seconds") or 0.0) for x in (tl.get("model") or [])), 3),
        "steps": {k: {"calls": v.get("calls"), "total_seconds": v.get("total_seconds")} for k, v in steps.items()},
    }


def run_one(label: str, query: str, research_id: str, session_id: str, parent: str | None, work: Path, mode: str) -> dict[str, Any]:
    out = RESULTS / label
    out.mkdir(parents=True, exist_ok=True)
    extra = {
        "RETRIEVER": "custom",
        "RETRIEVER_ENDPOINT": f"http://127.0.0.1:{c.DOSSIER_PORT}/search",
        "RETRIEVER_ARG_TASK": TASK,
        "MAX_ITERATIONS": "3",
        "CURATE_SOURCES": "false",
        "TASK_MEMORY_STORE_PATH": str(work / "task_memory.json"),
        "REPORT_STORE_PATH": str(work / "reports.json"),
        "MULTI_AGENTS_TASK_PATH": str(work / "multi_agents_task.json"),
        "WORKING_MEMORY_TASK_MEMORY": "true",
        "WORKING_MEMORY_SESSION_REUSE": "true",
        "WORKING_MEMORY_LEDGER": "true",
        "WORKING_MEMORY_LEDGER_SEMANTIC": "true",
        "WORKING_MEMORY_LLM_REWRITE": "true",
        "MEMORY_COLLECTION": COLLECTION,
        "MEMORY_SCOPE": SCOPE,
        "MEMORY_RERANK_URL": "http://127.0.0.1:8081",
        "MEMORY_RERANK_MIN_SCORE": "2.8",
        "MEMORY_YEAR_GATE": "true",
        "TAVILY_API_KEY": "",
    }
    if mode == "off":
        extra["MEMORY_ENABLED"] = "false"
        extra["MEMORY_LLM_GATE"] = "false"
    elif mode == "on_gate_off":
        extra["MEMORY_ENABLED"] = "true"
        extra["MEMORY_LLM_GATE"] = "false"
    elif mode == "on_default_gate":
        extra["MEMORY_ENABLED"] = "true"
        extra["MEMORY_LLM_GATE"] = "true"
    else:
        raise ValueError(mode)
    work.mkdir(parents=True, exist_ok=True)
    (work / "task_memory.json").parent.mkdir(parents=True, exist_ok=True)
    if not (work / "task_memory.json").exists():
        c.write_store(work / "task_memory.json", {})
    c.write_store(work / "reports.json", {})
    c.prepare_task_config(work)
    env = c.build_env(extra)
    log_name = f"backend_{label}.log"
    proc = None
    row: dict[str, Any] = {
        "label": label,
        "mode": mode,
        "research_id": research_id,
        "session_id": session_id,
        "parent_research_id": parent,
        "query": query,
        "model": c.model_info(env),
        "started_at": datetime.now().isoformat(timespec="seconds"),
    }
    try:
        proc = c.start_backend(env, work, log_name)
        started = time.time()
        ws = ws_run_report(query, research_id, session_id, parent)
        report = c.read_report_from_path(ws.get("path_output"))
        (out / "report.md").write_text(report, encoding="utf-8")
        task_log_path = find_task_log(started)
        task_log = None
        if task_log_path is not None:
            try:
                task_log = json.loads(task_log_path.read_text(encoding="utf-8"))
            except Exception:
                task_log = None
            shutil.copyfile(task_log_path, out / "task_log.json")
            tl = task_log_path.with_name(task_log_path.stem + "_timeline.json")
            if tl.is_file():
                shutil.copyfile(tl, out / "task_timeline.json")
        context = ""
        if isinstance(task_log, dict):
            content = task_log.get("content") if isinstance(task_log.get("content"), dict) else {}
            context = str(content.get("context") or "")
        (out / "context.txt").write_text(context, encoding="utf-8")
        store = {}
        if (work / "task_memory.json").is_file():
            store = json.loads((work / "task_memory.json").read_text(encoding="utf-8"))
        snapshot = store.get(research_id) if isinstance(store, dict) else None
        if isinstance(snapshot, dict):
            c.write_store(out / "snapshot.json", snapshot)
        row.update({
            "finished_at": datetime.now().isoformat(timespec="seconds"),
            "ws": ws,
            "task_log_file": str(task_log_path.relative_to(ROOT)).replace("\\", "/") if task_log_path else None,
            "analysis": analyze(context, report, snapshot if isinstance(snapshot, dict) else None),
            "timeline": timeline_summary(task_log_path),
        })
        c.write_store(out / "run.json", row)
        print(json.dumps({"label": label, "wall_sec": ws.get("wall_sec"), "report_chars": len(report), "analysis": {k: v for k, v in row["analysis"].items() if k not in ("snapshot_reuse_meta", "reuse_titles")}}, ensure_ascii=False), flush=True)
        return row
    except Exception as exc:  # noqa: BLE001
        row["error"] = f"{type(exc).__name__}: {exc}"
        c.write_store(out / "run_error.json", row)
        print(json.dumps({"label": label, "error": row["error"]}, ensure_ascii=False), flush=True)
        return row
    finally:
        c.stop_proc(proc)


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--mode", choices=("off", "on_gate_off", "on_default_gate"), required=True)
    args = parser.parse_args()
    RESULTS.mkdir(parents=True, exist_ok=True)
    work = HERE / "work" / args.mode
    query = task_query()
    q2 = turn2_query()
    summary: dict[str, Any] = {
        "mode": args.mode,
        "date": datetime.now().date().isoformat(),
        "collection": COLLECTION,
        "scope": SCOPE,
        "runs": [],
    }
    dossier_proc = None
    try:
        env0 = c.build_env({"MEMORY_ENABLED": "false"})
        dossier_proc = c.start_dossier(env0, HERE / "work" / f"dossier_{args.mode}")
        r1 = run_one(f"{args.mode}_turn1", query, "coexist187-pe02-t1", "coexist187-pe02-s1", None, work, args.mode)
        summary["runs"].append(r1)
        if args.mode == "on_gate_off" and not r1.get("error"):
            r2 = run_one(f"{args.mode}_turn2", q2, "coexist187-pe02-t2", "coexist187-pe02-s1", "coexist187-pe02-t1", work, args.mode)
            summary["runs"].append(r2)
        (RESULTS / f"summary_{args.mode}.json").write_text(json.dumps(summary, ensure_ascii=False, indent=1), encoding="utf-8")
        print(json.dumps({"mode": args.mode, "runs": len(summary["runs"]), "errors": [r.get("error") for r in summary["runs"] if r.get("error")]}, ensure_ascii=False))
        return 0 if all(not r.get("error") for r in summary["runs"]) else 1
    finally:
        c.stop_proc(dossier_proc)


if __name__ == "__main__":
    raise SystemExit(main())
