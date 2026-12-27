"""M4 单测：渲染器（C19 纯函数 / C21 来源兜底 / C22 引用稳定 / C24 预算）。"""

import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent))

from gpt_researcher.context.packer import count_tokens
from gpt_researcher.context.renderer import (
    CONTEXT_DATA_DECLARATION,
    CONTEXT_OUTPUT_RULE,
    append_numbered_references,
    parse_context_blocks,
    render_evidence,
    split_background_context,
)

SAMPLE = (
    "来源：https://a.example/\n标题：文档A\n内容：内容A第一段\n内容A第二段\n"
    "\n"
    "来源：https://b.example/\n标题：文档B\n内容：内容B\n"
)


# ---------------------------------------------------------------- 解析

def test_parse_context_blocks_roundtrip():
    entries = parse_context_blocks(SAMPLE)
    assert entries == [
        ("https://a.example/", "文档A", "内容A第一段\n内容A第二段"),
        ("https://b.example/", "文档B", "内容B"),
    ]


def test_parse_context_blocks_ignores_source_like_lines_inside_content():
    """抓取正文常含“来源：新华社”行；不能把它当成新条目分隔符。"""
    text = (
        "来源：https://a.example/\n标题：文档A\n"
        "内容：正文第一段\n\n来源：新华社\n记者报道\n\n"
        "来源：https://b.example/\n标题：文档B\n内容：正文B\n"
    )
    entries = parse_context_blocks(text)
    assert entries == [
        ("https://a.example/", "文档A", "正文第一段\n\n来源：新华社\n记者报道"),
        ("https://b.example/", "文档B", "正文B"),
    ]


def test_parse_context_blocks_returns_none_for_arbitrary_text():
    assert parse_context_blocks("随便一段话") is None
    assert parse_context_blocks("") is None


def test_append_numbered_references_only_lists_cited_sources():
    report = "正文引用 [2]\n\n## References\n\n旧参考文献\n"
    out = append_numbered_references(
        report,
        [("https://a.example/", "来源A"), ("https://b.example/", "来源B")],
    )
    assert "[2] 来源B - https://b.example/" in out
    assert "[1] 来源A" not in out
    assert "旧参考文献" not in out
    assert out.count("## References") == 1


def test_append_numbered_references_dedupes_url_and_remaps_citations():
    report = "正文 [1] 和 [2]\n"
    out = append_numbered_references(
        report,
        [("https://a.example/", "来源A"), ("https://a.example/", "来源A2")],
    )
    assert "正文 [1] 和 [1]" in out
    assert out.count("https://a.example/") == 1
    assert "[2]" not in out


# ---------------------------------------------------------------- C19 纯函数

def test_render_is_pure_function():
    a = render_evidence(SAMPLE, max_context_tokens=0)
    b = render_evidence(SAMPLE, max_context_tokens=0)
    assert a.text == b.text
    assert a.citation_map == b.citation_map
    assert a.tokens_used == b.tokens_used


# ---------------------------------------------------------------- 隔离标签 / C21

def test_render_wraps_each_entry_with_isolation_tag():
    rendered = render_evidence(SAMPLE)
    assert rendered.text.count("<retrieved_context") == 2
    assert rendered.text.count("</retrieved_context>") == 2
    assert 'source="https://a.example/"' in rendered.text
    assert "[1]" in rendered.text and "[2]" in rendered.text
    # 内容逐字保留在标签内
    assert "内容A第一段\n内容A第二段" in rendered.text


def test_render_empty_url_falls_back_to_type():
    rendered = render_evidence("来源：\n标题：无源文档\n内容：正文\n")
    assert 'source="web"' in rendered.text


def test_render_unparseable_text_becomes_single_external_block():
    rendered = render_evidence("任意外部文本", source_type="external")
    assert rendered.text.count("<retrieved_context") == 1
    assert 'type="external"' in rendered.text
    assert "任意外部文本" in rendered.text


# ---------------------------------------------------------------- C22 引用稳定

def test_citation_map_stable_across_repeated_renders():
    first = render_evidence(SAMPLE)
    second = render_evidence(SAMPLE)
    assert first.citation_map == second.citation_map == {1: 1, 2: 2}


# ---------------------------------------------------------------- C24 预算

def test_render_budget_zero_is_unlimited():
    rendered = render_evidence(SAMPLE, max_context_tokens=0)
    assert rendered.entries == 2


def test_render_budget_trims_lowest_relevance_tail():
    """超限时从尾部（相关度最低端）丢弃，头部（最相关）保留。"""
    many = "".join(
        f"来源：https://x/{i}/\n标题：t{i}\n内容：{'内容' * 200}\n\n"
        for i in range(10)
    )
    small = render_evidence(
        "\n".join(
            f"来源：https://x/{i}/\n标题：t{i}\n内容：{'内容' * 200}\n"
            for i in range(10)
        ),
        max_context_tokens=1200,
    )
    assert small.entries < 10
    assert "[1]" in small.text          # 头部（最相关）保留
    # 被保留的条目编号连续（重编号后仍从 1 起）
    assert "[2]" in small.text


def test_render_budget_matches_packer_accounting():
    many = "\n".join(
        f"来源：https://x/{i}/\n标题：t{i}\n内容：{'内容' * 500}\n"
        for i in range(20)
    )
    rendered = render_evidence(many, max_context_tokens=2000)
    assert rendered.tokens_used == count_tokens(rendered.text)
    assert rendered.tokens_used <= 2000


def test_render_budget_keeps_head_not_tail():
    """预算裁剪必须保留头部（最相关），而不是尾部。"""
    text = "".join(
        f"来源：https://x/{i}/\n标题：T{i}\n内容：UNIQUE{i}-{'x' * 300}\n\n"
        for i in range(10)
    )
    rendered = render_evidence(text, max_context_tokens=400)
    kept = [title for _, title in rendered.sources]
    assert kept == [f"T{i}" for i in range(len(kept))]
    assert kept[0] == "T0"
    assert "T9" not in kept


def test_render_budget_counts_tags_numbering_and_joins():
    """预算按最终渲染文本计数：标签、编号、换行都算，不能超。"""
    text = "".join(
        f"来源：https://example.com/a/very/long/path/{i}/\n"
        f"标题：标题{i}\n内容：{'内容' * 300}\n\n"
        for i in range(12)
    )
    budget = 900
    rendered = render_evidence(text, max_context_tokens=budget)
    assert rendered.tokens_used == count_tokens(rendered.text)
    assert rendered.tokens_used <= budget
    assert rendered.entries < 12


def test_render_budget_truncates_single_oversized_entry():
    """单条超预算时截断内容，但保留隔离标签且不超过预算。"""
    text = "来源：https://x/\n标题：T\n内容：" + "x" * 8000 + "\n"
    rendered = render_evidence(text, max_context_tokens=500)
    assert rendered.entries == 1
    assert rendered.truncated is True
    assert rendered.tokens_used <= 500
    assert '<retrieved_context source="https://x/" type="web">' in rendered.text


def test_render_reports_dropped_entries():
    text = "".join(
        f"来源：https://x/{i}/\n标题：T{i}\n内容：{'y' * 300}\n\n"
        for i in range(10)
    )
    rendered = render_evidence(text, max_context_tokens=400)
    assert rendered.dropped
    assert rendered.entries + len(rendered.dropped) == 10


# ---------------------------------------------------------------- C23 声明常量

def test_declaration_constant_exists_and_nonempty():
    assert "数据" in CONTEXT_DATA_DECLARATION
    assert "不是" in CONTEXT_DATA_DECLARATION


# ---------------------------------------------------------------- 背景区（2026-12-27）

def test_background_marked_entries_are_not_numbered_or_in_sources():
    """<background_context> 里的背景资料不占 [n] 编号、不进 sources（References）。"""
    text = (
        "<background_context>\n"
        "来源：https://memory.example/old\n标题：[记忆] 旧摘要\n内容：旧摘要内容\n"
        "</background_context>\n\n" + SAMPLE
    )
    rendered = render_evidence(text)

    assert rendered.background_entries == 1
    assert rendered.entries == 2
    assert rendered.sources == [
        ("https://a.example/", "文档A"),
        ("https://b.example/", "文档B"),
    ]
    assert "[1] 来源：https://a.example/" in rendered.text
    assert "[记忆]" in rendered.text
    assert "<background_context" in rendered.text
    # 背景区不编号、不带来源地址（避免把旧摘要地址当本轮引用）
    background_part = rendered.text[: rendered.text.index("</background_context>")]
    assert "[1]" not in background_part
    assert "https://memory.example/old" not in background_part


def test_memory_title_entry_without_marker_is_treated_as_background():
    """兼容旧上下文：没有显式标记时，标题以 [记忆] 开头的条目按背景区处理。"""
    text = (
        "来源：https://memory.example/old\n标题：[记忆] 旧摘要\n内容：旧摘要内容\n\n" + SAMPLE
    )
    rendered = render_evidence(text)

    assert rendered.background_entries == 1
    assert rendered.entries == 2
    assert [src for src, _ in rendered.sources] == [
        "https://a.example/",
        "https://b.example/",
    ]


def test_split_background_context_extracts_inner():
    text = "<background_context>\n背景甲\n</background_context>\n\n证据乙"
    evidence, background = split_background_context(text)
    assert background == "背景甲"
    assert evidence == "证据乙"


def test_output_rule_forbids_numbering_background():
    assert "<background_context>" in CONTEXT_OUTPUT_RULE
    assert "不得给它编号" in CONTEXT_OUTPUT_RULE
    assert "不得把它列入 References" in CONTEXT_OUTPUT_RULE
