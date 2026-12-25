# -*- coding: utf-8 -*-
"""复现计划 116 现状组退回默认角色的选角色原始返回（只调用模型，不改产品）。"""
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
                "x-opencode-session": "gpt-researcher-plan119-diagnose",
                "User-Agent": "gpt-researcher/plan119-diagnose",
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
    qmap = {str(q["qid"]): str(q["question"]) for q in exp["questions"]}
    cfg = Config()
    gateway = ModelGateway(cfg, events=None)
    qids = ["R02", "R07", "R09"]
    summary = []
    for qid in qids:
        query = qmap[qid]
        for attempt in range(1, 4):
            started = time.time()
            outcome = await gateway.text(
                ModelTier.SMART,
                [
                    {"role": "system", "content": f"{PromptFamily.auto_agent_instructions()}"},
                    {"role": "user", "content": f"task: {query}"},
                ],
                purpose="agent.select_role",
                model=cfg.smart_llm_model,
                temperature=0.15,
                llm_provider=cfg.smart_llm_provider,
                llm_kwargs=cfg.llm_kwargs,
            )
            text = outcome.text or ""
            raw_path = HERE / f"raw_{qid}_attempt{attempt}.txt"
            raw_path.write_text(text, encoding="utf-8")
            parse = {"ok": outcome.ok, "reason": outcome.reason, "error_type": outcome.error_type, "attempts": outcome.attempts,
                     "text_len": len(text), "started_with": text[:60], "contains_braces": "{" in text,
                     "json_loads": None, "json_repair_type": None, "coerced": False}
            try:
                parsed = json.loads(text)
                parse["json_loads"] = type(parsed).__name__
            except Exception as exc:
                parse["json_loads"] = f"ERR:{type(exc).__name__}"
            try:
                repaired = json_repair.loads(text)
                parse["json_repair_type"] = type(repaired).__name__
                parse["json_repair_preview"] = repr(repaired)[:300]
            except Exception as exc:
                parse["json_repair_type"] = f"ERR:{type(exc).__name__}"
            try:
                coerced = _coerce_agent_dict(json_repair.loads(text))
                parse["coerced"] = coerced is not None
            except Exception:
                pass
            final = await handle_json_error(text)
            parse["final_is_default"] = final[0] == "默认智能体"
            parse["final_agent"] = final[0]
            parse["final_role_len"] = len(final[1])
            parse["seconds"] = round(time.time() - started, 2)
            row = {"qid": qid, "attempt": attempt, "parse": parse, "raw_file": raw_path.name}
            summary.append(row)
            print(json.dumps(row, ensure_ascii=False), flush=True)
            if parse["final_is_default"]:
                break
    (HERE / "diagnosis_summary.json").write_text(json.dumps({
        "date": datetime.now().date().isoformat(),
        "model": cfg.smart_llm_model,
        "base_url": os.environ.get("OPENAI_BASE_URL"),
        "rows": summary,
    }, ensure_ascii=False, indent=1), encoding="utf-8")
    return 0


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))
