# -*- coding: utf-8 -*-
"""Run the v5 frozen exam with runtime model identity guards."""
from __future__ import annotations

import importlib.util
import json
import os
from pathlib import Path


ROOT = Path(__file__).resolve().parents[3]
RUNNER_SCRIPT = ROOT / "outputs" / "memory_eval_v4" / "scripts" / "p130_c_wm_runner.py"
WORK = ROOT / "outputs" / "plan80" / "evidence_123" / "work"
MODEL = "deepseek-v4.1-flash"


def install_runtime_guard() -> list[dict]:
    from gpt_researcher.llm_provider.generic.base import GenericLLMProvider

    records: list[dict] = []
    original_from_provider = GenericLLMProvider.from_provider.__func__
    original_get_chat_response = GenericLLMProvider.get_chat_response

    def guarded_from_provider(cls, provider, *args, **kwargs):
        instance = original_from_provider(cls, provider, *args, **kwargs)
        if provider == "openai":
            record = {
                "model_requested": kwargs.get("model"),
                "reasoning_effort_requested": kwargs.get("reasoning_effort"),
                "calls": 0,
                "models_returned": [],
            }
            if record["model_requested"] != MODEL:
                raise RuntimeError(f"unexpected product model: {record['model_requested']}")
            if record["reasoning_effort_requested"] != "low":
                raise RuntimeError(
                    "product request reasoning_effort is "
                    f"{record['reasoning_effort_requested']!r}, expected 'low'"
                )
            records.append(record)
            instance._plan79_guard_record = record
        return instance

    async def guarded_get_chat_response(self, messages, stream, websocket=None, **kwargs):
        result = await original_get_chat_response(self, messages, stream, websocket, **kwargs)
        record = getattr(self, "_plan79_guard_record", None)
        if record is not None:
            record["calls"] += 1
            metadata = getattr(self, "last_response_metadata", {}) or {}
            returned = metadata.get("model_name") or metadata.get("model")
            if returned and returned not in record["models_returned"]:
                record["models_returned"].append(returned)
        return result

    GenericLLMProvider.from_provider = classmethod(guarded_from_provider)
    GenericLLMProvider.get_chat_response = guarded_get_chat_response
    return records


def main() -> None:
    spec = importlib.util.spec_from_file_location("p130_c_wm_runner_v5", RUNNER_SCRIPT)
    if spec is None or spec.loader is None:
        raise RuntimeError("cannot load runner module")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    original_overrides = module._llm_env_overrides

    def low_overrides(task_id: str) -> dict:
        if (os.environ.get("REASONING_EFFORT") or "").strip() != "low":
            raise RuntimeError("REASONING_EFFORT must be low")
        values = original_overrides(task_id)
        llm_kwargs = json.loads(values.get("LLM_KWARGS") or "{}")
        llm_kwargs["reasoning_effort"] = "low"
        values["LLM_KWARGS"] = json.dumps(llm_kwargs, ensure_ascii=False)
        values["REASONING_EFFORT"] = "low"
        return values

    module._llm_env_overrides = low_overrides
    module.SERVER = "http://127.0.0.1:8767"
    module.WORK = WORK
    module.SERVER_WORK = WORK
    records = install_runtime_guard()
    try:
        module.main()
    finally:
        WORK.mkdir(parents=True, exist_ok=True)
        tag = (os.environ.get("PLAN79_TAG") or "unknown").strip()
        payload = {
            "model": MODEL,
            "reasoning_effort": "low",
            "provider_records": records,
            "all_requests_low": bool(records) and all(
                row["model_requested"] == MODEL
                and row["reasoning_effort_requested"] == "low"
                for row in records
            ),
            "all_models_match": bool(records) and all(
                row["models_returned"]
                and all(model == MODEL for model in row["models_returned"])
                for row in records
            ),
        }
        (WORK / f"runner_guard_{tag}.json").write_text(
            json.dumps(payload, ensure_ascii=False, indent=1),
            encoding="utf-8",
        )


if __name__ == "__main__":
    main()
