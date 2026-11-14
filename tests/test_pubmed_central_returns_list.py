"""回归测试：PubMedCentralSearch.search 必须返回 []（绝不为 None）。

调用方（actions.query_processing.get_search_results -> List[Dict]）
与 stages.researcher（`len(search_results)`）遇到 None 会崩溃。
"""

import sys
import types

import pytest


@pytest.fixture(scope="module", autouse=True)
def _stubbed_requests():
    """夹具内替换 requests 并在退出时恢复，避免污染其他测试。"""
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


def _pubmed_cls():
    from gpt_researcher.retrievers.pubmed_central.pubmed_central import (
        PubMedCentralSearch,
    )

    return PubMedCentralSearch


def test_search_returns_list_when_no_article_ids():
    from unittest.mock import patch

    PubMedCentralSearch = _pubmed_cls()
    s = PubMedCentralSearch("cancer")
    with patch.object(PubMedCentralSearch, "_search_articles", return_value=None):
        out = s.search()
    assert out == []
    assert len(out) == 0  # would TypeError if None


def test_search_returns_list_when_empty_article_ids():
    from unittest.mock import patch

    PubMedCentralSearch = _pubmed_cls()
    s = PubMedCentralSearch("cancer")
    with patch.object(PubMedCentralSearch, "_search_articles", return_value=[]):
        out = s.search()
    assert out == []
