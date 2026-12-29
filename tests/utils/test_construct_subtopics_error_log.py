
import logging
import unittest

import pytest

from gpt_researcher.utils.llm import construct_subtopics


class _BrokenConfig:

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

    assert result == fallback

    joined = "\n".join(rec.getMessage() for rec in caplog.records)
    assert "boom-sentinel-12345" in joined
    assert "{e}" not in joined


if __name__ == "__main__":
    unittest.main()
