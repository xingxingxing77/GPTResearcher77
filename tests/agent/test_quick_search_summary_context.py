
import asyncio
import unittest
from unittest.mock import AsyncMock, patch

from gpt_researcher.agent import GPTResearcher


class QuickSearchSummaryContextTests(unittest.TestCase):
    @patch("gpt_researcher.agent.get_search_results", new_callable=AsyncMock)
    @patch("gpt_researcher.tools.model_gateway.get_llm")
    @patch("langchain_openai.OpenAIEmbeddings")
    def test_summary_prompt_contains_real_retriever_fields(
        self, _mock_embeddings, mock_get_llm, mock_search
    ):
        mock_search.return_value = [
            {"href": "https://example.com/a", "body": "Alpha finding about rust."},
            {"href": "https://example.com/b", "body": "Beta finding about async."},
        ]
        mock_get_llm.return_value.get_chat_response = AsyncMock(return_value="summary")

        researcher = GPTResearcher(query="rust async")
        captured = {}

        def fake_quick_prompt(query, context):
            captured["context"] = context
            return f"PROMPT for {query}\n{context}"

        researcher.prompt_family.generate_quick_summary_prompt = fake_quick_prompt

        result = asyncio.run(
            researcher.quick_search("rust async", aggregated_summary=True)
        )

        self.assertEqual(result, "summary")
        ctx = captured["context"]
        self.assertIn("Alpha finding about rust.", ctx)
        self.assertIn("Beta finding about async.", ctx)
        self.assertIn("https://example.com/a", ctx)
        self.assertIn("https://example.com/b", ctx)


if __name__ == "__main__":
    unittest.main()
