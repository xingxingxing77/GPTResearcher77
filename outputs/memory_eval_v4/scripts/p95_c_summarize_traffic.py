# -*- coding: utf-8 -*-
"""plan/33：汇总影子流量结果与预注册判据。"""
import json
import math
import statistics
from pathlib import Path

ROOT = Path(r"E:\GPT Researcher")
OUT = ROOT / "outputs/memory_eval_v4/prod_traffic_2026-11-19"


def pct(vals, p):
    if not vals:
        return None
    vals = sorted(vals)
    k = max(0, math.ceil(p / 100 * len(vals)) - 1)
    return round(vals[k], 1)


def main():
    records = {}
    for part in ("A", "B", "C"):
        p = OUT / f"part_{part}.json"
        if not p.exists():
            continue
        for r in json.loads(p.read_text(encoding="utf-8"))["queries"]:
            records[r["id"]] = r

    rows = []
    for qid in sorted(records):
        r = records[qid]
        calls = r.get("recall_calls") or []
        call = calls[0] if calls else {}
        lib_hits = sorted({h for c in calls for h in (c.get("library_hits") or [])})
        shadow_hits = sorted({h for c in calls for h in (c.get("shadow_hits") or [])})
        delivered = sum(int(c.get("delivered") or 0) for c in calls)
        crash = r.get("crash") or call.get("crash")
        completed = not r.get("crash") and int(r.get("report_chars") or 0) > 0
        events = r.get("recall_events") or []
        rerank_timeout = any(
            e.get("event") == "memory.error"
            and (e.get("data") or {}).get("stage") == "recall.rerank"
            and (e.get("data") or {}).get("error_type") == "TimeoutError"
            for e in events
        )
        rows.append({
            "id": qid,
            "cls": r.get("cls"),
            "topic": r.get("topic"),
            "completed": completed,
            "crash": crash,
            "report_chars": r.get("report_chars"),
            "recall_seconds": call.get("seconds"),
            "delivered": delivered,
            "empty": delivered == 0,
            "rerank_timeout": rerank_timeout,
            "library_hits": lib_hits,
            "shadow_hits": shadow_hits,
            "injected": bool(lib_hits) and int(r.get("context_memory_entries") or 0) > 0,
            "context_memory_entries": r.get("context_memory_entries"),
            "memory_docs_in_context": r.get("memory_docs_in_context"),
            "research_seconds": r.get("research_seconds"),
            "total_seconds": r.get("total_seconds"),
            "events": [e.get("event") for e in events],
        })

    in_rows = [x for x in rows if x["cls"] == "in"]
    out_rows = [x for x in rows if x["cls"] == "out"]
    recall_secs = [x["recall_seconds"] for x in rows if x["recall_seconds"] is not None]
    total_secs = [x["total_seconds"] for x in rows if x["total_seconds"] is not None]
    report_chars = [x["report_chars"] for x in rows if x["report_chars"] is not None]

    cleanup = None
    cp = OUT / "cleanup_main.json"
    if not cp.exists():
        cp = OUT / "cleanup.json"
    if cp.exists():
        cleanup = json.loads(cp.read_text(encoding="utf-8"))

    agg = {
        "n": len(rows),
        "completed": sum(1 for x in rows if x["completed"]),
        "crashes": sum(1 for x in rows if x["crash"]),
        "in_n": len(in_rows),
        "in_injected": sum(1 for x in in_rows if x["injected"]),
        "in_empty": sum(1 for x in in_rows if x["empty"]),
        "out_n": len(out_rows),
        "out_library_noise": sum(1 for x in out_rows if x["library_hits"]),
        "out_empty": sum(1 for x in out_rows if x["empty"]),
        "recall_p50": pct(recall_secs, 50),
        "recall_p95": pct(recall_secs, 95),
        "recall_crashes": sum(1 for x in records.values()
                              for c in (x.get("recall_calls") or []) if c.get("crash")),
        "total_p50": pct(total_secs, 50),
        "report_chars_min": min(report_chars) if report_chars else None,
        "report_chars_median": round(statistics.median(report_chars), 1) if report_chars else None,
        "shadow_hit_queries": sum(1 for x in rows if x["shadow_hits"]),
        "rerank_timeout_queries": sum(1 for x in rows if x["rerank_timeout"]),
        "rerank_timeout_in": sum(1 for x in in_rows if x["rerank_timeout"]),
        "points_after_cleanup": (cleanup or {}).get("points_after"),
        "deleted_points": (cleanup or {}).get("deleted"),
    }

    checks = {
        "1_完成≥11/12": agg["completed"] >= 11,
        "2_库内进上下文≥6/8": agg["in_injected"] >= 6,
        "3_库外误交付≤1/4": agg["out_library_noise"] <= 1,
        "4_召回p95≤90秒且无召回崩溃": (agg["recall_p95"] or 999) <= 90 and agg["recall_crashes"] == 0,
        "5_清理后回到238": agg["points_after_cleanup"] == 238,
    }

    summary = {"aggregate": agg, "checks": checks, "rows": rows,
               "cleanup": cleanup}
    (OUT / "summary.json").write_text(json.dumps(summary, ensure_ascii=False, indent=1),
                                      encoding="utf-8")

    print(f"{'#':>2} {'类':<3} {'完成':<4} {'召回s':>5} {'交付':>4} {'库命中':>6} "
          f"{'影子命中':>8} {'上下文':>4} {'报告字':>6} 主题")
    for x in rows:
        print(f"{x['id']:>2} {x['cls']:<3} {('是' if x['completed'] else '否'):<4} "
              f"{str(x['recall_seconds']):>5} {x['delivered']:>4} "
              f"{len(x['library_hits']):>6} {len(x['shadow_hits']):>8} "
              f"{str(x['context_memory_entries']):>4} {str(x['report_chars']):>6} {x['topic']}")
    print()
    print(json.dumps(agg, ensure_ascii=False, indent=1))
    print(json.dumps(checks, ensure_ascii=False, indent=1))
    for k, v in checks.items():
        if not v:
            print("未过:", k)


if __name__ == "__main__":
    main()
