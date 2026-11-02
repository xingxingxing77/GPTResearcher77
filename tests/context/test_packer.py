"""M2 单测：打包器（C8 tiktoken 计数 / C9 直通 / C11 非空与截断 / C12 丢弃记录）。

含"bug 证明"测试：旧词数裁剪对 10 万字中文不裁、新实现按预算精确裁剪。
"""

import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent))

from gpt_researcher.context.packer import Budget, Packable, count_tokens, pack


def make(text: str, key) -> Packable:
    return Packable(key=key, text=text)


# ---------------------------------------------------------------- C8 计数

def test_count_tokens_chinese_accurate():
    text = "上下文装配的每一步都必须可回放" * 100
    tokens = count_tokens(text)
    assert tokens > 0
    # 中文约 1 字/token：允许 ±20% 的分词器波动
    assert 0.8 * len(text) <= tokens <= 1.2 * len(text)


def test_count_tokens_empty():
    assert count_tokens("") == 0


def test_count_tokens_matches_tiktoken_ground_truth():
    import tiktoken

    text = "混合内容 mixed content 123 上下文"
    expected = len(tiktoken.get_encoding("o200k_base").encode(text))
    assert count_tokens(text) == expected


# ---------------------------------------------------------------- C9 直通

def test_pack_zero_budget_passthrough():
    items = [make("a" * 100, 1), make("b" * 100, 2)]
    result = pack(items, Budget(total_input=0))
    assert [i.key for i in result.kept] == [1, 2]
    assert result.dropped == []
    assert result.tokens_used == count_tokens("a" * 100) + count_tokens("b" * 100)


# ---------------------------------------------------------------- C11 非空 / 截断

def test_pack_never_empty_for_nonempty_input():
    big = "上下" * 60000  # ~120k token
    result = pack([make(big, 1)], Budget(total_input=1000))
    assert result.kept, "输入非空时输出不得为空（契约 C11）"
    assert count_tokens(result.kept[0].text) <= 1000
    assert ("1", "truncated_head") in [(str(k), r) for k, r in result.dropped]


def test_pack_keeps_newest_when_older_overflow():
    # 预算不依赖分词器比率假设：按实测 token 取 1.5 倍单条 → 只装得下最新一条
    older_text = "旧条目内容。" * 2000
    newer_text = "新条目内容。" * 2000
    one = count_tokens(older_text)
    result = pack(
        [make(older_text, 1), make(newer_text, 2)],
        Budget(total_input=int(one * 1.5)),
    )
    assert [i.key for i in result.kept] == [2]     # 保留最新
    assert (1, "dropped_older_over_budget") in result.dropped


def test_pack_keeps_all_within_budget_in_original_order():
    items = [make("一" * 100, 1), make("二" * 100, 2), make("三" * 100, 3)]
    result = pack(items, Budget(total_input=10000))
    assert [i.key for i in result.kept] == [1, 2, 3]
    assert result.dropped == []


def test_pack_truncates_on_token_boundary():
    text = "word " * 3000  # ~3000 token
    result = pack([make(text, 1)], Budget(total_input=100))
    assert len(result.kept) == 1
    assert count_tokens(result.kept[0].text) <= 100
    # token 边界还原后仍可解码为文本
    assert result.kept[0].text.startswith("word")


# ---------------------------------------------------------------- C12 dropped 记录

def test_pack_records_all_dropped_never_silent():
    items = [make("a" * 3000, 1), make("b" * 3000, 2), make("c" * 3000, 3), make("d" * 3000, 4)]
    result = pack(items, Budget(total_input=3500))  # 只装得下 ~1 条
    kept_keys = {i.key for i in result.kept}
    dropped_keys = {k for k, _ in result.dropped}
    assert kept_keys | dropped_keys == {1, 2, 3, 4}  # 每个条目要么保留要么有记录


def test_pack_dedup_fallback_records_duplicates():
    items = [make("x", 1), make("x", 1), make("x", 1)]
    result = pack(items, Budget(total_input=0))
    assert [i.key for i in result.kept] == [1]
    assert len([1 for k, r in result.dropped if r == "duplicate"]) == 2


# ---------------------------------------------------------------- bug 证明（D9/C10）

def test_old_word_trim_was_noop_for_chinese_and_new_pack_trims():
    """证明测试：10 万字中文上下文。

    旧实现（空格分词）把它数成 1 个"词"，25000 词上限完全不裁；
    新 packer 在同等规模预算下精确裁剪到预算内。
    """
    huge_chinese = "上下文管理" * 25000  # 10 万字符 ≈ 10 万 token
    assert len(huge_chinese.split()) == 1  # 旧词数计数的失效证据

    result = pack([make(huge_chinese, 1)], Budget(total_input=50_000))
    assert count_tokens(result.kept[0].text) <= 50_000
    assert count_tokens(result.kept[0].text) > 0


def test_default_budget_is_guardrail_not_constraint():
    """D1：默认 1M 预算下正常量上下文不被裁剪（护栏定位）。"""
    items = [make("字" * 10000, i) for i in range(10)]  # ~10 万 token
    result = pack(items, Budget(total_input=1_000_000))
    assert [i.key for i in result.kept] == list(range(10))
    assert result.dropped == []
