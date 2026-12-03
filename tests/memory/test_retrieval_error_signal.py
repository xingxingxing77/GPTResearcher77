"""plan/62：检索失败信号透出与 zero_reason 判定单测。"""

from __future__ import annotations

import requests

from gpt_researcher.config.variables.default import DEFAULT_CONFIG
from gpt_researcher.context.research_context import ResearchContext
from gpt_researcher.retrievers.custom.custom import CustomRetriever


class _Response:
    def __init__(self, status_code: int, payload=None, fail: bool = False) -> None:
        self.status_code = status_code
        self._payload = payload
        self._fail = fail

    def raise_for_status(self) -> None:
        if self._fail:
            err = requests.HTTPError(f"{self.status_code} error")
            err.response = self
            raise err

    def json(self):
        return self._payload


def _make(monkeypatch, fake_get) -> CustomRetriever:
    monkeypatch.setenv("RETRIEVER_ENDPOINT", "http://fake.local/search")
    monkeypatch.setattr(
        "gpt_researcher.retrievers.custom.custom.requests.get", fake_get
    )
    return CustomRetriever("查询")


def test_custom_retriever_records_http_500(monkeypatch) -> None:
    retriever = _make(monkeypatch, lambda *a, **k: _Response(500, fail=True))
    assert retriever.search() == []
    assert retriever.last_error is not None
    assert retriever.last_error["status"] == 500
    assert retriever.last_error["type"] == "HTTPError"


def test_custom_retriever_empty_200_has_no_error(monkeypatch) -> None:
    retriever = _make(monkeypatch, lambda *a, **k: _Response(200, payload=[]))
    assert retriever.search() == []
    assert retriever.last_error is None


def test_custom_retriever_records_timeout(monkeypatch) -> None:
    def fake_get(*args, **kwargs):
        raise requests.Timeout("timed out")

    retriever = _make(monkeypatch, fake_get)
    assert retriever.search() == []
    assert retriever.last_error is not None
    assert retriever.last_error["type"] == "Timeout"
    assert retriever.last_error["status"] is None


def test_zero_reason_classification() -> None:
    rc = ResearchContext(core_query="q")

    rc.begin_sub_query("有错误")
    rc.finish_sub_query(
        "有错误", "done", retrieval_errors=["HTTP500"], retriever_error_signal=True
    )
    assert rc.state.sub_queries[0].zero_reason == "retrieval_error"
    assert rc.state.sub_queries[0].retrieval_errors == ["HTTP500"]

    rc.begin_sub_query("确认无资料")
    rc.finish_sub_query("确认无资料", "done", retriever_error_signal=True)
    assert rc.state.sub_queries[1].zero_reason == "no_evidence"

    rc.begin_sub_query("无法判断")
    rc.finish_sub_query("无法判断", "done", retriever_error_signal=False)
    assert rc.state.sub_queries[2].zero_reason == "unknown"

    rc.begin_sub_query("处理失败")
    rc.finish_sub_query("处理失败", "failed", fail_reason="boom")
    assert rc.state.sub_queries[3].zero_reason == "processing_error"


def test_working_memory_default_on() -> None:
    assert DEFAULT_CONFIG["WORKING_MEMORY_LEDGER"] is True
