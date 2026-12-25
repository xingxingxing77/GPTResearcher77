"""get_retrievers 空白处理的回归测试。

通过请求头传入的逗号分隔检索器列表（如 ``"tavily, exa"``）
过去会保留两侧空白，导致第一个之后的名字无法通过 ``get_retriever``
中的精确 ``match``，并静默回退到默认检索器。
配置路径本来就做了去空白；这些测试锁定请求头路径（以及单检索器值）
也具备相同行为。
"""

import unittest
from types import SimpleNamespace

from gpt_researcher.actions.retriever import (
    get_retrievers,
    get_retriever,
    get_default_retriever,
)


def _cfg(retrievers=None, retriever=None):
    return SimpleNamespace(retrievers=retrievers, retriever=retriever)


class GetRetrieversWhitespaceTests(unittest.TestCase):
    def test_header_comma_list_with_spaces_resolves_each_retriever(self):
        # "tavily, exa" -> 第二个名字带前导空格。
        headers = {"retrievers": "tavily, exa"}
        result = get_retrievers(headers, _cfg())

        expected = [get_retriever("tavily"), get_retriever("exa")]
        self.assertEqual(result, expected)

        # 有缺陷的旧行为会把未去空格的 " exa" 静默替换为默认检索器；
        # 断言这种情况没有发生。
        default = get_default_retriever()
        self.assertEqual(result[1], get_retriever("exa"))
        self.assertNotEqual(
            result[1].__name__ if result[1] else None,
            None,
        )
        # exa 不是默认检索器，正确解析结果必须与默认值不同
        self.assertNotEqual(get_retriever("exa"), default)

    def test_single_header_retriever_with_spaces_is_stripped(self):
        headers = {"retriever": "  tavily  "}
        result = get_retrievers(headers, _cfg())
        self.assertEqual(result, [get_retriever("tavily")])

    def test_blank_entries_are_dropped(self):
        headers = {"retrievers": "tavily, , exa,"}
        result = get_retrievers(headers, _cfg())
        self.assertEqual(result, [get_retriever("tavily"), get_retriever("exa")])

    def test_config_string_path_still_strips(self):
        result = get_retrievers({}, _cfg(retrievers="tavily, exa"))
        self.assertEqual(result, [get_retriever("tavily"), get_retriever("exa")])


if __name__ == "__main__":
    unittest.main()
