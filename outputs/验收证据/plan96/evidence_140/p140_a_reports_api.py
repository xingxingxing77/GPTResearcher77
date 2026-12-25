# -*- coding: utf-8 -*-
"""plan/96：后端 /api/reports 字段透传接口单测（进程内 ASGI，无额外模型调用）。

覆盖：新建报告保存 session_id / parent_research_id、读取原样返回、
旧报告缺字段可读、PUT 只更新答案时保留字段、PUT 更新父研究编号、空串不写入。
"""
from __future__ import annotations

import asyncio
import json
import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
HERE = Path(__file__).resolve().parent
WORK = HERE / "work"


def main() -> int:
    WORK.mkdir(parents=True, exist_ok=True)
    store_path = WORK / "api_reports.json"
    if store_path.exists():
        store_path.unlink()
    os.environ["REPORT_STORE_PATH"] = str(store_path)
    os.environ["NO_PROXY"] = "localhost,127.0.0.1,::1"
    sys.path.insert(0, str(ROOT))

    import httpx
    from backend.server.app import app

    async def run() -> dict:
        transport = httpx.ASGITransport(app=app)
        checks: list[dict] = []
        async with httpx.AsyncClient(transport=transport, base_url="http://plan96.local") as client:
            response = await client.post(
                "/api/reports",
                json={
                    "id": "r-continued",
                    "question": "继续研究",
                    "answer": "报告正文",
                    "orderedData": [],
                    "chatMessages": [],
                    "report_type": "research_report",
                    "session_id": "session-1",
                    "parent_research_id": "r-parent",
                },
            )
            created = response.json()
            fetched = (await client.get("/api/reports/r-continued")).json().get("report") or {}
            checks.append(
                {
                    "check": "post_preserves_session_and_parent_fields",
                    "pass": response.status_code == 200
                    and created.get("success") is True
                    and fetched.get("session_id") == "session-1"
                    and fetched.get("parent_research_id") == "r-parent",
                    "details": {
                        "status_code": response.status_code,
                        "created": created,
                        "session_id": fetched.get("session_id"),
                        "parent_research_id": fetched.get("parent_research_id"),
                    },
                }
            )

            old_resp = await client.post(
                "/api/reports",
                json={
                    "id": "r-legacy",
                    "question": "旧报告",
                    "answer": "旧正文",
                    "orderedData": [],
                    "chatMessages": [],
                },
            )
            old_report = (await client.get("/api/reports/r-legacy")).json().get("report") or {}
            checks.append(
                {
                    "check": "legacy_report_without_fields_readable",
                    "pass": old_resp.status_code == 200
                    and old_report.get("id") == "r-legacy"
                    and "session_id" not in old_report
                    and "parent_research_id" not in old_report,
                    "details": {
                        "status_code": old_resp.status_code,
                        "legacy_keys": sorted(old_report.keys()),
                    },
                }
            )

            put_answer = await client.put(
                "/api/reports/r-continued",
                json={"answer": "更新后的正文", "orderedData": []},
            )
            after_put = (await client.get("/api/reports/r-continued")).json().get("report") or {}
            checks.append(
                {
                    "check": "put_answer_update_keeps_session_fields",
                    "pass": put_answer.status_code == 200
                    and after_put.get("answer") == "更新后的正文"
                    and after_put.get("session_id") == "session-1"
                    and after_put.get("parent_research_id") == "r-parent",
                    "details": {
                        "status_code": put_answer.status_code,
                        "session_id": after_put.get("session_id"),
                        "parent_research_id": after_put.get("parent_research_id"),
                    },
                }
            )

            put_parent = await client.put(
                "/api/reports/r-continued",
                json={"session_id": "session-1", "parent_research_id": "r-parent-2"},
            )
            after_parent = (await client.get("/api/reports/r-continued")).json().get("report") or {}
            checks.append(
                {
                    "check": "put_updates_parent_research_id",
                    "pass": put_parent.status_code == 200
                    and after_parent.get("parent_research_id") == "r-parent-2",
                    "details": {
                        "status_code": put_parent.status_code,
                        "parent_research_id": after_parent.get("parent_research_id"),
                    },
                }
            )

            await client.post(
                "/api/reports",
                json={
                    "id": "r-empty-session",
                    "question": "空会话编号",
                    "answer": "正文",
                    "orderedData": [],
                    "chatMessages": [],
                    "session_id": "",
                    "parent_research_id": "",
                },
            )
            empty_report = (await client.get("/api/reports/r-empty-session")).json().get("report") or {}
            checks.append(
                {
                    "check": "blank_session_fields_not_written",
                    "pass": "session_id" not in empty_report and "parent_research_id" not in empty_report,
                    "details": {"keys": sorted(empty_report.keys())},
                }
            )

            listed = (await client.get("/api/reports?report_ids=r-continued,r-legacy")).json().get("reports") or []
            by_id = {item.get("id"): item for item in listed}
            checks.append(
                {
                    "check": "list_reports_preserves_fields",
                    "pass": by_id.get("r-continued", {}).get("session_id") == "session-1"
                    and by_id.get("r-continued", {}).get("parent_research_id") == "r-parent-2"
                    and "session_id" not in by_id.get("r-legacy", {}),
                    "details": {
                        "ids": list(by_id.keys()),
                        "continued": {
                            "session_id": by_id.get("r-continued", {}).get("session_id"),
                            "parent_research_id": by_id.get("r-continued", {}).get("parent_research_id"),
                        },
                    },
                }
            )
        return {
            "total": len(checks),
            "passed": sum(1 for item in checks if item["pass"]),
            "failed": [item["check"] for item in checks if not item["pass"]],
            "all_pass": all(item["pass"] for item in checks),
            "checks": checks,
        }

    result = asyncio.run(run())
    (HERE / "reports_api_result.json").write_text(
        json.dumps(result, ensure_ascii=False, indent=1), encoding="utf-8"
    )
    print(json.dumps(result, ensure_ascii=False, indent=1))
    return 0 if result["all_pass"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
