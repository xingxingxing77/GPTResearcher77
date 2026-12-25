"""CRWRetriever（fastCRW）结果归一化的回归测试。

修复前，缺少 ``url`` 键的来源会抛 KeyError，并被 ``search()``
中宽泛的 ``except`` 吞掉——导致同一响应中其他（有效）来源全部丢弃，
最终返回空列表。
"""
import importlib.util
import os
import pathlib
from unittest.mock import patch

# 直接导入模块，避免引入庞大的 gpt_researcher 包。
_CRW_PATH = (
    pathlib.Path(__file__).resolve().parent.parent.parent
    / "gpt_researcher" / "retrievers" / "crw" / "crw.py"
)
_spec = importlib.util.spec_from_file_location("_crw_under_test", _CRW_PATH)
_crw = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(_crw)
CRWRetriever = _crw.CRWRetriever


class _FakeResp:
    def __init__(self, payload):
        self._payload = payload

    def raise_for_status(self):
        return None

    def json(self):
        return self._payload


@patch.dict(os.environ, {"CRW_API_KEY": "test-key"})
def test_crw_skips_sources_missing_url():
    payload = {
        "success": True,
        "data": [
            {"url": "https://a.example", "markdown": "ma"},
            {"url": "https://b.example", "description": "db"},  # no markdown
            {"markdown": "orphan"},  # no url -> skipped, must not abort the rest
        ],
    }
    with patch.object(_crw.requests, "post", return_value=_FakeResp(payload)):
        results = CRWRetriever("q").search()

    assert results == [
        {"href": "https://a.example", "body": "ma"},
        {"href": "https://b.example", "body": "db"},
    ]
