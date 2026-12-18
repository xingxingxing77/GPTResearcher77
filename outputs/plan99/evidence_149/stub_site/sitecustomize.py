"""plan99 验收工装（用户 2026-12-18 批准）：固定放行事实核查，仅用于验证工作记忆链路。
只在验收脚本启动的后端/LangGraph 子进程生效；不改产品代码、不改产品默认。"""
import json
import os
import sys
import time

_ROOT = os.environ.get("PLAN99_STUB_ROOT")
_MARKER = os.environ.get("PLAN99_STUB_MARKER")
if _ROOT and _ROOT not in sys.path:
    sys.path.insert(0, _ROOT)
if os.environ.get("PLAN99_STUB_FORCE_FACT_ACCEPT") == "1":
    try:
        from multi_agents.agents.fact_checker import FactCheckerAgent

        async def _forced_accept(self, research_state):
            return {"fact_check_notes": None}

        FactCheckerAgent.run = _forced_accept
        if _MARKER:
            with open(_MARKER, "a", encoding="utf-8") as fh:
                fh.write(json.dumps({"ts": time.time(), "pid": os.getpid(), "argv": sys.argv[:4], "patch": "FactCheckerAgent.run->forced_accept"}, ensure_ascii=False) + "\n")
    except Exception as exc:  # noqa: BLE001
        if _MARKER:
            with open(_MARKER, "a", encoding="utf-8") as fh:
                fh.write(json.dumps({"ts": time.time(), "pid": os.getpid(), "error": repr(exc)}, ensure_ascii=False) + "\n")
