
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
        headers = {"retrievers": "tavily, exa"}
        result = get_retrievers(headers, _cfg())

        expected = [get_retriever("tavily"), get_retriever("exa")]
        self.assertEqual(result, expected)

        default = get_default_retriever()
        self.assertEqual(result[1], get_retriever("exa"))
        self.assertNotEqual(
            result[1].__name__ if result[1] else None,
            None,
        )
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
