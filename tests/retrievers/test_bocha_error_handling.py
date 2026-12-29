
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
    resp.json.return_value = {"unexpected": "shape"}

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
                    {"name": "T2", "url": "https://e2.com"},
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
