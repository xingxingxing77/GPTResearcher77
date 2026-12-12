# -*- coding: utf-8 -*-
"""plan/81 验收用的单元跑批入口：跑一道题的整条流程，带模型身份守卫。

做法和报告 120 的 p150_e_runner_p80.py 相同，只改了三处：工作目录和资料袋服务端口
从环境变量读（PLAN81_WORK、PLAN81_SERVER），给批跑脚本传题号的变量改名为 PLAN81_TAG。
守卫内容：每个模型请求都是 deepseek-v4.1-flash、思考强度 low，记下实际返回的模型名，
写在 <工作目录>/runner_guard_<标记>.json。

由 p125_h_batch.py 逐个调用，不单独运行。
"""
from __future__ import annotations

import importlib.util
import json
import os
from pathlib import Path


ROOT = Path(__file__).resolve().parents[3]
RUNNER_SCRIPT = ROOT / "outputs" / "memory_eval_v4" / "scripts" / "p130_c_wm_runner.py"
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
            instance._plan81_guard_record = record
        return instance

    async def guarded_get_chat_response(self, messages, stream, websocket=None, **kwargs):
        result = await original_get_chat_response(self, messages, stream, websocket, **kwargs)
        record = getattr(self, "_plan81_guard_record", None)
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
    work = Path(os.environ["PLAN81_WORK"]).resolve()
    server = os.environ.get("PLAN81_SERVER") or "http://127.0.0.1:8767"
    spec = importlib.util.spec_from_file_location("p130_c_wm_runner_plan81", RUNNER_SCRIPT)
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
    module.SERVER = server
    module.WORK = work
    module.SERVER_WORK = work
    records = install_runtime_guard()
    try:
        module.main()
    finally:
        work.mkdir(parents=True, exist_ok=True)
        tag = (os.environ.get("PLAN81_TAG") or "unknown").strip()
        payload = {
            "model": MODEL,
            "reasoning_effort": "low",
            "provider_records": records,
            "all_requests_low": bool(records) and all(
                row["model_requested"] == MODEL and row["reasoning_effort_requested"] == "low" for row in records
            ),
            "all_models_match": bool(records)
            and all(row["models_returned"] and all(model == MODEL for model in row["models_returned"]) for row in records),
        }
        (work / f"runner_guard_{tag}.json").write_text(json.dumps(payload, ensure_ascii=False, indent=1), encoding="utf-8")


if __name__ == "__main__":
    main()
