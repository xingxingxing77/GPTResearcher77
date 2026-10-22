"""回归测试：SerperSearch.search 必须始终返回列表，绝不为 None。

同类检索器（serpapi/brave/bing/searx）出错时返回 []；
调用方（`get_search_results` -> `len(search_results)`）遇到 None 会崩溃。
"""

import sys
import types
from unittest.mock import patch

# serper.py 只导入 os、requests、json —— 用 stub 替换 requests，使导入
# 不依赖该包，并能确定性地触发错误路径。
if "requests" not in sys.modules:
    sys.modules["requests"] = types.ModuleType("requests")

from gpt_researcher.retrievers.serper.serper import SerperSearch  # noqa: E402


def _make(monkeypatch_env):
    import os

    os.environ["SERPER_API_KEY"] = "test-key"
    return SerperSearch("hello world")


def test_search_returns_list_when_response_none():
    s = _make(None)
    with patch(
        "gpt_researcher.retrievers.serper.serper.requests.request",
        return_value=None,
    ):
        out = s.search()
    assert out == []
    assert len(out) == 0  # would TypeError if None


def test_search_returns_list_when_body_unparseable():
    s = _make(None)

    class _Resp:
        text = "<<not json>>"

    with patch(
        "gpt_researcher.retrievers.serper.serper.requests.request",
        return_value=_Resp(),
    ):
        out = s.search()
    assert out == []


def test_search_returns_list_when_json_null():
    s = _make(None)

    class _Resp:
        text = "null"

    with patch(
        "gpt_researcher.retrievers.serper.serper.requests.request",
        return_value=_Resp(),
    ):
        out = s.search()
    assert out == []
