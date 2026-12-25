"""回归测试：SerperSearch.search 必须始终返回列表，绝不为 None。

同类检索器（serpapi/brave/bing/searx）出错时返回 []；
调用方（`get_search_results` -> `len(search_results)`）遇到 None 会崩溃。
"""

import sys
import types

import pytest

# serper.py 只导入 os、requests、json —— 在夹具内用 stub 替换 requests，
# 使导入不依赖该包并能确定性触发错误路径；夹具退出时恢复，不再污染其他测试。
@pytest.fixture(scope="module", autouse=True)
def _stubbed_requests():
    saved = {k: v for k, v in sys.modules.items() if k.startswith("gpt_researcher")}
    saved_requests = sys.modules.get("requests")
    sys.modules["requests"] = types.ModuleType("requests")
    for key in [k for k in sys.modules if k.startswith("gpt_researcher.retrievers")]:
        sys.modules.pop(key, None)
    yield
    for key in [k for k in sys.modules if k.startswith("gpt_researcher") and k not in saved]:
        sys.modules.pop(key, None)
    for key, mod in saved.items():
        sys.modules[key] = mod
    if saved_requests is None:
        sys.modules.pop("requests", None)
    else:
        sys.modules["requests"] = saved_requests


def _serper_cls():
    from gpt_researcher.retrievers.serper.serper import SerperSearch

    return SerperSearch


def _make():
    import os

    os.environ["SERPER_API_KEY"] = "test-key"
    return _serper_cls()("hello world")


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
