"""DetailedReport 全局编号 References 的回归测试。"""

import pytest

from backend.report_type.detailed_report.detailed_report import DetailedReport


class _FakeResearcher:
    def __init__(self, visited=None, conclusion="结论"):
        self.visited_urls = visited or set()
        self._conclusion = conclusion

    def table_of_contents(self, body):
        return "## Table of Contents\n"

    async def write_report_conclusion(self, body):
        return self._conclusion

    def add_references(self, report, visited_urls):
        refs = "\n\n## References\n\n" + "".join(
            f"- [{url}]({url})\n" for url in sorted(visited_urls)
        )
        return report + refs


def _make_report(visited=None, conclusion="结论"):
    report = object.__new__(DetailedReport)
    report.gpt_researcher = _FakeResearcher(visited, conclusion)
    return report


@pytest.mark.asyncio
async def test_construct_detailed_report_remaps_to_global_numbers():
    report = _make_report(visited={"https://a/"}, conclusion="结论 [2]")
    result = await report._construct_detailed_report(
        introduction="引言 [1]",
        introduction_sources=[("https://a/", "来源A")],
        subtopic_reports=[
            {
                "report": "章节一 [1] 和 [2]",
                "sources": [("https://b/", "来源B"), ("https://a/", "来源A")],
            },
            {
                "report": "章节二 [1]",
                "sources": [("https://c/", "来源C")],
            },
        ],
    )

    assert "引言 [1]" in result
    assert "章节一 [2] 和 [1]" in result
    assert "章节二 [3]" in result
    assert "结论 [2]" in result
    assert result.count("https://a/") == 1
    assert "[1] 来源A" in result
    assert "[2] 来源B" in result
    assert "[3] 来源C" in result


@pytest.mark.asyncio
async def test_construct_detailed_report_falls_back_to_url_list_without_citations():
    report = _make_report(visited={"https://a/", "https://b/"}, conclusion="结论")
    result = await report._construct_detailed_report(
        introduction="引言",
        introduction_sources=[("https://a/", "来源A")],
        subtopic_reports=[{"report": "章节", "sources": [("https://b/", "来源B")]}],
    )

    assert "## References" in result
    assert "- [https://a/](https://a/)" in result
    assert "- [https://b/](https://b/)" in result
    assert "[1] 来源A" not in result


@pytest.mark.asyncio
async def test_out_of_range_brackets_still_fall_back_to_url_list():
    report = _make_report(visited={"https://a/"}, conclusion="2025 年 [2025]")
    result = await report._construct_detailed_report(
        introduction="引言",
        introduction_sources=[("https://a/", "来源A")],
        subtopic_reports=[{"report": "章节", "sources": []}],
    )

    assert "- [https://a/](https://a/)" in result
    assert "[2025] 来源A" not in result


def test_remap_citations_skips_markdown_links():
    assert (
        DetailedReport._remap_citations("引用 [1]，链接 [1](https://x)", {1: 7})
        == "引用 [7]，链接 [1](https://x)"
    )


def test_build_global_sources_dedupes_by_url_and_title():
    global_sources, mappings = DetailedReport._build_global_sources([
        [("https://a/", "来源A")],
        [("https://b/", "来源B"), ("https://a/", "来源A2")],
        [("", "无源")],
        [("", "无源")],
    ])

    assert global_sources == [
        ("https://a/", "来源A"),
        ("https://b/", "来源B"),
        ("", "无源"),
    ]
    assert mappings == [{1: 1}, {1: 2, 2: 1}, {1: 3}, {1: 3}]


def test_strip_trailing_references_only_removes_tail():
    text = "章节一\n\n## References\n\n- 旧引用"
    assert DetailedReport._strip_trailing_references(text) == "章节一"
