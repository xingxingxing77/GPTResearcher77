"""回归测试：GoogleSearch 必须对查询做 URL 编码。

Custom Search 请求 URL 过去用 f-string 直接拼入原始查询：
``...&q={search_query}&start=1``。查询中任何保留字符都会破坏请求：
  * ``&``（如 "AT&T"）会注入一个多余参数，
  * ``#`` 会截断其后的内容（锚点），
  * 空格会产生非法 URL。

这些测试通过检查交给 ``requests.get`` 的 URL，锁定正确的百分号编码。
"""

import os
import unittest
from unittest import mock
from urllib.parse import urlparse, parse_qs

from gpt_researcher.retrievers.google.google import GoogleSearch


class _Resp:
    status_code = 200
    text = '{"items": []}'


class GoogleSearchUrlEncodingTests(unittest.TestCase):
    def _search(self, query):
        env = {"GOOGLE_API_KEY": "k", "GOOGLE_CX_KEY": "c"}
        with mock.patch.dict(os.environ, env):
            gs = GoogleSearch(query)
        with mock.patch(
            "gpt_researcher.retrievers.google.google.requests.get",
            return_value=_Resp(),
        ) as m:
            gs.search()
        return m.call_args[0][0]  # the URL passed positionally

    def test_ampersand_in_query_is_encoded_not_split(self):
        url = self._search("AT&T market share")
        parsed = parse_qs(urlparse(url).query)
        # 整个查询必须作为一个 q 参数完整保留。
        self.assertEqual(parsed["q"], ["AT&T market share"])
        # "&T" 部分不得泄漏出多余顶层参数。
        self.assertNotIn("T", parsed)

    def test_hash_in_query_is_not_treated_as_fragment(self):
        url = self._search("python #1 framework")
        self.assertEqual(urlparse(url).fragment, "")
        parsed = parse_qs(urlparse(url).query)
        self.assertEqual(parsed["q"], ["python #1 framework"])
        # start 仍必须存在（旧的 bug 在 # 之后把它丢了）。
        self.assertEqual(parsed["start"], ["1"])

    def test_spaces_are_encoded(self):
        url = self._search("hello world")
        self.assertNotIn(" ", url)
        parsed = parse_qs(urlparse(url).query)
        self.assertEqual(parsed["q"], ["hello world"])


if __name__ == "__main__":
    unittest.main()
