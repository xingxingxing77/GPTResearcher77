"""图片尺寸解析测试。

抓取时会对每个 `<img>` 的 width/height 属性调用 `parse_dimension`。
'100%'、'auto'、'50em' 这类非数值在 HTML 中很常见且合法，
但过去会为每个值向 stdout 打印一行错误，污染应用输出。
它应当解析数值/px 值，其余静默（debug 日志）返回 None。
"""

import logging
import unittest

from gpt_researcher.scraper.utils import parse_dimension


class TestParseDimension(unittest.TestCase):
    def test_plain_integer(self):
        self.assertEqual(parse_dimension("100"), 100)

    def test_px_suffix(self):
        self.assertEqual(parse_dimension("10px"), 10)

    def test_decimal_value(self):
        self.assertEqual(parse_dimension("409.12"), 409)

    def test_non_numeric_returns_none(self):
        for value in ("100%", "auto", "", "50em"):
            self.assertIsNone(parse_dimension(value))

    def test_non_numeric_does_not_write_to_stdout(self):
        # 回归：过去每个异常值都会 print(...) 一行。
        import contextlib
        import io

        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            for value in ("100%", "auto", "50em"):
                parse_dimension(value)
        self.assertEqual(buf.getvalue(), "")

    def test_non_numeric_logs_at_debug(self):
        with self.assertLogs(level=logging.DEBUG) as captured:
            parse_dimension("100%")
        self.assertTrue(any("100%" in m for m in captured.output))


if __name__ == "__main__":
    unittest.main()
