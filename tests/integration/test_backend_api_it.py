"""主链路集成测试：真实 FastAPI 应用上的后端接口链路（不连模型、不连外网）。

用 Starlette/FastAPI 的 TestClient 走真实路由与存储实现，覆盖：
健康检查、Agent Discovery、报告增删改查、任务记忆快照写入与同会话复用、
文件上传/列表/删除。数据目录指向临时目录，不污染仓库 data/ 与 outputs/。
"""

from __future__ import annotations

import importlib

import pytest
from fastapi.testclient import TestClient

pytestmark = [pytest.mark.integration]


@pytest.fixture()
def client(tmp_path, monkeypatch):
    monkeypatch.setenv("REPORT_STORE_PATH", str(tmp_path / "reports.json"))
    monkeypatch.setenv("TASK_MEMORY_STORE_PATH", str(tmp_path / "task_memory.json"))
    monkeypatch.setenv("DOC_PATH", str(tmp_path / "docs"))
    (tmp_path / "docs").mkdir()

    import backend.server.app as app_module

    importlib.reload(app_module)
    with TestClient(app_module.app) as test_client:
        yield test_client


def test_health_and_agent_discovery(client):
    resp = client.get("/healthz")
    assert resp.status_code == 200
    assert resp.json() == {"status": "ok"}

    resp = client.get("/.well-known/agent-discovery.json")
    assert resp.status_code == 200
    doc = resp.json()
    endpoints = {service["name"]: service["endpoint"] for service in doc["services"]}
    assert endpoints["research"].endswith("/report/")
    assert endpoints["research_stream"].startswith("ws://")


def test_reports_crud_roundtrip(client):
    created = client.post(
        "/api/reports",
        json={"id": "r-it-1", "question": "问题", "answer": "首版回答", "timestamp": 1},
    )
    assert created.status_code == 200 and created.json()["success"] is True

    fetched = client.get("/api/reports/r-it-1")
    assert fetched.status_code == 200
    assert fetched.json()["report"]["answer"] == "首版回答"

    updated = client.put("/api/reports/r-it-1", json={"answer": "修订回答"})
    assert updated.status_code == 200
    assert client.get("/api/reports/r-it-1").json()["report"]["answer"] == "修订回答"

    listed = client.get("/api/reports")
    assert [item["id"] for item in listed.json()["reports"]] == ["r-it-1"]

    deleted = client.delete("/api/reports/r-it-1")
    assert deleted.status_code == 200
    assert client.get("/api/reports/r-it-1").status_code == 404


def test_task_memory_snapshot_and_session_reuse(client):
    snapshot = {
        "evidence": [
            {
                "citation_id": 1,
                "url": "https://example.test/e1",
                "title": "证据一",
                "excerpt": "第一轮找到的证据摘句",
            }
        ],
        "reuse_evidence": [
            {
                "citation_id": 1,
                "url": "https://example.test/e1",
                "title": "证据一",
                "text": "第一轮找到的证据摘句",
            }
        ],
        "sub_queries": ["子问题一"],
    }
    saved = client.post(
        "/api/task-memory/snapshot",
        json={
            "research_id": "it-round-1",
            "session_id": "it-session-1",
            "snapshot": snapshot,
        },
    )
    assert saved.status_code == 200
    assert saved.json() == {"success": True, "saved": True}

    reuse = client.get("/api/task-memory/reuse", params={"session_id": "it-session-1"})
    assert reuse.status_code == 200
    body = reuse.json()
    assert body["session_id"] == "it-session-1"
    assert body["reuse"]["enabled"] is True
    assert body["reuse"]["source_research_id"] == "it-round-1"
    assert body["reuse"]["evidence"][0]["text"] == "第一轮找到的证据摘句"


def test_upload_list_delete_file(client):
    uploaded = client.post(
        "/upload/",
        files={"file": ("it-note.txt", "集成测试资料正文".encode("utf-8"), "text/plain")},
    )
    assert uploaded.status_code == 200
    assert uploaded.json()["filename"] == "it-note.txt"

    listed = client.get("/files/")
    assert listed.status_code == 200
    assert "it-note.txt" in listed.json()["files"]

    deleted = client.delete("/files/it-note.txt")
    assert deleted.status_code == 200
    assert "it-note.txt" not in client.get("/files/").json()["files"]
