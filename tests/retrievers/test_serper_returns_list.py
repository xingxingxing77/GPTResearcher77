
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
    assert len(out) == 0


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
