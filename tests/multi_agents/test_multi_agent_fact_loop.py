import asyncio
import json

import pytest

from gpt_researcher.tools.model_gateway import ModelOutcome

import multi_agents.agents.fact_checker as fact_checker_mod
import multi_agents.agents.writer as writer_mod
from multi_agents.agents.fact_checker import FactCheckerAgent
from multi_agents.agents.fact_review import (
    MaxFactCheckRevisionsExceededError,
    decide_fact_route,
)
from multi_agents.agents.utils.fact_issues import (
    classify_fact_issues,
    issue_key,
    parse_fact_check_response,
    section_revisions_enabled,
    structured_fact_check_enabled,
)
from multi_agents.agents.writer import WriterAgent, apply_section_revisions


def _critical_issue(location="section:章节A", claim="正文数值与素材冲突"):
    return {
        "location": location,
        "claim": claim,
        "evidence": "草稿与素材不一致",
        "severity": "critical",
        "fix_instruction": "按素材改正",
    }


def _state(**extra):
    state = {
        "task": {"model": "test-model", "verbose": False, "follow_guidelines": False},
        "title": "测试报告",
        "introduction": "旧引言",
        "conclusion": "旧结论",
        "table_of_contents": "旧目录",
        "sources": ["- 来源"],
        "research_data": {
            "章节A": "原始正文" * 10,
            "章节B": "另一段正文" * 10,
        },
    }
    state.update(extra)
    return state


def test_issue_key_normalizes_location_and_numbers():
    first = {"location": " section: 章节A ", "claim": "数值 120 与 90 冲突。"}
    second = {"location": "section:章节A", "claim": "数值 200 与 80 冲突！"}
    assert issue_key(first) == issue_key(second)
    assert issue_key(first) != issue_key(
        {"location": "section:章节B", "claim": "数值 120 与 90 冲突。"}
    )


def test_parse_fact_check_response_structured_and_invalid():
    raw = json.dumps(
        {
            "issues": [
                {
                    "location": "section:章节A",
                    "claim": "数值错误",
                    "evidence": "素材",
                    "severity": "critical",
                    "fix_instruction": "改回",
                }
            ],
            "summary": "有一个关键问题",
        },
        ensure_ascii=False,
    )
    issues, summary, ok = parse_fact_check_response(raw)
    assert ok is True
    assert summary == "有一个关键问题"
    assert len(issues) == 1
    assert issues[0]["location"] == "section:章节A"
    assert issues[0]["severity"] == "critical"
    assert issues[0]["key"] == issue_key(issues[0])

    issues2, summary2, ok2 = parse_fact_check_response("这不是 JSON")
    assert ok2 is False
    assert issues2 == []
    assert summary2 == ""

    issues3, _summary3, ok3 = parse_fact_check_response("None")
    assert ok3 is True
    assert issues3 == []


def test_fact_checker_structured_run(monkeypatch):
    captured = {}

    async def fake_call_model(prompt, model=None, response_format=None, *, purpose=None, **kwargs):
        captured["prompt"] = prompt
        return ModelOutcome(
            ok=True,
            text=json.dumps(
                {"issues": [_critical_issue()], "summary": "关键矛盾"},
                ensure_ascii=False,
            ),
        )

    monkeypatch.setattr(fact_checker_mod, "call_model", fake_call_model)
    result = asyncio.run(FactCheckerAgent().run(_state()))
    assert result["fact_check_mode"] == "structured"
    assert result["fact_check_revision_count"] == 1
    assert result["fact_check_issues"][0]["location"] == "section:章节A"
    assert "section:章节A" in result["fact_check_notes"]
    assert result["fact_check_summary"] == "关键矛盾"
    assert "issues" in str(captured["prompt"])
    assert "severity" in str(captured["prompt"])
    assert "上一轮问题清单" in str(captured["prompt"])


def test_fact_checker_structured_fallback(monkeypatch):
    async def fake_call_model(prompt, model=None, response_format=None, *, purpose=None, **kwargs):
        return ModelOutcome(ok=True, text="- 旧文本核查意见")

    monkeypatch.setattr(fact_checker_mod, "call_model", fake_call_model)
    result = asyncio.run(FactCheckerAgent().run(_state()))
    assert result["fact_check_mode"] == "legacy_fallback"
    assert result["fact_check_summary"] == "structured_parse_failed"
    assert result["fact_check_notes"] == "- 旧文本核查意见"
    assert result["fact_check_issues"] == []
    assert result["fact_check_revision_count"] == 1


def test_fact_checker_repeated_issue_goes_unresolved(monkeypatch):
    async def fake_call_model(prompt, model=None, response_format=None, *, purpose=None, **kwargs):
        return ModelOutcome(
            ok=True,
            text=json.dumps(
                {"issues": [_critical_issue(claim="章节A数值 120 错误")], "summary": ""},
                ensure_ascii=False,
            ),
        )

    monkeypatch.setattr(fact_checker_mod, "call_model", fake_call_model)
    state = _state()
    first = asyncio.run(FactCheckerAgent().run(state))
    state = {**state, **first}
    second = asyncio.run(FactCheckerAgent().run(state))
    assert second["fact_check_notes"] is None
    assert len(second["unresolved_fact_issues"]) == 1
    assert second["fact_check_issues"][0]["location"] == "section:章节A"
    assert decide_fact_route({**state, **second}, 3) == "accept"


def test_apply_section_revisions_targeted_and_dropped():
    data = {
        "章节A": "原始正文" * 10,
        "章节B": "另一段正文" * 10,
    }
    issues = [_critical_issue()]
    revisions = {
        "章节 A": "修订后的正文" * 10,
        "章节B": "越界修改后的内容" * 10,
        "不存在的章节": "随便写的内容" * 10,
    }
    new_data, applied, dropped = apply_section_revisions(data, revisions, issues)
    assert data["章节A"] == "原始正文" * 10
    assert new_data["章节A"] == ("修订后的正文" * 10).strip()
    assert new_data["章节B"] == data["章节B"]
    assert [item["section"] for item in applied] == ["章节A"]
    reasons = {item["reason"] for item in dropped}
    assert "not_targeted" in reasons
    assert "unknown_section" in reasons

    _data2, _applied2, dropped2 = apply_section_revisions(
        data, {"章节A": "太短"}, issues
    )
    assert any(item["reason"] == "length_change" for item in dropped2)

    data3 = {"章节A": "原有正文内容比较长一些用于测试长度变化不超过一半的替换"}
    old_len = len(data3["章节A"])
    new_text = "资料未提供" + "：" + "说明" * ((old_len - 6) // 2 + 1)
    _data3, _applied3, dropped3 = apply_section_revisions(
        data3, {"章节A": new_text}, [_critical_issue()]
    )
    assert any(item["reason"] == "not_provided_text" for item in dropped3)


def test_writer_structured_revision(monkeypatch):
    captured = {}

    async def fake_call_model(prompt, model=None, response_format=None, *, purpose=None, **kwargs):
        captured["prompt"] = prompt
        return ModelOutcome(
            ok=True,
            data={
                "table_of_contents": "新目录",
                "introduction": "新引言",
                "conclusion": "新结论",
                "sources": ["- 新来源"],
                "section_revisions": {"章节A": "修订后的正文" * 10},
            },
        )

    monkeypatch.setattr(writer_mod, "call_model", fake_call_model)
    state = _state(
        fact_check_mode="structured",
        fact_check_issues=[_critical_issue()],
        fact_check_notes="问题文本",
    )
    result = asyncio.run(WriterAgent().run(state))
    assert result["introduction"] == "新引言"
    assert result["conclusion"] == "新结论"
    assert result["research_data"]["章节A"] == ("修订后的正文" * 10).strip()
    assert result["research_data"]["章节B"] == state["research_data"]["章节B"]
    assert {item["location"] for item in result["section_revision_applied"]} >= {
        "introduction",
        "conclusion",
        "section:章节A",
    }
    assert "section_revisions" in str(captured["prompt"])
    assert "修订要求" in str(captured["prompt"])


def test_writer_legacy_prompt_unchanged(monkeypatch):
    captured = {}

    async def fake_call_model(prompt, model=None, response_format=None, *, purpose=None, **kwargs):
        captured["prompt"] = prompt
        return ModelOutcome(
            ok=True,
            data={
                "table_of_contents": "目录",
                "introduction": "引言",
                "conclusion": "结论",
                "sources": ["- 来源"],
            },
        )

    monkeypatch.setattr(writer_mod, "call_model", fake_call_model)
    result = asyncio.run(WriterAgent().run(_state()))
    assert "section_revisions" not in str(captured["prompt"])
    assert "旧文本" not in str(captured["prompt"])
    assert "research_data" not in result


def test_route_structured_boundaries_and_repeat():
    base = {
        "fact_check_mode": "structured",
        "fact_check_issues": [_critical_issue()],
        "previous_fact_check_issues": [],
        "unresolved_fact_issues": [],
        "fact_check_revision_count": 1,
    }
    assert decide_fact_route(base, 3) == "revise"
    repeated_different_claim = {
        **base,
        "previous_fact_check_issues": [
            {"location": "section:章节A", "claim": "不同措辞 999", "severity": "critical"}
        ],
    }
    # 同一 location 但 claim 归一化不同，不按重复问题处理
    assert decide_fact_route(repeated_different_claim, 3) == "revise"
    same = {
        **base,
        "previous_fact_check_issues": [
            {"location": "section:章节A", "claim": "正文数值与素材冲突！", "severity": "critical"}
        ],
    }
    assert decide_fact_route(same, 3) == "accept"
    no_critical = {
        **base,
        "fact_check_issues": [
            {"location": "section:章节A", "claim": "风格问题", "severity": "minor"}
        ],
    }
    assert decide_fact_route(no_critical, 3) == "accept"
    with pytest.raises(MaxFactCheckRevisionsExceededError):
        decide_fact_route({**base, "fact_check_revision_count": 3}, 3)


def test_fact_checker_minor_only_does_not_trigger_revision(monkeypatch):
    async def fake_call_model(prompt, model=None, response_format=None, *, purpose=None, **kwargs):
        return ModelOutcome(
            ok=True,
            text=json.dumps(
                {
                    "issues": [
                        {
                            "location": "section:章节A",
                            "claim": "措辞可以更精炼",
                            "evidence": "风格",
                            "severity": "minor",
                            "fix_instruction": "润色",
                        }
                    ],
                    "summary": "只有次要问题",
                },
                ensure_ascii=False,
            ),
        )

    monkeypatch.setattr(fact_checker_mod, "call_model", fake_call_model)
    result = asyncio.run(FactCheckerAgent().run(_state()))
    assert result["fact_check_notes"] is None
    assert "fact_check_revision_count" not in result
    assert decide_fact_route({**result, "fact_check_mode": "structured"}, 3) == "accept"


def test_call_model_passes_configured_smart_token_limit(monkeypatch):
    import multi_agents.agents.utils.llms as llms

    captured = {}

    class FakeConfig:
        smart_token_limit = 65536
        smart_llm_provider = "openai"
        smart_llm_model = "smart-model"
        llm_kwargs = {}

    class FakeGateway:
        cfg = FakeConfig()

        async def text(self, tier, messages, **kwargs):
            captured.update(kwargs)
            return ModelOutcome(ok=True, text="ok")

        async def json(self, tier, messages, **kwargs):
            captured.update(kwargs)
            return ModelOutcome(ok=True, data={"ok": True})

    monkeypatch.setattr(llms, "_gateway", lambda: FakeGateway())
    result = asyncio.run(
        llms.call_model([{"role": "user", "content": "x"}], "test-model")
    )
    assert result.ok and result.text == "ok"
    assert captured["max_tokens"] == 65536
    assert captured["model"] == "test-model"


def test_switches_default_on_and_env_false(monkeypatch):
    monkeypatch.delenv("MULTI_AGENTS_STRUCTURED_FACT_CHECK", raising=False)
    monkeypatch.delenv("MULTI_AGENTS_FACT_SECTION_REVISIONS", raising=False)
    assert structured_fact_check_enabled() is True
    assert section_revisions_enabled() is True
    monkeypatch.setenv("MULTI_AGENTS_STRUCTURED_FACT_CHECK", "false")
    monkeypatch.setenv("MULTI_AGENTS_FACT_SECTION_REVISIONS", "false")
    assert structured_fact_check_enabled() is False
    assert section_revisions_enabled() is False
