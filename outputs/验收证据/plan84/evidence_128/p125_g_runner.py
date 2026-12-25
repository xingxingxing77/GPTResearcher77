# -*- coding: utf-8 -*-
"""plan/81 验收用的单元跑批入口：跑一道题的整条流程，带模型身份守卫。

做法和报告 120 的 p150_e_runner_p80.py 相同。2026-12-13 起模型后端可切换：
- 默认仍是 opencodego 的 deepseek-v4.1-flash（走 p130 原来的 _llm_env_overrides）；
- 设了 PLAN81_MODEL / PLAN81_LLM_BASE_URL / PLAN81_LLM_API_KEY 时，改用指定的
  OpenAI 兼容接口和模型（用户 2026-12-13 临时提供的 GLM 接口就是这么接的）；
- PLAN81_REASONING_EFFORT 为空时，不向接口发送思考强度参数（GLM 不接受这个参数）；
  非空时才注入并按它核对。
守卫内容：每个模型请求的模型名等于配置的模型；记下实际返回的模型名；思考强度只在
配置了的时候核对。结果写在 <工作目录>/runner_guard_<标记>.json。

由 p125_h_batch.py 逐个调用，不单独运行。
"""
from __future__ import annotations

import importlib.util
import json
import os
from pathlib import Path


ROOT = Path(__file__).resolve().parents[3]
RUNNER_SCRIPT = ROOT / "outputs" / "memory_eval_v4" / "scripts" / "p130_c_wm_runner.py"
DEFAULT_MODEL = "deepseek-v4.1-flash"


def install_runtime_guard(model: str, effort: str | None) -> list[dict]:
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
                "effort_enforced": bool(effort),
                "calls": 0,
                "models_returned": [],
            }
            if record["model_requested"] != model:
                raise RuntimeError(f"unexpected product model: {record['model_requested']}")
            if effort and record["reasoning_effort_requested"] != effort:
                raise RuntimeError(
                    "product request reasoning_effort is "
                    f"{record['reasoning_effort_requested']!r}, expected {effort!r}"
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
    model = (os.environ.get("PLAN81_MODEL") or DEFAULT_MODEL).strip()
    effort = (os.environ.get("PLAN81_REASONING_EFFORT") or "").strip() or None
    base_url = (os.environ.get("PLAN81_LLM_BASE_URL") or "").strip()
    api_key = (os.environ.get("PLAN81_LLM_API_KEY") or "").strip()

    spec = importlib.util.spec_from_file_location("p130_c_wm_runner_plan81", RUNNER_SCRIPT)
    if spec is None or spec.loader is None:
        raise RuntimeError("cannot load runner module")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    original_overrides = module._llm_env_overrides

    def backend_overrides(task_id: str) -> dict:
        if not (base_url and api_key):
            values = original_overrides(task_id)
            if model != DEFAULT_MODEL:
                raise RuntimeError("PLAN81_MODEL is set but PLAN81_LLM_BASE_URL/PLAN81_LLM_API_KEY are missing")
        else:
            values = {
                "OPENAI_BASE_URL": base_url.rstrip("/"),
                "OPENAI_API_KEY": api_key,
                "FAST_LLM": f"openai:{model}",
                "SMART_LLM": f"openai:{model}",
                "STRATEGIC_LLM": f"openai:{model}",
                "FAST_TOKEN_LIMIT": "65536",
                "SMART_TOKEN_LIMIT": "65536",
                "STRATEGIC_TOKEN_LIMIT": "65536",
                "LLM_KWARGS": json.dumps({"default_headers": {"User-Agent": "gpt-researcher/plan81"}}, ensure_ascii=False),
            }
        if effort:
            llm_kwargs = json.loads(values.get("LLM_KWARGS") or "{}")
            llm_kwargs["reasoning_effort"] = effort
            values["LLM_KWARGS"] = json.dumps(llm_kwargs, ensure_ascii=False)
            values["REASONING_EFFORT"] = effort
        else:
            values.pop("REASONING_EFFORT", None)
            llm_kwargs = json.loads(values.get("LLM_KWARGS") or "{}")
            llm_kwargs.pop("reasoning_effort", None)
            values["LLM_KWARGS"] = json.dumps(llm_kwargs, ensure_ascii=False)
        return values

    module._llm_env_overrides = backend_overrides
    module.SERVER = server
    module.WORK = work
    module.SERVER_WORK = work
    records = install_runtime_guard(model, effort)
    try:
        module.main()
    finally:
        work.mkdir(parents=True, exist_ok=True)
        tag = (os.environ.get("PLAN81_TAG") or "unknown").strip()
        payload = {
            "model": model,
            "reasoning_effort": effort,
            "effort_enforced": bool(effort),
            "provider_records": records,
            "all_requests_model": bool(records) and all(row["model_requested"] == model for row in records),
            "all_requests_low": (
                all(row["reasoning_effort_requested"] == effort for row in records) if effort else None
            ),
            "all_models_match": bool(records)
            and all(row["models_returned"] and all(item == model for item in row["models_returned"]) for row in records),
        }
        (work / f"runner_guard_{tag}.json").write_text(json.dumps(payload, ensure_ascii=False, indent=1), encoding="utf-8")


if __name__ == "__main__":
    main()
