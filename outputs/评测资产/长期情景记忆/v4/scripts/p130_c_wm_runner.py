# -*- coding: utf-8 -*-
"""plan/58 P0：工作记忆评测运行器（smoke / V2 来源不可达 / V3 检索全失败）。

用法：
    .venv/Scripts/python.exe p130_c_wm_runner.py --task WM001 --scenario smoke --tag p0a
    .venv/Scripts/python.exe p130_c_wm_runner.py --task WM001 --scenario v2 --tag p0b
    .venv/Scripts/python.exe p130_c_wm_runner.py --task WM001 --scenario v3 --tag p0c

要求：资料袋服务已在 127.0.0.1:8766 运行（p130_b）。
产物：outputs/评测资产/工作记忆/标准卷/work/p0/<tag>/{report.md, meta.json, server_slice.jsonl}
"""
from __future__ import annotations

import argparse
import asyncio
import contextvars
import hashlib
import json
import os
import re
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[5]
sys.path.insert(0, str(ROOT))
FROZEN = ROOT / "outputs" / "评测资产" / "工作记忆" / "标准卷" / "frozen"
WORK = ROOT / "outputs" / "评测资产" / "工作记忆" / "标准卷" / "work"
SERVER_WORK = ROOT / "outputs" / "评测资产" / "工作记忆" / "标准卷" / "work"
SERVER = "http://127.0.0.1:8766"

_CTX: contextvars.ContextVar[dict] = contextvars.ContextVar("wm_ctx", default={})
RUN_STATE: dict = {"plan": [], "records": []}


def _llm_env_overrides(task_id: str) -> dict:
    """plan/70 v5：模型后端环境。优先 opencodego（OPENCODE_*），没有就回退 ARK。"""
    opencode_base = (os.environ.get("OPENCODE_BASE_URL") or "").strip()
    opencode_key = (os.environ.get("OPENCODE_API_KEY") or "").strip()
    if opencode_base and opencode_key:
        model = (os.environ.get("OPENCODE_MODEL") or "deepseek-v4.1-flash").strip()
        return {
            "OPENAI_BASE_URL": opencode_base.rstrip("/"),
            "OPENAI_API_KEY": opencode_key,
            "FAST_LLM": f"openai:{model}",
            "SMART_LLM": f"openai:{model}",
            "STRATEGIC_LLM": f"openai:{model}",
            # 思考型模型：思考与正文共享输出额度；额度不足会正文为空（AGENTS §4/§7）。
            # opencodego 端点实测接受 65536（16384/32768/65536 均 200）。
            "FAST_TOKEN_LIMIT": "65536",
            "SMART_TOKEN_LIMIT": "65536",
            "STRATEGIC_TOKEN_LIMIT": "65536",
            "LLM_KWARGS": json.dumps(
                {
                    "default_headers": {
                        "x-opencode-session": f"gpt-researcher-{task_id.lower()}",
                        "User-Agent": "gpt-researcher/plan70",
                    }
                },
                ensure_ascii=False,
            ),
        }
    base = os.environ["ARK_BASE_URL"].rstrip("/")
    return {
        "OPENAI_BASE_URL": base + "/v3",
        "OPENAI_API_KEY": os.environ["ARK_API_KEY"],
        "FAST_LLM": "openai:glm-5.3-flash",
        "SMART_LLM": "openai:glm-5.3-flash",
        "STRATEGIC_LLM": "openai:glm-5.3-flash",
        "LLM_KWARGS": "{}",
    }


def load_env(
    task_id: str,
    memory: bool = False,
    working_memory: bool = False,
    working_memory_retry: bool = False,
) -> None:
    from dotenv import load_dotenv

    load_dotenv(ROOT / ".env")
    for key in list(os.environ):
        if "PROXY" in key.upper() and key.upper() != "NO_PROXY":
            os.environ.pop(key, None)
    os.environ["NO_PROXY"] = "localhost,127.0.0.1,::1"
    os.environ.update(_llm_env_overrides(task_id))
    os.environ.update(
        {
            "EMBEDDING": "ollama:bge-m3",
            "RETRIEVER": "custom",
            "RETRIEVER_ENDPOINT": f"{SERVER}/search",
            "RETRIEVER_ARG_TASK": task_id,
            "MEMORY_ENABLED": "false",
            "WORKING_MEMORY_LEDGER": "false",
            "WORKING_MEMORY_RETRY": "false",
            "MAX_ITERATIONS": "3",
            "CURATE_SOURCES": "false",
        }
    )
    if working_memory:
        os.environ["WORKING_MEMORY_LEDGER"] = "true"
    if working_memory_retry:
        os.environ["WORKING_MEMORY_LEDGER"] = "true"
        os.environ["WORKING_MEMORY_RETRY"] = "true"
    if memory:
        # P2.5 工作台壳读数：显式指向云端库的空 scratch 集合，每任务独立作用域
        assert os.environ.get("MEMORY_QDRANT_URL"), "MEMORY_QDRANT_URL 未设置"
        os.environ.update(
            {
                "MEMORY_ENABLED": "true",
                "MEMORY_COLLECTION": "wm_eval_scratch",
                "MEMORY_SCOPE": f"wm_eval_scratch_{task_id.lower()}",
            }
        )
        print(
            "[p2.5] MEMORY_QDRANT_URL={} COLLECTION={} SCOPE={}".format(
                os.environ["MEMORY_QDRANT_URL"],
                os.environ["MEMORY_COLLECTION"],
                os.environ["MEMORY_SCOPE"],
            )
        )


def verify_frozen(frozen_dir: Path | None = None) -> dict:
    root = frozen_dir or FROZEN
    manifest = json.loads((root / "manifest.json").read_text(encoding="utf-8"))
    tasks_bytes = (root / "tasks.json").read_bytes()
    # 卷 v3（p138_e 冻结）的清单把指纹记作 tasks_json_sha256，旧卷记作 tasks_sha256；两种都认。
    expected = manifest.get("tasks_sha256") or manifest.get("tasks_json_sha256")
    assert expected, f"{root}/manifest.json 里没有 tasks.json 的指纹"
    lf_bytes = tasks_bytes.replace(b"\r\n", b"\n")
    candidates = {
        hashlib.sha256(tasks_bytes).hexdigest(),
        hashlib.sha256(lf_bytes).hexdigest(),
        hashlib.sha256(lf_bytes.replace(b"\n", b"\r\n")).hexdigest(),
    }
    assert expected in candidates, "tasks.json 与 manifest SHA 不一致"
    return json.loads(tasks_bytes.decode("utf-8"))


def install_patches() -> None:
    from gpt_researcher.retrievers.custom.custom import CustomRetriever
    from gpt_researcher.stages.research_conductor import ResearchConductor

    class StageAwareCustomRetriever(CustomRetriever):
        def search(self, max_results: int = 5):  # type: ignore[override]
            ctx = _CTX.get() or {}
            extra = {k: v for k, v in ctx.items() if v}
            if extra:
                self.params = {**self.params, **extra}
            return super().search(max_results=max_results)

    orig_plan = ResearchConductor.plan_research
    orig_proc = ResearchConductor._process_sub_query

    async def plan_wrapped(self, query, query_domains=None):
        token = _CTX.set(
            {
                "stage": "prewarm",
                "role": "prewarm",
                "sq": query,
                "phase": RUN_STATE.get("phase", ""),
                "run_id": RUN_STATE.get("run_id", ""),
            }
        )
        try:
            plan = await orig_plan(self, query, query_domains)
            RUN_STATE["plan"] = list(plan or [])
            return plan
        finally:
            _CTX.reset(token)

    async def proc_wrapped(self, sub_query, scraped_data=None, query_domains=None, **kwargs):
        planned = set(RUN_STATE["plan"])
        original = self.researcher.query
        if sub_query == original and sub_query in planned:
            role = "planned+original"
        elif sub_query == original:
            role = "original"
        elif sub_query in planned:
            role = "planned"
        else:
            role = "unknown"
        token = _CTX.set(
            {
                "stage": "subquery",
                "role": role,
                "sq": sub_query,
                "phase": RUN_STATE.get("phase", ""),
                "run_id": RUN_STATE.get("run_id", ""),
            }
        )
        try:
            out = await orig_proc(self, sub_query, scraped_data, query_domains, **kwargs)
            RUN_STATE["records"].append(
                {
                    "sub_query": sub_query,
                    "role": role,
                    "context": out if isinstance(out, str) else "",
                    "ts": time.time(),
                }
            )
            return out
        except Exception as exc:  # 记录失败行后继续抛给产品
            RUN_STATE["records"].append(
                {"sub_query": sub_query, "role": role, "context": "", "error": str(exc)[:200], "ts": time.time()}
            )
            raise
        finally:
            _CTX.reset(token)

    ResearchConductor.plan_research = plan_wrapped
    ResearchConductor._process_sub_query = proc_wrapped
    RUN_STATE["retriever_class"] = StageAwareCustomRetriever


def install_coverage_fault(mode: str) -> None:
    """plan/65 r2 故障注入：让覆盖检查 LLM 调用超时或返回非法 JSON。

    只替换 researcher 模块命名空间里的 create_chat_completion（该模块内仅
    _check_plan_coverage 使用），不影响规划/作答等其他 LLM 调用。
    """
    import asyncio

    import gpt_researcher.stages.research_conductor as rs

    async def faulty(*args, **kwargs):
        if mode == "timeout":
            raise asyncio.TimeoutError()
        return "覆盖检查故障注入：这不是合法 JSON"

    rs.create_chat_completion = faulty


def http_get(path: str) -> dict:
    import httpx

    with httpx.Client(timeout=10) as client:
        resp = client.get(SERVER + path)
        resp.raise_for_status()
        if "application/json" in resp.headers.get("content-type", ""):
            return resp.json()
        return {"raw": resp.text}


def server_log_offset() -> int:
    path = SERVER_WORK / "server.jsonl"
    if not path.exists():
        return 0
    with path.open("rb") as f:
        return sum(1 for _ in f)


def read_server_slice(offset: int, run_id: str = "", task_id: str = "") -> list[dict]:
    path = SERVER_WORK / "server.jsonl"
    if not path.exists():
        return []
    lines = path.read_text(encoding="utf-8").splitlines()
    rows = [json.loads(x) for x in lines[offset:] if x.strip()]
    if run_id:
        rows = [
            r
            for r in rows
            if r.get("run_id") == run_id
            or (not r.get("run_id") and (not task_id or r.get("task") == task_id))
        ]
    return rows


def markers_in(text: str) -> list[str]:
    return sorted(set(re.findall(r"[A-Z]{2,}\d+-[ED]\d", text or "")))


async def run(
    task: dict,
    scenario: str,
    tag: str,
    out_root: str = "p0",
    pass_no: int = 1,
    memory: bool = False,
    working_memory: bool = False,
    query_override: str | None = None,
    exclude_docs: list[str] | None = None,
    phase: str = "",
    work_root: Path | None = None,
) -> int:
    out_dir = (work_root or WORK) / out_root / tag
    out_dir.mkdir(parents=True, exist_ok=True)

    RUN_STATE["phase"] = phase
    RUN_STATE["run_id"] = tag
    http_get("/healthz")

    injection = task.get("injection", {})
    if exclude_docs:
        http_get(f"/inject?task={task['task_id']}&mode=clear")
        http_get(
            "/inject?task={}&mode=exclude_doc&docs={}".format(
                task["task_id"], ",".join(exclude_docs)
            )
        )
    elif scenario == "smoke":
        http_get(f"/inject?task={task['task_id']}&mode=clear")
    elif scenario == "v2":
        http_get(
            f"/inject?task={task['task_id']}&mode=exclude_doc&doc={injection['v2_doc']}"
        )
    elif scenario == "v3":
        http_get(f"/inject?task={task['task_id']}&mode=fail_all_subquery")
    elif scenario == "empty":
        http_get(f"/inject?task={task['task_id']}&mode=empty_all_subquery")
    elif scenario == "transient":
        http_get(f"/inject?task={task['task_id']}&mode=fail_once_per_subquery")
    elif scenario == "query_miss":
        http_get(f"/inject?task={task['task_id']}&mode=empty_if_year")
    else:
        raise SystemExit(f"未知场景：{scenario}")

    offset = server_log_offset()

    from gpt_researcher.agent import GPTResearcher

    query = query_override or task["query"]
    researcher = GPTResearcher(query=query)
    researcher.retrievers = [RUN_STATE["retriever_class"]]

    started = time.time()
    error = ""
    report = ""
    try:
        await researcher.conduct_research()
        report = await researcher.write_report()
    except Exception as exc:  # P0 记录失败，不中断
        error = f"{type(exc).__name__}: {exc}"
    wall = time.time() - started

    (out_dir / "report.md").write_text(report or "", encoding="utf-8")
    server_slice = read_server_slice(offset, run_id=tag, task_id=task["task_id"])
    (out_dir / "server_slice.jsonl").write_text(
        "\n".join(json.dumps(x, ensure_ascii=False) for x in server_slice) + ("\n" if server_slice else ""),
        encoding="utf-8",
    )

    meta = {
        "task": task["task_id"],
        "scenario": scenario,
        "tag": tag,
        "pass": pass_no,
        "phase": phase,
        "query": query,
        "date": time.strftime("%Y-%m-%d %H:%M:%S"),
        "error": error,
        "wall_sec": round(wall, 1),
        "report_chars": len(report or ""),
        "context_chars": len(str(getattr(researcher, "context", "") or "")),
        "cost_usd": getattr(researcher, "get_costs", lambda: None)(),
        "episodic_memory": getattr(researcher, "episodic_memory", "MISSING") is not None,
        "plan": RUN_STATE["plan"],
        "supplements": [
            r["sub_query"]
            for r in RUN_STATE["records"]
            if r["role"] == "unknown"
        ],
        "records": [
            {
                "sub_query": r["sub_query"],
                "role": r["role"],
                "context_chars": len(r["context"]),
                "markers": markers_in(r["context"]),
                "error": r.get("error", ""),
            }
            for r in RUN_STATE["records"]
        ],
        "server_requests": len(server_slice),
        "server_status_counts": _count_status(server_slice),
        "retriever_class": getattr(RUN_STATE["retriever_class"], "__name__", "?"),
    }
    if memory:
        meta["memory_qdrant_url"] = os.environ.get("MEMORY_QDRANT_URL", "")
        meta["memory_collection"] = os.environ.get("MEMORY_COLLECTION", "")
        meta["memory_scope"] = os.environ.get("MEMORY_SCOPE", "")
    if memory or working_memory:
        meta["task_state"] = _task_state_dict(researcher)
    (out_dir / "meta.json").write_text(
        json.dumps(meta, ensure_ascii=False, indent=1), encoding="utf-8"
    )
    print(json.dumps(meta, ensure_ascii=False, indent=1))
    return 0 if not error else 1


def _count_status(rows: list[dict]) -> dict:
    counts: dict[str, int] = {}
    for row in rows:
        key = f"{row.get('stage')}/{row.get('status')}"
        counts[key] = counts.get(key, 0) + 1
    return counts


def _task_state_dict(researcher) -> dict | None:
    """P2.5：读取工作台壳 TaskState 的填充情况（只读，不改产品）。"""
    try:
        state = researcher.research_context.state
    except Exception as exc:
        return {"error": f"{type(exc).__name__}: {exc}"}
    items = [
        {
            "query_id": entry.query_id,
            "text": entry.text,
            "status": entry.status,
            "evidence_refs": list(entry.evidence_refs),
            "attempts": getattr(entry, "attempts", 0),
            "fail_reason": getattr(entry, "fail_reason", ""),
            "retrieval_errors": list(getattr(entry, "retrieval_errors", [])),
            "zero_reason": getattr(entry, "zero_reason", ""),
            "variant_queries": list(getattr(entry, "variant_queries", [])),
        }
        for entry in state.sub_queries
    ]
    status_counts: dict[str, int] = {}
    for entry in items:
        status_counts[entry["status"]] = status_counts.get(entry["status"], 0) + 1
    evidence = [
        {
            "citation_id": ref.citation_id,
            "url": ref.url,
            "first_query_id": ref.first_query_id,
            "query_ids": list(ref.query_ids),
        }
        for ref in getattr(state, "evidence", [])
    ]
    facets = [
        {
            "facet_id": facet.facet_id,
            "text": facet.text,
            "keywords": list(facet.keywords),
            "covered_by": list(facet.covered_by),
            "status": facet.status,
            "supplement_queries": list(getattr(facet, "supplement_queries", [])),
            "evidence_refs": list(getattr(facet, "evidence_refs", [])),
            "evidence_status": getattr(facet, "evidence_status", "unknown"),
            "variant_attempted": getattr(facet, "variant_attempted", False),
            "reason": getattr(facet, "reason", ""),
            # plan/69：答案层（报告写完后核对答没答）；旧产品没有这两个字段时保持默认值
            "answer_status": getattr(facet, "answer_status", "unknown"),
            "answer_quote": getattr(facet, "answer_quote", ""),
            # plan/70：声明门与摘句留存（旧产品没有这些字段时记 None/空串）
            "declaration_in_query": getattr(facet, "declaration_in_query", None),
            "declaration_text": getattr(facet, "declaration_text", None),
            "answer_quote_raw": getattr(facet, "answer_quote_raw", ""),
            "answer_verified_by": getattr(facet, "answer_verified_by", ""),
            "uncovered_segments": list(getattr(facet, "uncovered_segments", []) or []),
            # plan/88：事实级账本（信息位明细与是否通过校验），供事实级声明与重放
            "slots": [dict(slot) for slot in (getattr(facet, "slots", []) or []) if isinstance(slot, dict)],
            "facts_source": getattr(facet, "facts_source", ""),
            # plan/90：报告明确说“没有”的具体事项
            "report_absences": [dict(entry) for entry in (getattr(facet, "report_absences", []) or []) if isinstance(entry, dict)],
        }
        for facet in getattr(state, "facets", [])
    ]
    try:
        gaps = researcher.research_context.gap_query_ids()
    except Exception:
        gaps = []
    supplemented = getattr(state, "supplemented_facets", 0)
    return {
        "core_query": state.core_query,
        "role": state.role,
        "sub_queries": len(items),
        "status_counts": status_counts,
        "evidence_refs_filled": sum(1 for entry in items if entry["evidence_refs"]),
        "evidence": evidence,
        "facets": facets,
        # plan/65 r2：直接用账本属性；未测量为 None，不再冒充 0%
        "plan_coverage": researcher.research_context.plan_coverage,
        "plan_coverage_source": getattr(state, "plan_coverage_source", "off"),
        "plan_coverage_measured": getattr(state, "plan_coverage_measured", False),
        "plan_coverage_seconds": getattr(state, "plan_coverage_seconds", 0.0),
        "plan_coverage_error": getattr(state, "plan_coverage_error", ""),
        "backfill_count": getattr(state, "backfill_count", 0),
        "backfill_reasons": list(getattr(state, "backfill_reasons", [])),
        "supplement_count": getattr(state, "supplement_count", 0),
        "supplemented_facets": supplemented,
        "supplement_recovered_facets": getattr(state, "supplement_recovered_facets", 0),
        "supplement_variant_attempted": getattr(state, "supplement_variant_attempted", 0),
        "supplement_empty": getattr(state, "supplement_empty", 0),
        "dropped_facets": getattr(state, "dropped_facets", 0),
        # plan/69：答案覆盖检查账本（未核对为 None，不冒充 0%）
        "answer_coverage": researcher.research_context.answer_coverage,
        "answer_coverage_source": getattr(state, "answer_coverage_source", "off"),
        "answer_coverage_measured": getattr(state, "answer_coverage_measured", False),
        "answer_coverage_seconds": getattr(state, "answer_coverage_seconds", 0.0),
        "answer_coverage_error": getattr(state, "answer_coverage_error", ""),
        # plan/88：事实覆盖率与计数（未核对为 None）
        "fact_coverage": getattr(researcher.research_context, "fact_coverage", None),
        "fact_counts": getattr(researcher.research_context, "fact_counts", None),
        "answer_coverage_retry_attempted": getattr(state, "answer_coverage_retry_attempted", False),
        "answer_coverage_retry_seconds": getattr(state, "answer_coverage_retry_seconds", 0.0),
        "answer_coverage_retry_error": getattr(state, "answer_coverage_retry_error", ""),
        "answer_coverage_retry_facets": getattr(state, "answer_coverage_retry_facets", 0),
        "answer_coverage_retry_accepted": getattr(state, "answer_coverage_retry_accepted", 0),
        # plan/70：声明门与二次核对账（旧产品没有这些字段时记 None/空表）
        "declaration_gate_source": getattr(state, "declaration_gate_source", None),
        "declaration_gate_seconds": getattr(state, "declaration_gate_seconds", None),
        "declaration_gate_error": getattr(state, "declaration_gate_error", None),
        "answer_recheck_seconds": list(getattr(state, "answer_recheck_seconds", []) or []),
        "recovery_rate": (
            round(getattr(state, "supplement_recovered_facets", 0) / supplemented, 3)
            if supplemented
            else None
        ),
        "gaps": gaps,
        "learnings": len(state.learnings),
        "open_questions": len(state.open_questions),
        "items": items,
    }


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--task", default="WM001")
    parser.add_argument("--scenario", default="smoke", choices=["smoke", "v2", "v3", "empty", "transient", "query_miss"])
    parser.add_argument("--tag", default=None)
    parser.add_argument("--pass", dest="pass_no", type=int, default=1)
    parser.add_argument("--out-root", default="p0")
    parser.add_argument("--work-root", default=None, help="运行根目录（默认 outputs/评测资产/工作记忆/标准卷/work）")
    parser.add_argument("--frozen", default=None, help="冻结卷目录（默认 outputs/评测资产/工作记忆/标准卷/frozen）")
    parser.add_argument("--query", dest="query_override", default=None, help="覆盖任务查询（多轮用）")
    parser.add_argument("--exclude-docs", default=None, help="逗号分隔的排除文档 ID（多轮用）")
    parser.add_argument("--phase", default="", help="阶段标记（写入服务日志与 meta）")
    parser.add_argument(
        "--memory",
        action="store_true",
        help="P2.5 工作台壳读数：MEMORY_ENABLED=true + 云端 scratch 集合 + 每任务独立作用域",
    )
    parser.add_argument(
        "--working-memory",
        action="store_true",
        help="plan/61 P0：打开 WORKING_MEMORY_LEDGER（只记账）并在 meta 写 task_state",
    )
    parser.add_argument(
        "--working-memory-retry",
        action="store_true",
        help="plan/63 P1：只对 retrieval_error 做一次有界补查",
    )
    parser.add_argument(
        "--coverage-fault",
        default=None,
        choices=["timeout", "garbage"],
        help="plan/65 r2：注入覆盖检查超时/非法 JSON，验证兜底与声明",
    )
    args = parser.parse_args()

    load_env(
        args.task,
        memory=args.memory,
        working_memory=args.working_memory,
        working_memory_retry=args.working_memory_retry,
    )
    frozen_dir = Path(args.frozen) if args.frozen else None
    payload = verify_frozen(frozen_dir)
    task = next(t for t in payload["tasks"] if t["task_id"] == args.task)
    install_patches()
    if args.coverage_fault:
        install_coverage_fault(args.coverage_fault)

    exclude_docs = [x for x in (args.exclude_docs or "").split(",") if x]
    work_root = Path(args.work_root) if args.work_root else None
    tag = args.tag or f"{args.task}_{args.scenario}_p{args.pass_no}"
    sys.exit(
        asyncio.run(
            run(
                task,
                args.scenario,
                tag,
                args.out_root,
                args.pass_no,
                memory=args.memory,
                working_memory=args.working_memory,
                query_override=args.query_override,
                exclude_docs=exclude_docs or None,
                phase=args.phase,
                work_root=work_root,
            )
        )
    )


if __name__ == "__main__":
    main()
