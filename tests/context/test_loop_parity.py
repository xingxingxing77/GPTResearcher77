"""计划 106：循环对拍（loop_golden）——改动前的基线录制与常态比对。

六个场景（见方案/智能体循环与工具调用层重构/03-执行约定 第 5.3 节）：
retrieval_error / no_evidence / weak_evidence / llm_rewrite / session_reuse / memory_on。

录制（在改动前的提交上，只写 tests/fixtures/loop_golden/）：
    GPT_RECORD_GOLDEN=1 python -m pytest tests/context/test_loop_parity.py -q
比对：
    python -m pytest tests/context/test_loop_parity.py -q
"""

from __future__ import annotations

import random
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent))

from golden_harness import (  # noqa: E402
    FakeEmbeddings,
    FakeEpisodicMemoryManager,
    FakeRetriever,
    FakeWebSocket,
    LOOP_FIXTURE_DIR,
    LoopFakeRetriever,
    RANDOM_SEED,
    SHARED_URL,
    SUB_QUERIES,
    build_web_researcher,
    context_snapshot,
    install_fake_llm,
    json_log_snapshot,
    ledger_snapshot,
    make_memory_documents,
    normalize_snapshot,
    record_or_compare,
    report_snapshot,
    reset_loop_fakes,
    websocket_snapshot,
)
from gpt_researcher.events import (  # noqa: E402
    WebSocketSink,
    bind_event_bus,
    new_event_bus,
    reset_event_bus,
)
from gpt_researcher.utils.logging_config import (  # noqa: E402
    JSONResearchHandler,
    reset_task_json_handler,
    set_task_json_handler,
)

SCENARIOS = (
    "retrieval_error",
    "no_evidence",
    "weak_evidence",
    "llm_rewrite",
    "session_reuse",
    "memory_on",
    "shared_url",
    "role_selection",
    "answer_gap_rewrite",
    "answer_gap_search",
)

_REUSE_PAYLOAD = {
    "enabled": True,
    "source_research_id": "prev-run",
    "source_saved_at": "2999-01-01T00:00:00",
    "evidence": [
        {
            "citation_id": 1,
            "url": "https://docs.example.com/reused-1",
            "title": "复用证据：对拍夹具设计与契约测试实践",
            "text": "上一轮整理的资料：对拍夹具设计与契约测试实践的具体做法。",
            "fetched_at": "2999-01-01T00:00:00",
        }
    ],
    "sub_queries": [
        {"text": SUB_QUERIES[0], "evidence_refs": [1]},
        {"text": SUB_QUERIES[1], "evidence_refs": [1]},
    ],
}


def _configure_scenario(scenario: str) -> dict | None:
    """按场景设置假检索器 / 假嵌入；返回要传给研究者的 session_reuse。"""
    if scenario == "retrieval_error":
        FakeRetriever.outcome_for_query = {SUB_QUERIES[0]: ["failed", "ok"]}
    elif scenario == "no_evidence":
        FakeRetriever.outcome_for_query = {SUB_QUERIES[0]: "empty"}
        FakeEmbeddings.overrides = {SUB_QUERIES[0]: [0.0, 0.0, 1.0, 0.0, 0.0, 0.0, 0.0, 0.0]}
    elif scenario == "weak_evidence":
        FakeEmbeddings.overrides = {SUB_QUERIES[0]: [0.0, 0.0, 1.0, 0.0, 0.0, 0.0, 0.0, 0.0]}
    elif scenario == "llm_rewrite":
        FakeRetriever.outcome_for_query = {SUB_QUERIES[0]: "empty"}
        FakeRetriever.results_per_query["改写查询甲"] = [
            {"href": "https://docs.example.com/golden-1", "title": "对拍夹具设计指南"}
        ]
        FakeEmbeddings.overrides = {
            SUB_QUERIES[0]: [1.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0],
            "https://docs.example.com/golden-1": [1.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0],
        }
    elif scenario == "shared_url":
        FakeRetriever.results_per_query[SUB_QUERIES[0]] = [
            {"href": SHARED_URL, "title": "共用资料：对拍夹具与契约测试"},
            {"href": "https://docs.example.com/golden-2", "title": "确定性测试要点"},
        ]
        FakeRetriever.results_per_query[SUB_QUERIES[1]] = [
            {"href": SHARED_URL, "title": "共用资料：对拍夹具与契约测试"},
            {"href": "https://docs.example.com/golden-3", "title": "契约测试实践"},
        ]
    elif scenario == "session_reuse":
        FakeEmbeddings.overrides = {
            SUB_QUERIES[0]: [1.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0],
            "https://docs.example.com/reused-1": [1.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0],
        }
        return _REUSE_PAYLOAD
    elif scenario == "answer_gap_search":
        FakeRetriever.outcome_for_query = {SUB_QUERIES[0]: "failed"}
    return None


async def _run_scenario(monkeypatch, tmp_path, scenario: str, *, answer_gap_closure: bool = False, role_selection: bool = True) -> dict:
    monkeypatch.setenv("MEMORY_ENABLED", "false")
    monkeypatch.setenv("TAVILY_API_KEY", "")
    # 计划 117：对拍基线是“答案缺口闭环开关关闭”的表现；打开时的预期差异由单独用例验证。
    monkeypatch.setenv("ANSWER_GAP_CLOSURE", "true" if answer_gap_closure else "false")
    # 计划 116 阶段二 A：对拍基线保持“选角色开关打开”的旧行为；关闭时的预期差异由单独用例验证。
    monkeypatch.setenv("ROLE_SELECTION", "on" if role_selection else "off")
    random.seed(RANDOM_SEED)
    reset_loop_fakes()
    import golden_harness as _gh

    _gh.LOOP_ACTIVE_SCENARIO = scenario
    install_fake_llm(monkeypatch)
    session_reuse = _configure_scenario(scenario)
    ws = FakeWebSocket()
    handler = JSONResearchHandler(str(tmp_path / f"{scenario}.json"))
    bus = new_event_bus(task_id=scenario)
    sink = WebSocketSink(ws.send_json, verbose=True)
    bus.attach(sink)
    bus_token = bind_event_bus(bus)
    token = set_task_json_handler(handler)
    try:
        researcher = build_web_researcher(
            monkeypatch,
            short_content=False,
            websocket=ws,
            verbose=True,
            session_reuse=session_reuse,
            **({"agent": None, "role": None} if scenario == "role_selection" else {}),
        )
        researcher.retrievers = [LoopFakeRetriever]
        if scenario == "memory_on":
            researcher.episodic_memory = FakeEpisodicMemoryManager(make_memory_documents())
        context = await researcher.conduct_research()
        report = await researcher.write_report()
        await sink.drain()
        if scenario == "memory_on":
            assert len(researcher.episodic_memory.writes) == 1
            assert researcher.episodic_memory.queries == ["上下文管理重构的验收方法有哪些？"]
        return {
            "context": normalize_snapshot(context_snapshot(researcher)),
            "ledger": normalize_snapshot(ledger_snapshot(researcher)),
            "report": normalize_snapshot(report_snapshot(report)),
            "websocket": normalize_snapshot(websocket_snapshot(ws)),
            "log": normalize_snapshot(json_log_snapshot(handler)),
        }
    finally:
        sink.flush()
        reset_event_bus(bus_token)
        reset_task_json_handler(token)
        import golden_harness as _gh

        _gh.LOOP_ACTIVE_SCENARIO = ""
        _gh.LOOP_ANSWER_CHECK_CALLS.clear()
        _gh.FakeEmbeddings.overrides = {}
        _gh.FakeRetriever.outcome_for_query = {}


_DOC_SCENARIOS = {
    # 计划 111 改了共用链接的行为；这里录的是改动前“谁先搜到归谁”的档案，
    # 只作旧行为存档（改动后行为由 tests/stages/test_shared_fetch_flow.py 验证）。
    "shared_url",
}


def _check_or_record(scenario: str, snapshots: dict) -> None:
    mode = "doc" if scenario in _DOC_SCENARIOS else "parity"
    for part in ("context", "ledger", "report", "websocket", "log"):
        record_or_compare(
            f"{scenario}.{part}",
            snapshots[part],
            mode=mode,
            fixtures_dir=LOOP_FIXTURE_DIR,
        )


@pytest.mark.asyncio
@pytest.mark.parametrize("scenario", SCENARIOS)
async def test_loop_parity(monkeypatch, tmp_path, scenario):
    snapshots = await _run_scenario(monkeypatch, tmp_path, scenario)
    _check_or_record(scenario, snapshots)


# ============================================================================
# 计划 117：答案缺口闭环打开时，两个新增场景只差第 3 节列出的预期之处
# ============================================================================

def _load_golden(scenario: str, part: str):
    import json

    path = LOOP_FIXTURE_DIR / f"{scenario}.{part}.json"
    return json.loads(path.read_text(encoding="utf-8"))


@pytest.mark.asyncio
async def test_answer_gap_rewrite_with_closure_on_matches_expected_differences(monkeypatch, tmp_path):
    snapshots = await _run_scenario(monkeypatch, tmp_path, "answer_gap_rewrite", answer_gap_closure=True)
    # 其他部分与开关关闭基线逐字节相同
    assert snapshots["context"] == _load_golden("answer_gap_rewrite", "context")
    # 账本：答案层变成第二稿的核对结果，闭环记录写明交付第二稿
    ledger = snapshots["ledger"]
    assert ledger["answer_coverage"] == 1.0
    assert [f["answer_status"] for f in ledger["facets"]] == ["answered", "answered"]
    closure = ledger["task_memory"]["answer_gap_closure"]
    assert closure["triggered"] is True and closure["delivered"] == "second"
    assert closure["kinds"]["rewrite_only"] == [2]
    assert closure["answered_before"] == 1 and closure["answered_after"] == 2
    # 报告：第二稿被交付
    assert "补充说明：无。" in snapshots["report"]
    # 前端消息：多一条“正在补写”和一条定稿替换
    golden_ws = _load_golden("answer_gap_rewrite", "websocket")
    assert len(snapshots["websocket"]) == len(golden_ws) + 2
    extras = [m for m in snapshots["websocket"] if m not in golden_ws]
    assert [m["type"] for m in extras] == ["logs", "report_complete"]
    assert extras[0]["content"] == "closure"
    assert extras[1]["output"] == snapshots["report"]
    # 其余部分：日志事件允许新增进度消息，原有步骤事件与结构仍在
    golden_log = _load_golden("answer_gap_rewrite", "log")
    assert set(snapshots["log"].keys()) == set(golden_log.keys())
    assert snapshots["log"]["content"]["query"] == golden_log["content"]["query"]
    assert len(snapshots["log"]["events"]) > len(golden_log["events"])


@pytest.mark.asyncio
async def test_answer_gap_search_with_closure_on_matches_expected_differences(monkeypatch, tmp_path):
    snapshots = await _run_scenario(monkeypatch, tmp_path, "answer_gap_search", answer_gap_closure=True)
    assert snapshots["context"] == _load_golden("answer_gap_search", "context")
    assert snapshots["report"] == _load_golden("answer_gap_search", "report")
    ledger = snapshots["ledger"]
    closure = ledger["task_memory"]["answer_gap_closure"]
    assert closure["triggered"] is True and closure["delivered"] == "first"
    assert closure["kinds"]["research_then_rewrite"] == [1]
    assert closure["searched"] == ["对拍夹具设计"]
    facet1 = ledger["facets"][0]
    assert facet1["supplement_queries"] == ["对拍夹具设计"]
    # 前端消息：多一条“正在补写”和一次补查子查询事件
    golden_ws = _load_golden("answer_gap_search", "websocket")
    assert len(snapshots["websocket"]) > len(golden_ws)
    contents = [m.get("content") for m in snapshots["websocket"]]
    assert contents.count("closure") == 1
    assert "running_subquery_research" in contents


# ============================================================================
# 计划 116 阶段二 A：选角色开关关闭（默认）时，只差预期之处
# ============================================================================

@pytest.mark.asyncio
async def test_role_selection_switch_off_matches_expected_differences(monkeypatch, tmp_path):
    snapshots = await _run_scenario(monkeypatch, tmp_path, "role_selection", role_selection=False)
    # 上下文、账本、报告与旧基线逐字节相同
    assert snapshots["context"] == _load_golden("role_selection", "context")
    assert snapshots["ledger"] == _load_golden("role_selection", "ledger")
    assert snapshots["report"] == _load_golden("role_selection", "report")
    # 前端消息：只差 agent_generated（固定名称替代模型选出的“研究员”，且不再等并行选角）
    # 与费用行（少一次选角模型调用）
    golden_ws = _load_golden("role_selection", "websocket")
    assert len(snapshots["websocket"]) == len(golden_ws)
    ws_by_content = {m.get("content"): m for m in snapshots["websocket"]}
    assert ws_by_content["agent_generated"]["output"] == "默认智能体"
    # 其余消息序列和内容一致（去掉 agent_generated 与费用行后逐项相同）
    def _strip(payload):
        out = []
        for m in payload:
            if m.get("content") in ("agent_generated", "research_step_finalized"):
                continue
            out.append(m)
        return out
    assert _strip(snapshots["websocket"]) == _strip(golden_ws)
    # 日志：成本因少了选角调用而降低；其余内容不变
    golden_log = _load_golden("role_selection", "log")
    assert snapshots["log"]["content"]["costs"] < golden_log["content"]["costs"]
    assert snapshots["log"]["content"]["report"] == golden_log["content"]["report"]
    assert len(snapshots["log"]["events"]) == len(golden_log["events"])
