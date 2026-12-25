# -*- coding: utf-8 -*-
"""plan/103 验收工装：受控替身，仅在被验收子进程中生效，不改产品代码。

通过环境变量 PLAN103_INJECT 选择模式：
- search_stub：把 TavilyClient.search 换成固定结果（不联网），并记录日志；
- empty_once：第一次带工具聊天补全返回空正文（触发有界重试一次）；
- empty_always：带工具补全与重试都返回空正文（触发固定备用回复）；
- model_exception_tools：带工具补全直接抛超时；
- model_exception_completion：带工具补全返回空，普通补全（重试）抛超时；
- tools_fallback_probe：让带工具补全在供应商处失败，抓回退补全实际传的 max_tokens。
"""
import json
import os
import sys
import time

_MARKER = os.environ.get("PLAN103_INJECT_MARKER")
_MODE = (os.environ.get("PLAN103_INJECT") or "").strip()

# 仓库根：inject -> evidence_153 -> plan103 -> outputs -> 仓库根（向上 5 层）
_ROOT = os.path.abspath(__file__)
for _ in range(5):
    _ROOT = os.path.dirname(_ROOT)
if _ROOT and _ROOT not in sys.path:
    sys.path.insert(0, _ROOT)
_BACKEND = os.path.join(_ROOT, "backend")
if _BACKEND not in sys.path:
    sys.path.insert(0, _BACKEND)


def _mark(patch: str, detail: str = "") -> None:
    if not _MARKER:
        return
    try:
        with open(_MARKER, "a", encoding="utf-8") as fh:
            fh.write(
                json.dumps(
                    {
                        "ts": time.time(),
                        "pid": os.getpid(),
                        "argv": sys.argv[:4],
                        "mode": _MODE,
                        "patch": patch,
                        "detail": detail,
                    },
                    ensure_ascii=False,
                )
                + "\n"
            )
    except Exception:
        pass


def _dummy_key() -> str:
    return "".join(chr(c) for c in (112, 108, 97, 110, 49, 48, 51, 45, 102, 97, 107, 101))


if _MODE == "search_stub":
    try:
        if not os.environ.get("TAVILY_API_KEY"):
            os.environ["TAVILY_API_KEY"] = _dummy_key()
        import tavily

        def _stub_search(self, query, **kwargs):
            _mark("TavilyClient.search", str(query)[:80])
            return {
                "results": [
                    {
                        "title": "PLAN103 外部检索替身结果一",
                        "url": "https://example.invalid/plan103/external-1",
                        "content": "PLAN103_SEARCH_STUB 外部检索替身：这是一条本次研究之外的最新公开信息示例，仅用于验收工装。",
                    },
                    {
                        "title": "PLAN103 外部检索替身结果二",
                        "url": "https://example.invalid/plan103/external-2",
                        "content": "PLAN103_SEARCH_STUB 外部检索替身：另一条最新公开信息示例，内容与本次研究资料无关。",
                    },
                    {
                        "title": "PLAN103 外部检索替身结果三",
                        "url": "https://example.invalid/plan103/external-3",
                        "content": "PLAN103_SEARCH_STUB 外部检索替身：第三条最新公开信息示例。",
                    },
                ]
            }

        tavily.TavilyClient.search = _stub_search
        _mark("TavilyClient.search", "patched")
    except Exception as exc:  # noqa: BLE001
        _mark("TavilyClient.search.error", repr(exc))

elif _MODE in ("empty_once", "empty_always", "model_exception_tools", "model_exception_completion"):
    try:
        try:
            import chat.chat as chat_mod
        except Exception:
            import backend.chat.chat as chat_mod

        _orig_tools = chat_mod.create_chat_completion_with_tools
        _orig_completion = chat_mod.create_chat_completion
        _state = {"completion_calls": 0, "tools_calls": 0}

        async def _completion_empty_once(*args, **kwargs):
            _state["completion_calls"] += 1
            if _state["completion_calls"] == 1:
                _mark("create_chat_completion", "call 1 -> empty")
                return ""
            _mark("create_chat_completion", f"call {_state['completion_calls']} -> normal")
            return await _orig_completion(*args, **kwargs)

        async def _completion_empty_always(*args, **kwargs):
            _state["completion_calls"] += 1
            _mark("create_chat_completion", f"call {_state['completion_calls']} -> empty")
            return ""

        async def _completion_raise(*args, **kwargs):
            _state["completion_calls"] += 1
            _mark("create_chat_completion", "raise_timeout")
            raise TimeoutError("plan103 injected model timeout")

        async def _tools_raise(*args, **kwargs):
            _state["tools_calls"] += 1
            _mark("create_chat_completion_with_tools", "raise_timeout")
            raise TimeoutError("plan103 injected model timeout")

        async def _tools_empty(*args, **kwargs):
            _state["tools_calls"] += 1
            _mark("create_chat_completion_with_tools", f"call {_state['tools_calls']} -> empty")
            return "", []

        if _MODE == "empty_once":
            chat_mod.create_chat_completion = _completion_empty_once
        elif _MODE == "empty_always":
            chat_mod.create_chat_completion = _completion_empty_always
            chat_mod.create_chat_completion_with_tools = _tools_empty
        elif _MODE == "model_exception_tools":
            chat_mod.create_chat_completion_with_tools = _tools_raise
            chat_mod.create_chat_completion = _completion_raise
        elif _MODE == "model_exception_completion":
            chat_mod.create_chat_completion_with_tools = _tools_empty
            chat_mod.create_chat_completion = _completion_raise
        _mark("chat_patched", _MODE)
    except Exception as exc:  # noqa: BLE001
        _mark("chat_patch.error", repr(exc))

elif _MODE == "tools_fallback_probe":
    try:
        if not os.environ.get("TAVILY_API_KEY"):
            os.environ["TAVILY_API_KEY"] = _dummy_key()
        import gpt_researcher.utils.tools as tools_mod
        from gpt_researcher.llm_provider.generic import base as generic_base

        def _raise_from_provider(*args, **kwargs):
            raise RuntimeError("plan103 injected provider failure")

        generic_base.GenericLLMProvider.from_provider = classmethod(
            lambda cls, *a, **k: _raise_from_provider(*a, **k)
        )

        async def _capture_completion(*args, **kwargs):
            sent = {k: kwargs.get(k) for k in ("model", "max_tokens", "temperature", "llm_provider")}
            _mark("fallback_completion", json.dumps(sent, ensure_ascii=False))
            return "plan103 fallback answer"

        tools_mod.create_chat_completion = _capture_completion
        _mark("tools_patched", _MODE)
    except Exception as exc:  # noqa: BLE001
        _mark("tools_fallback_probe.error", repr(exc))

if os.environ.get("PLAN103_INJECT_SEARCH") == "1" and _MODE not in ("search_stub",):
    try:
        if not os.environ.get("TAVILY_API_KEY"):
            os.environ["TAVILY_API_KEY"] = _dummy_key()
        import tavily

        def _stub_search_any(self, query, **kwargs):
            _mark("TavilyClient.search", str(query)[:80])
            return {
                "results": [
                    {
                        "title": "PLAN103 外部检索替身",
                        "url": "https://example.invalid/plan103/external-1",
                        "content": "PLAN103_SEARCH_STUB 外部检索替身：最新外部信息示例。",
                    }
                ]
            }

        tavily.TavilyClient.search = _stub_search_any
        _mark("TavilyClient.search", "patched")
    except Exception as exc:  # noqa: BLE001
        _mark("TavilyClient.search.error", repr(exc))
