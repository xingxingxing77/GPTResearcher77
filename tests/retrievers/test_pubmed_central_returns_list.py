
import sys
import types

import pytest


@pytest.fixture(scope="module", autouse=True)
def _stubbed_requests():
    saved = {k: v for k, v in sys.modules.items() if k.startswith("gpt_researcher")}
    for key in [k for k in sys.modules if k.startswith("gpt_researcher.retrievers")]:
        sys.modules.pop(key, None)
    yield
    for key in [k for k in sys.modules if k.startswith("gpt_researcher") and k not in saved]:
        sys.modules.pop(key, None)
    for key, mod in saved.items():
        sys.modules[key] = mod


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
    assert len(out) == 0


def test_search_returns_list_when_empty_article_ids():
    from unittest.mock import patch

    PubMedCentralSearch = _pubmed_cls()
    s = PubMedCentralSearch("cancer")
    with patch.object(PubMedCentralSearch, "_search_articles", return_value=[]):
        out = s.search()
    assert out == []
