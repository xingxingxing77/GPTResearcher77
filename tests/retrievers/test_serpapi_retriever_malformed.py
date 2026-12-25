"""SerpApiSearch 结果归一化的回归测试。

修复前，响应缺少 ``organic_results`` 会抛 KeyError；单条结果缺少
``title``/``link``/``snippet`` 也会抛 KeyError，使整个 ``search()``
调用中断。
"""
import importlib.util
import os
import pathlib
from unittest.mock import patch

# 直接导入模块，避免引入庞大的 gpt_researcher 包
# （它在导入时会拉起可选依赖）。
_SERPAPI_PATH = (
    pathlib.Path(__file__).resolve().parent.parent.parent
    / "gpt_researcher" / "retrievers" / "serpapi" / "serpapi.py"
)
_spec = importlib.util.spec_from_file_location("_serpapi_under_test", _SERPAPI_PATH)
_serpapi = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(_serpapi)
SerpApiSearch = _serpapi.SerpApiSearch


class _FakeResp:
    def __init__(self, payload):
        self.status_code = 200
        self._payload = payload

    def json(self):
        return self._payload


@patch.dict(os.environ, {"SERPAPI_API_KEY": "test-key"})
def test_serpapi_skips_results_missing_keys():
    payload = {
        "organic_results": [
            {"title": "A", "link": "https://a.example", "snippet": "sa"},
            {"title": "B", "link": "https://b.example"},  # missing snippet
            {"link": "https://c.example"},  # missing title + snippet
            {"title": "D", "snippet": "sd"},  # missing link -> skipped
        ]
    }
    with patch.object(_serpapi.requests, "get", return_value=_FakeResp(payload)):
        results = SerpApiSearch("q").search()

    assert len(results) == 3
    assert results[0] == {"title": "A", "href": "https://a.example", "body": "sa"}
    assert results[1]["body"] == ""
    assert results[2]["title"] == ""


@patch.dict(os.environ, {"SERPAPI_API_KEY": "test-key"})
def test_serpapi_no_organic_results_returns_empty():
    with patch.object(_serpapi.requests, "get", return_value=_FakeResp({})):
        assert SerpApiSearch("q").search() == []
