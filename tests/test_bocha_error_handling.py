"""BoChaSearch 健壮性的回归测试。

与同类检索器（返回 ``[]`` 并对异常/空载荷使用 ``.get()``）不同，
BoChaSearch 直接索引 ``json_response["data"]["webPages"]
["value"]`` 且没有错误处理。非 200 响应、无法解析为 JSON 的响应体，
或缺这些键的载荷，都会以未捕获的 ``KeyError`` / ``JSONDecodeError``
让整轮研究崩溃。
"""

import os
from unittest.mock import MagicMock, patch

import pytest


def _make_search():
    with patch.dict(os.environ, {"BOCHA_API_KEY": "test-key"}):
        from gpt_researcher.retrievers.bocha.bocha import BoChaSearch

        return BoChaSearch("test query")


def test_missing_keys_returns_empty_list():
    search = _make_search()
    resp = MagicMock()
    resp.raise_for_status.return_value = None
    resp.json.return_value = {"unexpected": "shape"}  # no data.webPages.value

    with patch(
        "gpt_researcher.retrievers.bocha.bocha.requests.post", return_value=resp
    ):
        assert search.search() == []


def test_request_exception_returns_empty_list():
    import requests

    search = _make_search()
    with patch(
        "gpt_researcher.retrievers.bocha.bocha.requests.post",
        side_effect=requests.RequestException("boom"),
    ):
        assert search.search() == []


def test_valid_payload_is_normalized():
    search = _make_search()
    resp = MagicMock()
    resp.raise_for_status.return_value = None
    resp.json.return_value = {
        "data": {
            "webPages": {
                "value": [
                    {"name": "T", "url": "https://e.com", "snippet": "B"},
                    {"name": "T2", "url": "https://e2.com"},  # missing snippet
                ]
            }
        }
    }

    with patch(
        "gpt_researcher.retrievers.bocha.bocha.requests.post", return_value=resp
    ):
        results = search.search()

    assert results == [
        {"title": "T", "href": "https://e.com", "body": "B"},
        {"title": "T2", "href": "https://e2.com", "body": ""},
    ]
