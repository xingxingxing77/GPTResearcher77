# -*- coding: utf-8 -*-
"""诊断：给选角色系统提示词追加“只输出角色 JSON、不要回答任务”约束后的解析结果（不改产品）。"""
from __future__ import annotations

import asyncio
import json
import os
import sys
import time
from datetime import datetime
from pathlib import Path

from dotenv import dotenv_values

ROOT = Path(r"E:\GPT Researcher")
HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT))

SUFFIX = (
    "\n\n重要约束：你只负责为任务选择研究智能体，不要回答任务本身，也不要解释或补充题面。"
    "只输出一个 JSON 对象，包含非空字符串字段 \"server\" 和 \"agent_role_prompt\"，不要输出任何其他文字。"
)


def build_env() -> None:
    values = {k: v for k, v in dotenv_values(ROOT / ".env").items() if v is not None}
    for key in list(os.environ):
        if "PROXY" in key.upper() and key.upper() != "NO_PROXY":
            os.environ.pop(key, None)
    os.environ.update(values)
    model = (values.get("OPENCODE_MODEL") or "deepseek-v4.1-flash").strip()
    os.environ.update({
        "OPENAI_BASE_URL": (values.get("OPENCODE_BASE_URL") or "").strip().rstrip("/"),
        "OPENAI_API_KEY": (values.get("OPENCODE_API_KEY") or "").strip(),
        "FAST_LLM": f"openai:{model}",
        "SMART_LLM": f"openai:{model}",
        "STRATEGIC_LLM": f"openai:{model}",
        "FAST_TOKEN_LIMIT": "65536",
        "SMART_TOKEN_LIMIT": "65536",
        "STRATEGIC_TOKEN_LIMIT": "65536",
        "LLM_KWARGS": json.dumps({
            "max_tokens": 65536,
            "default_headers": {
                "x-opencode-session": "gpt-researcher-plan119-prompt-variant",
                "User-Agent": "gpt-researcher/plan119-prompt-variant",
            },
        }, ensure_ascii=False),
        "EMBEDDING": "ollama:bge-m3",
        "MEMORY_ENABLED": "false",
        "TAVILY_API_KEY": "",
        "NO_PROXY": "localhost,127.0.0.1,::1",
        "PYTHONIOENCODING": "utf-8",
    })


async def main() -> int:
    build_env()
    from gpt_researcher.actions.agent_creator import handle_json_error, _coerce_agent_dict
    from gpt_researcher.config import Config
    from gpt_researcher.prompts import PromptFamily
    from gpt_researcher.tools.model_gateway import ModelGateway, ModelTier
    import json_repair

    exp = json.loads((ROOT / "outputs/plan116/evidence_176/exam_frozen/expectations.json").read_text(encoding="utf-8"))
    cfg = Config()
    gateway = ModelGateway(cfg, events=None)
    system = f"{PromptFamily.auto_agent_instructions()}{SUFFIX}"
    rows = []
    for q in exp["questions"]:
        qid = str(q["qid"])
        query = str(q["question"])
        started = time.time()
        outcome = await gateway.text(
            ModelTier.SMART,
            [
                {"role": "system", "content": system},
                {"role": "user", "content": f"task: {query}"},
            ],
            purpose="agent.select_role",
            model=cfg.smart_llm_model,
            temperature=0.15,
            llm_provider=cfg.smart_llm_provider,
            llm_kwargs=cfg.llm_kwargs,
        )
        text = outcome.text or ""
        raw_path = HERE / f"prompt_variant_{qid}.txt"
        raw_path.write_text(text, encoding="utf-8")
        coerced = False
        try:
            coerced = _coerce_agent_dict(json_repair.loads(text)) is not None
        except Exception:
            coerced = False
        final = await handle_json_error(text)
        row = {
            "qid": qid,
            "shape": q.get("shape"),
            "domain": q.get("domain"),
            "ok": outcome.ok,
            "reason": outcome.reason,
            "text_len": len(text),
            "has_braces": "{" in text,
            "coerced": coerced,
            "is_default": final[0] == "默认智能体",
            "agent": final[0],
            "seconds": round(time.time() - started, 2),
            "raw_file": raw_path.name,
        }
        rows.append(row)
        print(json.dumps(row, ensure_ascii=False), flush=True)
    result = {
        "date": datetime.now().date().isoformat(),
        "model": cfg.smart_llm_model,
        "base_url": os.environ.get("OPENAI_BASE_URL"),
        "suffix": SUFFIX,
        "questions": len(rows),
        "default_count": sum(1 for r in rows if r["is_default"]),
        "rows": rows,
    }
    (HERE / "prompt_variant_summary.json").write_text(json.dumps(result, ensure_ascii=False, indent=1), encoding="utf-8")
    print("SUMMARY", result["default_count"], "default of", result["questions"], flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))
