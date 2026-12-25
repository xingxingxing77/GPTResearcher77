"""计划 107 任务 1：工具契约与命中归一化。"""

from __future__ import annotations

import pytest

from gpt_researcher.context.context_model import Origin
from gpt_researcher.tools.contract import is_full_content_hit, normalize_hit


@pytest.mark.parametrize(
    "hit,url,content",
    [
        ({"href": "u", "body": "b"}, "u", "b"),
        ({"url": "u", "raw_content": "r"}, "u", "r"),
        ({"title": "t", "href": "u", "body": "b"}, "u", "b"),
        ({"url": "u", "content": "c", "title": "T"}, "u", "c"),
    ],
)
def test_normalize_hit_covers_all_key_spellings(hit, url, content):
    doc = normalize_hit(hit, origin=Origin.WEB)
    assert (doc.url, doc.content, doc.origin) == (url, content, Origin.WEB)


def test_is_full_content_hit_matches_legacy_rule():
    assert is_full_content_hit({"href": "u", "raw_content": "x" * 101}) is True
    assert is_full_content_hit({"href": "u", "raw_content": "x" * 100}) is False
    assert is_full_content_hit({"href": "u", "body": "摘要"}) is False
    assert is_full_content_hit({"raw_content": "x" * 101}) is False
