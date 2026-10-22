"""add_references 输出顺序确定性的回归测试。

``visited_urls`` 是集合，直接迭代会使报告 References 章节的顺序
在每次运行时变化。add_references 必须以稳定（已排序）的顺序输出 URL。
"""

from gpt_researcher.actions.markdown_processing import add_references


def test_add_references_renders_in_sorted_order():
    urls = {"https://c.example", "https://a.example", "https://b.example"}
    out = add_references("# Report", urls)

    expected_tail = (
        "\n\n\n## References\n\n"
        "- [https://a.example](https://a.example)\n"
        "- [https://b.example](https://b.example)\n"
        "- [https://c.example](https://c.example)\n"
    )
    assert out == "# Report" + expected_tail


def test_add_references_stable_across_equivalent_sets():
    # 两个集合的插入顺序不同但内容相等，迭代顺序可能不同；
    # 渲染出的参考文献必须完全一致。
    urls1 = set()
    for u in ("https://z.example", "https://m.example", "https://a.example"):
        urls1.add(u)
    urls2 = set()
    for u in ("https://a.example", "https://z.example", "https://m.example"):
        urls2.add(u)

    assert add_references("# R", urls1) == add_references("# R", urls2)
