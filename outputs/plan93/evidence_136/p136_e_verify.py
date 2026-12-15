# -*- coding: utf-8 -*-
"""plan/93 端到端结果的确定性检查（逐条判据，不调用模型）。"""
from __future__ import annotations

import json
import re
from pathlib import Path

HERE = Path(__file__).resolve().parent
EXPECTATIONS = json.loads((HERE / "expectations.json").read_text(encoding="utf-8"))
CITE_RE = re.compile(r"\[c\d+\]\((https?://[^)]+)\)")


def _response_content(payload: dict) -> str:
    body = (payload.get("response") or {}).get("response") or {}
    return str(body.get("content") or "")


def _response_metadata(payload: dict) -> dict:
    body = (payload.get("response") or {}).get("response") or {}
    return body.get("metadata") or {}


def main() -> int:
    checks: list[dict] = []
    summary = json.loads((HERE / "e2e_summary.json").read_text(encoding="utf-8"))
    by_task = {row["task_id"]: row for row in summary["tasks"]}

    for task_id in ("PE01", "PE02"):
        task_row = by_task.get(task_id) or {}
        stats = task_row.get("snapshot_stats") or {}
        snapshot_checks = {
            "snapshot_saved": bool(stats),
            "snapshot_has_facets": int(stats.get("facets") or 0) >= 1,
            "snapshot_has_evidence": int(stats.get("evidence") or 0) >= 1,
            "snapshot_within_64kb": int(stats.get("bytes") or 0) <= 64 * 1024,
            "snapshot_excerpt_within_300": bool(stats.get("excerpt_within_300")),
            "snapshot_urls_present": bool(stats.get("urls_present")),
            "snapshot_excerpt_in_dossier": bool(stats.get("excerpt_in_dossier")),
        }
        for name, passed in snapshot_checks.items():
            checks.append({"task": task_id, "check": name, "pass": bool(passed)})

        report_meta = task_row.get("report_meta") or {}
        checks.append(
            {
                "task": task_id,
                "check": "report_generated_without_error",
                "pass": bool(report_meta.get("report_chars")) and not report_meta.get("errors"),
                "detail": report_meta,
            }
        )

        for key in ("A", "B", "C"):
            spec = EXPECTATIONS["tasks"][task_id]["followups"][key]
            path = HERE / f"{task_id}_followup_{key}.json"
            payload = json.loads(path.read_text(encoding="utf-8"))
            content = _response_content(payload)
            metadata = _response_metadata(payload)
            status_ok = payload.get("status_code") == 200 and bool(content)
            checks.append(
                {
                    "task": task_id,
                    "followup": key,
                    "kind": spec["kind"],
                    "check": "http_ok_nonempty",
                    "pass": status_ok,
                    "status_code": payload.get("status_code"),
                    "latency_sec": payload.get("latency_sec"),
                }
            )
            checks.append(
                {
                    "task": task_id,
                    "followup": key,
                    "kind": spec["kind"],
                    "check": "task_memory_used_true",
                    "pass": metadata.get("task_memory_used") is True,
                    "metadata": metadata,
                }
            )
            mention_any = spec.get("must_mention_any") or []
            if mention_any:
                checks.append(
                    {
                        "task": task_id,
                        "followup": key,
                        "check": "must_mention_any",
                        "pass": any(term in content for term in mention_any),
                    }
                )
            include_any = spec.get("must_include_any") or []
            if include_any:
                checks.append(
                    {
                        "task": task_id,
                        "followup": key,
                        "check": "must_include_any",
                        "pass": any(term in content for term in include_any),
                    }
                )
            exclude = spec.get("must_not_include") or []
            if exclude:
                checks.append(
                    {
                        "task": task_id,
                        "followup": key,
                        "check": "must_not_include",
                        "pass": not any(term in content for term in exclude),
                    }
                )
            if spec.get("must_cite"):
                checks.append(
                    {
                        "task": task_id,
                        "followup": key,
                        "check": "must_cite_evidence",
                        "pass": bool(CITE_RE.search(content)),
                        "citations": CITE_RE.findall(content),
                    }
                )
            if spec.get("tool_calls_empty"):
                tool_calls = metadata.get("tool_calls")
                checks.append(
                    {
                        "task": task_id,
                        "followup": key,
                        "check": "tool_calls_empty",
                        "pass": not tool_calls,
                        "tool_calls": tool_calls,
                    }
                )

        control_path = HERE / f"{task_id}_control_no_id.json"
        control = json.loads(control_path.read_text(encoding="utf-8"))
        control_content = _response_content(control)
        control_meta = _response_metadata(control)
        checks.append(
            {
                "task": task_id,
                "check": "control_no_id_memory_false_and_answers",
                "pass": (
                    control.get("status_code") == 200
                    and bool(control_content)
                    and control_meta.get("task_memory_used") is False
                ),
                "latency_sec": control.get("latency_sec"),
                "metadata": control_meta,
            }
        )

    failed = [row for row in checks if not row.get("pass")]
    result = {
        "total": len(checks),
        "passed": len(checks) - len(failed),
        "failed": failed,
        "all_pass": not failed,
        "checks": checks,
    }
    (HERE / "verify_result.json").write_text(
        json.dumps(result, ensure_ascii=False, indent=1), encoding="utf-8"
    )
    print(json.dumps({"total": result["total"], "passed": result["passed"], "all_pass": result["all_pass"], "failed": failed}, ensure_ascii=False, indent=1))
    return 0 if not failed else 1


if __name__ == "__main__":
    raise SystemExit(main())
