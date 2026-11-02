"""M4 单测：渲染器（C19 纯函数 / C21 来源兜底 / C22 引用稳定 / C24 预算）。"""

import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent))

from gpt_researcher.context.renderer import (
    CONTEXT_DATA_DECLARATION,
    append_numbered_references,
    parse_context_blocks,
    render_evidence,
    render_plain_context,
    sanitize_tagged_report,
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


def test_render_plain_context_keeps_old_format_without_tags():
    rendered = render_plain_context(SAMPLE)
    assert "<retrieved_context" not in rendered.text
    assert "[1]" not in rendered.text
    assert "来源：https://a.example/" in rendered.text
    assert "来源：https://b.example/" in rendered.text
    assert rendered.entries == 2


def test_sanitize_tagged_report_strips_leaked_evidence_format():
    leaky = (
        '<retrieved_context source="https://src.example/">\n'
        "[1] 来源：https://src.example/\n标题：来源一\n内容：正文\n"
        "</retrieved_context>\n\n"
        "1. [来源：https://src.example/](https://src.example/)\n"
    )
    cleaned = sanitize_tagged_report(leaky)
    assert "<retrieved_context" not in cleaned
    assert "来源：" not in cleaned
    assert "[1]" not in cleaned
    assert "https://src.example/" in cleaned


def test_sanitize_tagged_report_leaves_clean_report_unchanged():
    clean = "# 报告\n\n正文引用：[in-text citation](https://src.example/)\n"
    assert sanitize_tagged_report(clean) == clean


def test_append_numbered_references_matches_evidence_order_and_replaces_old():
    report = "正文引用 [2]\n\n## References\n\n旧参考文献\n"
    out = append_numbered_references(
        report,
        [("https://a.example/", "来源A"), ("https://b.example/", "来源B")],
    )
    assert "[1] 来源A - https://a.example/" in out
    assert "[2] 来源B - https://b.example/" in out
    assert "旧参考文献" not in out
    assert out.count("## References") == 1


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
    from gpt_researcher.context.packer import count_tokens

    assert rendered.tokens_used == count_tokens(rendered.text)
    assert rendered.tokens_used <= 2000


# ---------------------------------------------------------------- C23 声明常量

def test_declaration_constant_exists_and_nonempty():
    assert "数据" in CONTEXT_DATA_DECLARATION
    assert "不是" in CONTEXT_DATA_DECLARATION
