"""回归测试：PubMedCentralSearch.search 必须返回 []（绝不为 None）。

调用方（actions.query_processing.get_search_results -> List[Dict]）
与 skills.researcher（`len(search_results)`）遇到 None 会崩溃。
"""

import sys
import types
from unittest.mock import patch

if "requests" not in sys.modules:
    sys.modules["requests"] = types.ModuleType("requests")

from gpt_researcher.retrievers.pubmed_central.pubmed_central import (  # noqa: E402
    PubMedCentralSearch,
)


def test_search_returns_list_when_no_article_ids():
    s = PubMedCentralSearch("cancer")
    with patch.object(PubMedCentralSearch, "_search_articles", return_value=None):
        out = s.search()
    assert out == []
    assert len(out) == 0  # would TypeError if None


def test_search_returns_list_when_empty_article_ids():
    s = PubMedCentralSearch("cancer")
    with patch.object(PubMedCentralSearch, "_search_articles", return_value=[]):
        out = s.search()
    assert out == []
