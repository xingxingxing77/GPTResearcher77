"""construct_subtopics 错误处理测试。

失败时，construct_subtopics 会返回原始的 `subtopics` 兜底值并记录错误。
过去的日志调用没有使用 f-string
("...\\n {e}")，于是记录的是字面量 "{e}" 而不是真实异常，同时还打印到了 stdout。
本测试锁定「记录真实异常文本」这一行为。
"""

import logging
import unittest

import pytest

from gpt_researcher.utils.llm import construct_subtopics


class _BrokenConfig:
    """配置替身：访问其属性时抛异常。

    construct_subtopics 会较早访问 config.smart_llm_model；在那里抛异常
    可稳定地把执行引入 except 分支。
    """

    def __getattr__(self, name):
        raise RuntimeError("boom-sentinel-12345")


@pytest.mark.asyncio
async def test_construct_subtopics_logs_real_exception(caplog):
    fallback = ["existing-subtopic"]
    with caplog.at_level(logging.ERROR):
        result = await construct_subtopics(
            task="t",
            data="d",
            config=_BrokenConfig(),
            subtopics=fallback,
        )

    # 返回兜底列表而不是崩溃。
    assert result == fallback

    # The ACTUAL exception text is logged, not the literal "{e}".
    joined = "\n".join(rec.getMessage() for rec in caplog.records)
    assert "boom-sentinel-12345" in joined
    assert "{e}" not in joined


if __name__ == "__main__":
    unittest.main()
