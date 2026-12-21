"""计划 110 任务 2：错误信号混入类、未配置异常与状态归类。"""

from __future__ import annotations

import requests
import pytest

from gpt_researcher.tools.adapters.search import (
    ErrorSignalMixin,
    RetrieverNotConfigured,
    classify,
)
from gpt_researcher.tools.contract import ToolStatus


class Resp:
    def __init__(self, status_code: int) -> None:
        self.status_code = status_code


@pytest.mark.parametrize(
    "error,status,http",
    [
        (requests.HTTPError("429", response=Resp(429)), ToolStatus.RATE_LIMITED, 429),
        (requests.HTTPError("401", response=Resp(401)), ToolStatus.NOT_CONFIGURED, 401),
        (requests.HTTPError("403", response=Resp(403)), ToolStatus.NOT_CONFIGURED, 403),
        (requests.HTTPError("500", response=Resp(500)), ToolStatus.FAILED, 500),
        (requests.Timeout("t"), ToolStatus.TIMEOUT, None),
        (TimeoutError("t"), ToolStatus.TIMEOUT, None),
        (requests.ConnectionError("c"), ToolStatus.FAILED, None),
        (ValueError("bad json"), ToolStatus.FAILED, None),
    ],
)
def test_classify(error, status, http):
    assert classify(error) == (status, http)


def test_mixin_records_fail_and_empty():
    class R(ErrorSignalMixin):
        pass

    r = R()
    assert r._empty() == []
    assert r.last_outcome is ToolStatus.EMPTY
    assert r.last_error is None
    assert r._fail(ValueError("x")) == []
    assert r.last_outcome is ToolStatus.FAILED
    assert r.last_error["type"] == "ValueError"
    assert r.last_error["message"] == "x"
    assert r.last_error["status"] is None
    r._reset_outcome()
    assert r.last_outcome is ToolStatus.OK
    assert r.last_error is None


def test_mixin_fail_accepts_explicit_outcome_and_string():
    class R(ErrorSignalMixin):
        pass

    r = R()
    assert r._fail("HTTP 502", outcome=ToolStatus.FAILED) == []
    assert r.last_outcome is ToolStatus.FAILED
    assert r.last_error["type"] == "Error"
    assert r.last_error["message"] == "HTTP 502"


def test_not_configured_carries_hint_in_message():
    exc = RetrieverNotConfigured("tavily", "TAVILY_API_KEY")
    assert exc.retriever == "tavily"
    assert exc.hint == "TAVILY_API_KEY"
    assert "TAVILY_API_KEY" in str(exc)
