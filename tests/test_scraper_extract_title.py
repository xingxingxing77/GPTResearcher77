"""抓取器标题提取测试。

`extract_title` 的返回标注为 `-> str`，其结果会进入所有抓取后端的
图片 alt 文本与文档元数据。空的 `<title></title>` 没有文本节点，
会使 `soup.title.string` 返回 `None`，破坏字符串契约并把 `None`
传播到下游。
"""

import unittest

from bs4 import BeautifulSoup

from gpt_researcher.scraper.utils import extract_title


def _title(html: str) -> str:
    return extract_title(BeautifulSoup(html, "html.parser"))


class TestExtractTitle(unittest.TestCase):
    def test_simple_title(self):
        self.assertEqual(_title("<title>Hello</title>"), "Hello")

    def test_empty_title_returns_empty_string_not_none(self):
        result = _title("<title></title>")
        self.assertIsNotNone(result)
        self.assertEqual(result, "")

    def test_no_title_tag(self):
        self.assertEqual(_title("<html><body>x</body></html>"), "")

    def test_title_is_whitespace_stripped(self):
        self.assertEqual(_title("<title>   spaced   </title>"), "spaced")

    def test_always_returns_str(self):
        for html in ("<title>Hello</title>", "<title></title>", "<html></html>"):
            self.assertIsInstance(_title(html), str)


if __name__ == "__main__":
    unittest.main()
