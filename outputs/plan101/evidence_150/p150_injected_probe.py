# -*- coding: utf-8 -*-
"""plan/101：注错夹具探针（真实模型，验证核查器报出已知错误且修订后消失）。"""
from __future__ import annotations

import asyncio
import json
import os
import sys
import time
from datetime import datetime
from pathlib import Path

from dotenv import dotenv_values

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
OUT = HERE / "injected"
OUT.mkdir(parents=True, exist_ok=True)


def _setup_env() -> dict[str, str]:
    values = {k: v for k, v in dotenv_values(ROOT / ".env").items() if v is not None}
    env = os.environ.copy()
    for key in list(env):
        if "PROXY" in key.upper() and key.upper() != "NO_PROXY":
            env.pop(key, None)
    env.update({k: str(v) for k, v in values.items()})
    model = (values.get("OPENCODE_MODEL") or "deepseek-v4.1-flash").strip()
    env.update(
        {
            "OPENAI_BASE_URL": (values.get("OPENCODE_BASE_URL") or "").strip().rstrip("/"),
            "OPENAI_API_KEY": (values.get("OPENCODE_API_KEY") or "").strip(),
            "FAST_LLM": f"openai:{model}",
            "SMART_LLM": f"openai:{model}",
            "STRATEGIC_LLM": f"openai:{model}",
            "FAST_TOKEN_LIMIT": "65536",
            "SMART_TOKEN_LIMIT": "65536",
            "STRATEGIC_TOKEN_LIMIT": "65536",
            "LLM_KWARGS": json.dumps(
                {
                    "max_tokens": 65536,
                    "default_headers": {
                        "x-opencode-session": "gpt-researcher-plan101-injected",
                        "User-Agent": "gpt-researcher/plan101",
                    },
                },
                ensure_ascii=False,
            ),
            "EMBEDDING": "ollama:bge-m3",
            "MEMORY_ENABLED": "false",
            "TAVILY_API_KEY": "",
            "NO_PROXY": "localhost,127.0.0.1,::1",
            "PYTHONIOENCODING": "utf-8",
            "PYTHONUNBUFFERED": "1",
        }
    )
    os.environ.update(env)
    return env


ENV = _setup_env()
MODEL = (ENV.get("OPENCODE_MODEL") or "deepseek-v4.1-flash").strip()

import multi_agents.agents.fact_checker as fact_checker_mod
import multi_agents.agents.writer as writer_mod
from multi_agents.agents.fact_checker import FactCheckerAgent
from multi_agents.agents.fact_review import decide_fact_route
from multi_agents.agents.writer import WriterAgent
from multi_agents.agents.utils.llms import call_model as real_call_model

CALLS_PATH = HERE / "injected_llm_calls.jsonl"
CALLS_PATH.write_text("", encoding="utf-8")


def _logged_call(kind: str):
    async def _call(prompt, model=None, response_format=None):
        started = time.monotonic()
        response = await real_call_model(prompt, model=model, response_format=response_format)
        row = {
            "ts": time.time(),
            "kind": kind,
            "model": model,
            "messages": prompt,
            "response": response if isinstance(response, (dict, list, str)) else str(response),
            "elapsed_seconds": round(time.monotonic() - started, 2),
        }
        with open(CALLS_PATH, "a", encoding="utf-8") as fh:
            fh.write(json.dumps(row, ensure_ascii=False) + "\n")
        return response
    return _call


fact_checker_mod.call_model = _logged_call("fact_checker")
writer_mod.call_model = _logged_call("writer")


def _fixture_state() -> dict:
    return {
        "task": {
            "model": MODEL,
            "verbose": False,
            "follow_guidelines": False,
        },
        "title": "设备参数核查报告",
        "introduction": "本报告核对设备参数：设备额定容量为九十筐，适用温度范围为零下十度至四十度。",
        "conclusion": "综上，设备额定容量应为九十筐，装架按九十筐执行。",
        "table_of_contents": "- 设备参数",
        "sources": ["- 设备参数记录 [source](http://example.invalid/equipment)"],
        "research_data": {
            "设备参数": (
                "# 设备参数\n"
                "设备铭牌记录（权威值）：额定容量为一百二十筐，适用温度范围为零下十度至四十度。\n"
                "设备说明正文却写：设备额定容量为九十筐，装架时不应超过九十筐。\n"
                "以上两处额定容量数字互相矛盾：一百二十筐与九十筐不能同时成立，且文中没有说明以哪一个为准。"
            )
        },
    }


def _issue_brief(issues) -> list[dict]:
    return [
        {
            "location": item.get("location"),
            "claim": item.get("claim"),
            "severity": item.get("severity"),
            "fix_instruction": item.get("fix_instruction"),
            "key": item.get("key"),
        }
        for item in (issues or [])
        if isinstance(item, dict)
    ]


def main() -> int:
    state1 = _fixture_state()
    fc = FactCheckerAgent()
    round1 = asyncio.run(fc.run(state1))
    state2 = {**state1, **round1}
    route1 = decide_fact_route(state2, 3)
    snapshot_before = {
        "research_data": dict(state1["research_data"]),
        "introduction": state1["introduction"],
        "conclusion": state1["conclusion"],
    }
    writer_update = asyncio.run(WriterAgent().run(state2))
    state3 = {**state2, **writer_update}
    after = {
        "research_data": state3.get("research_data") or {},
        "introduction": state3.get("introduction") or "",
        "conclusion": state3.get("conclusion") or "",
    }
    round2 = asyncio.run(fc.run(state3))
    state4 = {**state3, **round2}
    route2 = decide_fact_route(state4, 3)

    critical1 = [i for i in (round1.get("fact_check_issues") or []) if i.get("severity") == "critical"]
    critical2 = [i for i in (round2.get("fact_check_issues") or []) if i.get("severity") == "critical"]
    section_key = next(iter(snapshot_before["research_data"]), "设备参数")
    changed = {
        "section": after["research_data"].get(section_key) != snapshot_before["research_data"].get(section_key),
        "introduction": after["introduction"] != snapshot_before["introduction"],
        "conclusion": after["conclusion"] != snapshot_before["conclusion"],
    }
    applied_locations = [item.get("location") for item in (writer_update.get("section_revision_applied") or [])]
    result = {
        "finished_at": datetime.now().isoformat(timespec="seconds"),
        "model": MODEL,
        "base_url": ENV.get("OPENAI_BASE_URL") or "",
        "fixture": snapshot_before,
        "round1": {
            "mode": round1.get("fact_check_mode"),
            "summary": round1.get("fact_check_summary"),
            "issues": _issue_brief(round1.get("fact_check_issues")),
            "notes": round1.get("fact_check_notes"),
            "revision_count": round1.get("fact_check_revision_count"),
        },
        "route1": route1,
        "writer": {
            "applied": writer_update.get("section_revision_applied"),
            "dropped": writer_update.get("section_revision_dropped"),
            "applied_locations": applied_locations,
        },
        "after": after,
        "diff": changed,
        "round2": {
            "mode": round2.get("fact_check_mode"),
            "summary": round2.get("fact_check_summary"),
            "issues": _issue_brief(round2.get("fact_check_issues")),
            "notes": round2.get("fact_check_notes"),
            "unresolved": _issue_brief(round2.get("unresolved_fact_issues")),
            "revision_count": round2.get("fact_check_revision_count"),
        },
        "route2": route2,
        "checks": {
            "round1_reported_section_critical": any(
                str(i.get("location") or "").startswith("section:") for i in critical1
            ),
            "round1_reported_intro_critical": any(i.get("location") == "introduction" for i in critical1),
            "round1_reported_conclusion_critical": any(i.get("location") == "conclusion" for i in critical1),
            "section_changed": bool(changed["section"]),
            "introduction_changed": bool(changed["introduction"]),
            "conclusion_changed": bool(changed["conclusion"]),
            "round2_no_critical": len(critical2) == 0,
            "route1_revise": route1 == "revise",
            "route2_accept": route2 == "accept",
        },
    }
    (HERE / "injected_error_probe.json").write_text(
        json.dumps(result, ensure_ascii=False, indent=1), encoding="utf-8"
    )
    print(json.dumps(result, ensure_ascii=False, indent=1))
    return 0 if all(result["checks"].values()) else 1


if __name__ == "__main__":
    raise SystemExit(main())
