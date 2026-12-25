"""plan/41/43：gate_llm 额度治理、内层超时与空文本重试单测（不联网）。"""

from __future__ import annotations

import httpx
import pytest

from gpt_researcher.memory import gate_llm


def text_payload(text: str, stop_reason: str = "end_turn", out_tokens: int = 5) -> dict:
    return {
        "content": [{"type": "text", "text": text}],
        "stop_reason": stop_reason,
        "usage": {"input_tokens": 10, "output_tokens": out_tokens},
    }


class FakeResponse:
    def __init__(self, status_code: int = 200, payload: dict | None = None):
        self.status_code = status_code
        self._payload = payload or {}

    def json(self) -> dict:
        return self._payload


class FakeAsyncClient:
    calls: list[dict] = []
    script: list = []

    def __init__(self, *args, **kwargs):
        pass

    async def __aenter__(self):
        return self

    async def __aexit__(self, *exc):
        return False

    async def post(self, url, headers=None, json=None):
        FakeAsyncClient.calls.append(dict(json or {}))
        item = FakeAsyncClient.script.pop(0)
        if isinstance(item, Exception):
            raise item
        return item


@pytest.fixture(autouse=True)
def patched(monkeypatch):
    FakeAsyncClient.calls = []
    FakeAsyncClient.script = []
    monkeypatch.setattr(gate_llm.httpx, "AsyncClient", FakeAsyncClient)

    async def _no_sleep(_seconds):
        return None

    monkeypatch.setattr(gate_llm.asyncio, "sleep", _no_sleep)
    monkeypatch.setenv("ARK_API_KEY", "test-key")


def make_call():
    return gate_llm.make_anthropic_gate_call(model="glm-5.3-flash")


@pytest.mark.asyncio
async def test_quota_floor_is_16384():
    FakeAsyncClient.script = [FakeResponse(200, text_payload("[0, 2]"))]
    out = await make_call()(
        messages=[{"role": "user", "content": "q"}], model="ignored",
        max_tokens=120, temperature=0.0,
    )
    assert out == "[0, 2]"
    assert FakeAsyncClient.calls[0]["max_tokens"] == 16384


@pytest.mark.asyncio
async def test_empty_text_retries_with_doubled_quota():
    FakeAsyncClient.script = [
        FakeResponse(200, text_payload("")),
        FakeResponse(200, text_payload("[1]", out_tokens=7)),
    ]
    out = await make_call()(
        messages=[{"role": "user", "content": "q"}], model="ignored", max_tokens=120,
    )
    assert out == "[1]"
    assert [c["max_tokens"] for c in FakeAsyncClient.calls] == [16384, 32768]


@pytest.mark.asyncio
async def test_max_tokens_stop_reason_retries():
    FakeAsyncClient.script = [
        FakeResponse(200, text_payload("[", stop_reason="max_tokens")),
        FakeResponse(200, text_payload("[0]")),
    ]
    out = await make_call()(
        messages=[{"role": "user", "content": "q"}], model="ignored", max_tokens=120,
    )
    assert out == "[0]"
    assert len(FakeAsyncClient.calls) == 2


@pytest.mark.asyncio
async def test_double_empty_raises_and_caps_attempts():
    FakeAsyncClient.script = [
        FakeResponse(200, text_payload("")),
        FakeResponse(200, text_payload("")),
    ]
    with pytest.raises(RuntimeError, match="空文本"):
        await make_call()(
            messages=[{"role": "user", "content": "q"}], model="ignored", max_tokens=120,
        )
    assert len(FakeAsyncClient.calls) == 2


@pytest.mark.asyncio
async def test_network_error_retries_once():
    FakeAsyncClient.script = [
        httpx.ConnectError("boom"),
        FakeResponse(200, text_payload("[3]")),
    ]
    out = await make_call()(
        messages=[{"role": "user", "content": "q"}], model="ignored", max_tokens=120,
    )
    assert out == "[3]"
    assert len(FakeAsyncClient.calls) == 2


@pytest.mark.asyncio
async def test_cost_callback_counts_retried_empty_call():
    costs: list[float] = []
    FakeAsyncClient.script = [
        FakeResponse(200, text_payload("")),
        FakeResponse(200, text_payload("[0]", out_tokens=7)),
    ]
    await make_call()(
        messages=[{"role": "user", "content": "q"}], model="ignored", max_tokens=120,
        cost_callback=costs.append,
    )
    assert costs == [15.0, 17.0]


# ---------- 判定层改用 OpenCode Go 订阅（2026-12-25） ----------


class FakeChatResponse:
    def __init__(self, status_code=200, payload=None):
        self.status_code = status_code
        self._payload = payload or {}
        self.text = ""

    def json(self):
        return self._payload


class FakeChatClient:
    calls: list[dict] = []
    script: list = []

    def __init__(self, *args, **kwargs):
        pass

    async def __aenter__(self):
        return self

    async def __aexit__(self, *exc):
        return False

    async def post(self, url, headers=None, json=None):
        FakeChatClient.calls.append({"url": url, "headers": dict(headers or {}), "json": dict(json or {})})
        item = FakeChatClient.script.pop(0)
        if isinstance(item, Exception):
            raise item
        return item


@pytest.fixture
def opencode_env(monkeypatch):
    FakeChatClient.calls = []
    FakeChatClient.script = []
    monkeypatch.setattr(gate_llm.httpx, "AsyncClient", FakeChatClient)

    async def _no_sleep(_seconds):
        return None

    monkeypatch.setattr(gate_llm.asyncio, "sleep", _no_sleep)
    monkeypatch.setenv("OPENCODE_BASE_URL", "https://opencode.ai/zen/go/v1")
    monkeypatch.setenv("OPENCODE_API_KEY", "oc-test")
    monkeypatch.setenv("OPENCODE_MODEL", "deepseek-v4.1-flash")


@pytest.mark.asyncio
async def test_opencode_gate_call_sends_session_header_and_large_quota(opencode_env):
    FakeChatClient.script = [
        FakeChatResponse(
            200,
            {
                "choices": [{"message": {"content": "[0, 2]"}}],
                "usage": {"prompt_tokens": 10, "completion_tokens": 5},
            },
        )
    ]
    call = gate_llm.make_opencode_gate_call()
    out = await call(
        messages=[{"role": "user", "content": "q"}], model="ignored", max_tokens=120
    )
    assert out == "[0, 2]"
    sent = FakeChatClient.calls[0]
    assert sent["url"] == "https://opencode.ai/zen/go/v1/chat/completions"
    assert sent["headers"]["Authorization"] == "Bearer oc-test"
    assert sent["headers"]["x-opencode-session"]
    assert sent["json"]["model"] == "deepseek-v4.1-flash"
    assert sent["json"]["max_tokens"] >= 65536


@pytest.mark.asyncio
async def test_build_memory_gate_call_uses_opencode_by_default(opencode_env):
    from types import SimpleNamespace

    cfg = SimpleNamespace(memory_llm_gate_provider="opencode", memory_llm_gate_model="")
    call = gate_llm.build_memory_gate_call(cfg)
    assert call is not None
    FakeChatClient.script = [
        FakeChatResponse(200, {"choices": [{"message": {"content": "[]"}}]})
    ]
    assert await call(messages=[{"role": "user", "content": "q"}], model="x") == "[]"
