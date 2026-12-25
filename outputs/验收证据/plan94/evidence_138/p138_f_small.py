# -*- coding: utf-8 -*-
"""plan/94 固定小场景（不调模型）：作用域隔离、过期、冲突、开关关闭。"""
from __future__ import annotations

import asyncio
import json
import os
import sys
from datetime import datetime, timedelta
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "backend"))

from server import task_memory_store as store_mod  # noqa: E402
from gpt_researcher.context.model import Origin, SourceDocument  # noqa: E402
from gpt_researcher.context.research_context import ResearchContext  # noqa: E402
from gpt_researcher.stages.researcher import ResearchConductor  # noqa: E402


def _recent(days: int = 1) -> str:
    return (datetime.now() - timedelta(days=days)).isoformat(timespec="seconds")


def _evidence(cid: int, title: str, text: str, url: str) -> dict:
    return {
        "citation_id": cid,
        "url": url,
        "title": title,
        "text": text,
        "fetched_at": _recent(0),
        "source_research_id": "prev",
    }


class _FakeResearcher:
    def __init__(self, reuse=None, query: str = "query"):
        self.research_context = ResearchContext(core_query=query)
        self.session_reuse = reuse
        self.report_type = "research_report"
        self.query = query


def main() -> int:
    (HERE / "work" / "small").mkdir(parents=True, exist_ok=True)
    store_path = HERE / "work" / "small" / "task_memory.json"
    if store_path.exists():
        store_path.unlink()
    store_mod._default_store = None
    store_mod._default_store_path = None
    os.environ["TASK_MEMORY_STORE_PATH"] = str(store_path)
    os.environ["WORKING_MEMORY_SESSION_REUSE"] = "true"

    store = store_mod.TaskMemoryStore(store_path)

    async def seed() -> None:
        await store.put(
            "r-A1",
            {
                "research_id": "r-A1",
                "session_id": "session-A",
                "saved_at": _recent(1),
                "reuse_evidence": [_evidence(1, "Alpha doc", "alpha beta details", "https://x/A1")],
                "sub_queries": [],
            },
        )
        await store.put(
            "r-B1",
            {
                "research_id": "r-B1",
                "session_id": "session-B",
                "saved_at": _recent(1),
                "reuse_evidence": [_evidence(1, "Beta doc", "beta gamma details", "https://x/B1")],
                "sub_queries": [],
            },
        )
        await store.put(
            "r-old",
            {
                "research_id": "r-old",
                "session_id": "session-old",
                "saved_at": _recent(45),
                "reuse_evidence": [_evidence(1, "Old doc", "old text", "https://x/old")],
                "sub_queries": [],
            },
        )

    asyncio.run(seed())
    checks = []

    resolved_a = asyncio.run(store_mod.resolve_and_build_reuse(session_id="session-A", exclude_research_id="r-new"))
    checks.append(
        {
            "check": "session_scope_isolated",
            "pass": resolved_a["parent_research_id"] == "r-A1"
            and resolved_a["reuse_payload"]["source_research_id"] == "r-A1"
            and all("B" not in str(url) for url in [e["url"] for e in resolved_a["reuse_payload"]["evidence"]]),
            "details": {"parent": resolved_a["parent_research_id"], "evidence_urls": [e["url"] for e in resolved_a["reuse_payload"]["evidence"]]},
        }
    )
    resolved_parent = asyncio.run(
        store_mod.resolve_and_build_reuse(session_id="session-A", parent_research_id="r-B1", exclude_research_id="r-new")
    )
    checks.append(
        {
            "check": "explicit_parent_priority",
            "pass": resolved_parent["parent_research_id"] == "r-B1"
            and resolved_parent["session_id"] == "session-B",
            "details": {"parent": resolved_parent["parent_research_id"], "session": resolved_parent["session_id"]},
        }
    )
    resolved_old = asyncio.run(store_mod.resolve_and_build_reuse(session_id="session-old", exclude_research_id="r-new"))
    checks.append(
        {
            "check": "expired_not_reused",
            "pass": resolved_old["reuse_payload"]["enabled"] is False
            and resolved_old["reuse_payload"]["skipped_reason"] == "expired",
            "details": resolved_old["reuse_payload"].get("skipped_reason"),
        }
    )
    os.environ["WORKING_MEMORY_SESSION_REUSE"] = "false"
    resolved_disabled = asyncio.run(store_mod.resolve_and_build_reuse(session_id="session-A", exclude_research_id="r-new"))
    checks.append(
        {
            "check": "switch_disabled",
            "pass": resolved_disabled["reuse_payload"]["enabled"] is False
            and resolved_disabled["reuse_payload"]["skipped_reason"] == "disabled",
            "details": resolved_disabled["reuse_payload"].get("skipped_reason"),
        }
    )
    os.environ["WORKING_MEMORY_SESSION_REUSE"] = "true"

    # 冲突场景：匹配旧证据的查询 + 不匹配先检索得到同 URL 不同内容的新来源
    reuse_payload = {
        "enabled": True,
        "source_research_id": "prev-1",
        "source_saved_at": _recent(0),
        "skipped_reason": "",
        "evidence": [_evidence(1, "Alpha doc", "alpha beta old capacity", "https://conflict.example/1")],
        "sub_queries": [],
    }
    fake = _FakeResearcher(reuse_payload, query="alpha beta capacity")
    conductor = ResearchConductor(fake)
    calls = []

    async def fake_process(sub_query, scraped_data=None, query_domains=None, **kwargs):
        calls.append(sub_query)
        doc = SourceDocument(
            url="https://conflict.example/1",
            title="Alpha doc",
            content="alpha beta new capacity changed",
            origin=Origin.WEB,
        )
        fake.research_context.observe([doc])
        entry = fake.research_context.begin_sub_query(sub_query)
        fake.research_context.link_evidence(entry.query_id, [doc])
        fake.research_context.finish_sub_query(sub_query, "done")
        return "来源：https://conflict.example/1\n标题：Alpha doc\n内容：alpha beta new capacity changed\n"

    conductor._process_sub_query = fake_process
    results = asyncio.run(
        conductor._collect_sub_query_contexts(
            ["alpha beta capacity", "zzzz unrelated topic"], [], [], ledger_enabled=True
        )
    )
    meta = fake.research_context.reuse_meta or {}
    checks.append(
        {
            "check": "conflict_new_retrieval_wins",
            "pass": len(calls) == 2
            and all("alpha beta old capacity" not in text for text in results)
            and bool(meta.get("conflicts"))
            and not meta.get("reused"),
            "details": {"calls": calls, "conflicts": meta.get("conflicts")},
        }
    )
    failed = [row for row in checks if not row["pass"]]
    out = {"total": len(checks), "passed": len(checks) - len(failed), "all_pass": not failed, "checks": checks}
    (HERE / "small_scenarios.json").write_text(json.dumps(out, ensure_ascii=False, indent=1), encoding="utf-8")
    print(json.dumps(out, ensure_ascii=False, indent=1))
    return 0 if not failed else 1


if __name__ == "__main__":
    raise SystemExit(main())
