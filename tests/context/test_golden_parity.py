
import random

import pytest

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from golden_harness import (  # noqa: E402
    ORIGINAL_QUERY,
    RANDOM_SEED,
    WRITTEN_SECTIONS,
    build_vectorstore_researcher,
    build_web_researcher,
    record_or_compare,
)


@pytest.mark.asyncio
async def test_golden_web_slow_path(monkeypatch):
    random.seed(RANDOM_SEED)
    researcher = build_web_researcher(monkeypatch, short_content=False)
    context = await researcher.conduct_research()
    record_or_compare("web_slow", context)


@pytest.mark.asyncio
async def test_golden_web_fast_path(monkeypatch):
    random.seed(RANDOM_SEED)
    researcher = build_web_researcher(monkeypatch, short_content=True)
    context = await researcher.conduct_research()
    record_or_compare("web_fast", context)


@pytest.mark.asyncio
async def test_golden_vectorstore(monkeypatch):
    random.seed(RANDOM_SEED)
    researcher = build_vectorstore_researcher(monkeypatch)
    context = await researcher.conduct_research()
    record_or_compare("vectorstore", context)


@pytest.mark.asyncio
async def test_golden_curated(monkeypatch):
    from gpt_researcher.llm_provider.generic.base import GenericLLMProvider

    async def fake_curate_response(self, messages, stream, websocket=None, **kwargs):
        from golden_harness import CURATED_LLM_RESPONSE

        return CURATED_LLM_RESPONSE

    def _from_provider(cls, provider, chat_log=None, verbose=True, **kwargs):
        return cls(llm=None, chat_log=None, verbose=False)

    monkeypatch.setattr(GenericLLMProvider, "get_chat_response", fake_curate_response)
    monkeypatch.setattr(GenericLLMProvider, "from_provider", classmethod(_from_provider))
    random.seed(RANDOM_SEED)
    researcher = build_web_researcher(monkeypatch, short_content=False)
    researcher.cfg.curate_sources = True
    context = await researcher.conduct_research()
    record_or_compare("curated", context)


@pytest.mark.asyncio
async def test_golden_written_contents(monkeypatch):
    random.seed(RANDOM_SEED)
    researcher = build_web_researcher(monkeypatch, short_content=True)
    contents = await researcher.research_context.similar_written_contents(
        "当前子题：对拍夹具",
        ["第一章 对拍夹具", "第二章 契约测试"],
        WRITTEN_SECTIONS,
    )
    record_or_compare("written_contents", sorted(contents))
