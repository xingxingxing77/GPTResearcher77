
import unittest

from gpt_researcher.actions.query_processing import _normalize_sub_queries


class TestNormalizeSubQueries(unittest.TestCase):
    def test_plain_list(self):
        self.assertEqual(
            _normalize_sub_queries(["a", "b"], "orig"),
            ["a", "b"],
        )

    def test_dict_with_queries_key(self):
        self.assertEqual(
            _normalize_sub_queries({"queries": ["a", "b"]}, "orig"),
            ["a", "b"],
        )

    def test_single_query_dict(self):
        self.assertEqual(
            _normalize_sub_queries({"query": "only one"}, "orig"),
            ["only one"],
        )

    def test_bare_string_response(self):
        self.assertEqual(
            _normalize_sub_queries("just a string", "orig"),
            ["just a string"],
        )

    def test_empty_string_falls_back_to_original_query(self):
        self.assertEqual(
            _normalize_sub_queries("", "original query"),
            ["original query"],
        )

    def test_none_falls_back_to_original_query(self):
        self.assertEqual(
            _normalize_sub_queries(None, "original query"),
            ["original query"],
        )

    def test_strips_and_drops_blanks(self):
        self.assertEqual(
            _normalize_sub_queries(["  a  ", "", "  ", "b"], "orig"),
            ["a", "b"],
        )

    def test_unrecognized_dict_shape_falls_back(self):
        self.assertEqual(
            _normalize_sub_queries({"unexpected": 1}, "original query"),
            ["original query"],
        )


if __name__ == "__main__":
    unittest.main()
