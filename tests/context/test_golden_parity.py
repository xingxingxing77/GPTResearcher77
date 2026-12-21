"""P0 对拍基线：golden fixtures 的录制与比对。

契约 C4（M1 期间 context 文本与重构前逐字节等价）、C16（curate 分支等价）、
C17（快/慢路径等价）的裁决者。夹具由 tests/context/golden_harness.py 提供。

录制：GPT_RECORD_GOLDEN=1 python -m pytest tests/context/test_golden_parity.py
比对：python -m pytest tests/context/test_golden_parity.py
"""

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
    """web 路径·慢路径（总长 > 8000 触发嵌入过滤）→ context 字符串。"""
    random.seed(RANDOM_SEED)
    researcher = build_web_researcher(monkeypatch, short_content=False)
    context = await researcher.conduct_research()
    record_or_compare("web_slow", context)


@pytest.mark.asyncio
async def test_golden_web_fast_path(monkeypatch):
    """web 路径·快速路径（总长 < 8000 跳过压缩）→ context 字符串。"""
    random.seed(RANDOM_SEED)
    researcher = build_web_researcher(monkeypatch, short_content=True)
    context = await researcher.conduct_research()
    record_or_compare("web_fast", context)


@pytest.mark.asyncio
async def test_golden_vectorstore(monkeypatch):
    """langchain_vector_store 路径 → context 列表。"""
    random.seed(RANDOM_SEED)
    researcher = build_vectorstore_researcher(monkeypatch)
    context = await researcher.conduct_research()
    record_or_compare("vectorstore", context)


@pytest.mark.asyncio
async def test_golden_curated(monkeypatch):
    """web 路径 + cfg.curate_sources=True（LLM 重排）→ context 字符串（契约 C16）。"""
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
    """跨章节查重（WrittenContentCompressor）→ 相似已写内容列表。"""
    random.seed(RANDOM_SEED)
    researcher = build_web_researcher(monkeypatch, short_content=True)
    contents = await researcher.research_context.similar_written_contents(
        "当前子题：对拍夹具",
        ["第一章 对拍夹具", "第二章 契约测试"],
        WRITTEN_SECTIONS,
    )
    # 生产代码 set().union 后 list() 的顺序受 PYTHONHASHSEED 影响（决策 D7），
    # 夹具排序去噪，只对内容集合对拍；顺序修复在 M5（稳定去重）。
    record_or_compare("written_contents", sorted(contents))
