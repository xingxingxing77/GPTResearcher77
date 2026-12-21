"""计划 118 任务 1：多智能体整图对拍夹具（假模型、假研究、假网页套接字）。"""

from __future__ import annotations

import json
import os
from pathlib import Path
from types import SimpleNamespace

import pytest

from multi_agents.agents import fact_checker as fact_checker_mod
from multi_agents.agents import editor as editor_mod
from multi_agents.agents import orchestrator as orchestrator_mod
from multi_agents.agents import researcher as researcher_mod
from multi_agents.agents import reviewer as reviewer_mod
from multi_agents.agents import reviser as reviser_mod
from multi_agents.agents import visualizer as visualizer_mod
from multi_agents.agents import writer as writer_mod
from multi_agents.agents.human import HumanAgent

GOLDEN_DIR = Path(__file__).resolve().parents[1] / "fixtures" / "multi_agent_golden"


class FakeWebSocket:
    def __init__(self):
        self.payloads: list[dict] = []

    async def send_json(self, payload: dict) -> None:
        self.payloads.append(payload)


def _sections_for(scenario: str) -> list[str]:
    if scenario == "single":
        return ["第一章"]
    return ["第一章", "第二章", "第三章"]


def make_fake_call_model(scenario: str, *, outcomes: bool = False):
    state = {"reviewed_first": False, "plan_calls": 0}

    def _wrap(response, *, response_format=None):
        if outcomes:
            from gpt_researcher.tools.model_gateway import ModelOutcome

            if response_format == "json":
                return ModelOutcome(
                    ok=True,
                    text=json.dumps(response, ensure_ascii=False),
                    data=response,
                )
            return ModelOutcome(ok=True, text=str(response), data=response)
        return response

    async def fake_call_model(
        prompt: list,
        model: str | None = None,
        response_format: str | None = None,
        *,
        purpose: str = "",
        **kwargs,
    ):
        text = "\n".join(str(item.get("content", "")) for item in (prompt or []))
        if "你是一名研究编辑" in text:
            state["plan_calls"] += 1
            response = {
                "title": f"标题-{scenario}",
                "date": "2026年12月21日",
                "sections": _sections_for(scenario),
            }
            return _wrap(response, response_format="json")
        if "你是一名资深研究文章审阅者" in text:
            if scenario == "revise" and "第一章" in text and not state["reviewed_first"]:
                state["reviewed_first"] = True
                response = "请补充第一章的来源说明"
            else:
                response = "None"
            return _wrap(response)
        if "你是一名资深撰写者。你的目标是根据审阅者的意见修订草稿" in text:
            draft = {
                title: f"修订后的{title}"
                for title in ("第一章", "第二章", "第三章")
                if title in text
            }
            response = {
                "draft": draft,
                "revision_notes": "已按审阅意见修订。",
            }
            return _wrap(response, response_format="json")
        if "你是一名严谨的事实核查智能体" in text:
            response = json.dumps(
                {"issues": [], "summary": "草稿事实无误"}, ensure_ascii=False
            )
            return _wrap(response)
        if "你是一名数据可视化智能体" in text:
            return _wrap("None")
        if "修订标题数据" in text or "标题数据：" in text:
            response = {
                "title": f"标题-{scenario}",
                "date": "日期",
                "introduction": "引言",
                "table_of_contents": "目录",
                "conclusion": "结论",
                "references": "参考文献",
            }
            return _wrap(response, response_format="json")
        if "你是一名研究报告撰写者" in text:
            response = {
                "table_of_contents": "- 第一章",
                "introduction": f"引言内容（{scenario}）",
                "conclusion": "结论内容",
                "sources": ["- 来源一 [链接](https://example.test/1)"],
            }
            return _wrap(response, response_format="json")
        response = "固定文本响应"
        return _wrap(response)

    return fake_call_model


def install_fakes(monkeypatch, scenario: str, *, outcomes: bool = False):
    fake_call = make_fake_call_model(scenario, outcomes=outcomes)
    for module in (
        editor_mod,
        reviewer_mod,
        reviser_mod,
        fact_checker_mod,
        visualizer_mod,
        writer_mod,
    ):
        monkeypatch.setattr(module, "call_model", fake_call)

    async def fake_research(
        self,
        query,
        research_report="research_report",
        parent_query="",
        verbose=True,
        source="web",
        tone=None,
        headers=None,
        identity=None,
    ):
        return f"固定研究报告：{query}", None

    monkeypatch.setattr(
        researcher_mod.ResearchAgent, "_research_with_snapshot", fake_research
    )

    if scenario == "feedback":
        calls = {"n": 0}

        async def fake_review_plan(self, research_state):
            calls["n"] += 1
            if calls["n"] == 1:
                return {
                    "human_feedback": "请补充一章",
                    "human_feedback_history": ["请补充一章"],
                    "plan_revision_count": 1,
                }
            return {
                "human_feedback": None,
                "human_feedback_history": [],
                "plan_revision_count": 1,
            }

        monkeypatch.setattr(HumanAgent, "review_plan", fake_review_plan)


TASK_FIELDS = (
    "title",
    "date",
    "sections",
    "research_data",
    "headers",
    "introduction",
    "conclusion",
    "sources",
    "report",
    "task_memory",
    "fact_check_revision_count",
    "plan_revision_count",
    "human_feedback_history",
    "fact_check_mode",
    "fact_check_summary",
    "diagrams",
    "section_revision_applied",
    "section_revision_dropped",
)


def _base_task(scenario: str) -> dict:
    return {
        "query": f"测试任务-{scenario}",
        "max_sections": 1 if scenario == "single" else 3,
        "max_plan_revisions": 1,
        "max_fact_check_revisions": 3,
        "publish_formats": {"markdown": False, "pdf": False, "docx": False},
        "include_human_feedback": scenario == "feedback",
        "follow_guidelines": True,
        "model": "fake-model",
        "guidelines": ["写作要求一"],
        "verbose": True,
    }


async def run_scenario(monkeypatch, tmp_path, scenario: str, *, outcomes: bool = False) -> dict:
    monkeypatch.chdir(tmp_path)
    install_fakes(monkeypatch, scenario, outcomes=outcomes)
    ws = FakeWebSocket()

    async def fake_stream_output(type, content, output, websocket=None, output_log=True, metadata=None):
        if websocket is not None:
            await websocket.send_json(
                {"type": type, "content": content, "output": output, "metadata": metadata}
            )

    chief = orchestrator_mod.ChiefEditorAgent(
        _base_task(scenario),
        websocket=ws,
        stream_output=fake_stream_output,
    )
    result = await chief.run_research_task(task_id=f"ma-{scenario}")
    messages = [
        {
            "type": payload.get("type"),
            "content": payload.get("content"),
            "output": payload.get("output"),
        }
        for payload in ws.payloads
    ]
    return {
        "result": {key: result.get(key) for key in TASK_FIELDS},
        "messages": messages,
    }


def record_or_compare(scenario: str, snapshot: dict) -> None:
    GOLDEN_DIR.mkdir(parents=True, exist_ok=True)
    path = GOLDEN_DIR / f"{scenario}.json"
    payload = json.dumps(snapshot, ensure_ascii=False, indent=2, sort_keys=False)
    if os.environ.get("MA_RECORD_GOLDEN") == "1":
        path.write_text(payload + "\n", encoding="utf-8")
        return
    expected = path.read_text(encoding="utf-8")
    assert payload + "\n" == expected, f"多智能体整图对拍不一致：{scenario}"
