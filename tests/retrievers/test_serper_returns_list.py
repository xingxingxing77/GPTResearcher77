"""回归测试：SerperSearch.search 必须始终返回列表，绝不为 None。

同类检索器（serpapi/brave/bing/searx）出错时返回 []；
调用方（`get_search_results` -> `len(search_results)`）遇到 None 会崩溃。

说明：早期版本用模块级夹具把 `sys.modules["requests"]` 替换成空壳模块，
但导入 `gpt_researcher` 会间接加载 langchain_core，后者需要真实 requests
（HTTPError/Response），在 Linux CI 上会让后续测试全部 ImportError。
这里改为只 patch `serper.requests.request`，不再替换 sys.modules。
"""

import os

from gpt_researcher.retrievers.serper.serper import SerperSearch


def _make():
    os.environ["SERPER_API_KEY"] = "test-key"
    return SerperSearch("hello world")


def test_search_returns_list_when_response_none():
    from unittest.mock import patch

    s = _make()
    with patch(
        "gpt_researcher.retrievers.serper.serper.requests.request",
        return_value=None,
    ):
        out = s.search()
    assert out == []
    assert len(out) == 0  # would TypeError if None


def test_search_returns_list_when_body_unparseable():
    from unittest.mock import patch

    s = _make()

    class _Resp:
        text = "<<not json>>"

    with patch(
        "gpt_researcher.retrievers.serper.serper.requests.request",
        return_value=_Resp(),
    ):
        out = s.search()
    assert out == []


def test_search_returns_list_when_json_null():
    from unittest.mock import patch

    s = _make()

    class _Resp:
        text = "null"

    with patch(
        "gpt_researcher.retrievers.serper.serper.requests.request",
        return_value=_Resp(),
    ):
        out = s.search()
    assert out == []
