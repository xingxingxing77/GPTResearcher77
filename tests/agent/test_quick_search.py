import unittest
from unittest.mock import MagicMock, patch, AsyncMock
import asyncio
from gpt_researcher.agent import GPTResearcher
import os

class TestQuickSearch(unittest.TestCase):

    @patch('gpt_researcher.agent.get_search_results', new_callable=AsyncMock)
    @patch('gpt_researcher.tools.model_gateway.get_llm')
    @patch('langchain_openai.OpenAIEmbeddings')
    def test_quick_search_no_summary(self, mock_embeddings, mock_get_llm, mock_search):
        # 配置 mock
        mock_search.return_value = [{'title': 'Test Result', 'content': 'Content', 'url': 'http://test.com'}]

        # 用假配置初始化研究者，避免 API key 问题
        researcher = GPTResearcher(query="test query")

        # 不带摘要运行 quick_search
        results = asyncio.run(researcher.quick_search("test query", aggregated_summary=False))

        # 验证
        self.assertEqual(len(results), 1)
        self.assertEqual(results[0]['title'], 'Test Result')
        mock_get_llm.assert_not_called()

    @patch('gpt_researcher.agent.get_search_results', new_callable=AsyncMock)
    @patch('gpt_researcher.tools.model_gateway.get_llm')
    @patch('langchain_openai.OpenAIEmbeddings')
    def test_quick_search_with_summary(self, mock_embeddings, mock_get_llm, mock_search):
        # 配置 mock
        mock_search.return_value = [{'title': 'Test Result', 'content': 'Content', 'url': 'http://test.com'}]
        mock_get_llm.return_value.get_chat_response = AsyncMock(return_value="This is a summary.")

        # 初始化研究者
        researcher = GPTResearcher(query="test query")

        # 带摘要运行 quick_search
        summary = asyncio.run(researcher.quick_search("test query", aggregated_summary=True))

        # 验证
        self.assertEqual(summary, "This is a summary.")
        mock_get_llm.return_value.get_chat_response.assert_awaited_once()

    @patch('gpt_researcher.agent.get_search_results', new_callable=AsyncMock)
    @patch('langchain_openai.OpenAIEmbeddings')
    def test_quick_search_all_retrievers_merges_and_dedups(self, mock_embeddings, mock_search):
        # 两个检索器返回重叠结果；相同 URL 只应出现一次。
        mock_search.side_effect = [
            [
                {'title': 'A', 'body': 'a', 'href': 'http://dup.com'},
                {'title': 'B', 'body': 'b', 'href': 'http://b.com'},
            ],
            [
                {'title': 'A dup', 'body': 'a2', 'href': 'http://dup.com'},
                {'title': 'C', 'body': 'c', 'href': 'http://c.com'},
            ],
        ]

        researcher = GPTResearcher(query="test query")
        # 无视环境配置，强制使用两个检索器。
        researcher.retrievers = [MagicMock(__name__='R1'), MagicMock(__name__='R2')]

        results = asyncio.run(
            researcher.quick_search("test query", all_retrievers=True)
        )

        self.assertEqual(mock_search.await_count, 2)
        hrefs = [r.get('href') for r in results]
        self.assertEqual(hrefs.count('http://dup.com'), 1)
        self.assertEqual(len(results), 3)

    @patch('gpt_researcher.agent.get_search_results', new_callable=AsyncMock)
    @patch('langchain_openai.OpenAIEmbeddings')
    def test_quick_search_all_retrievers_skips_failing_retriever(self, mock_embeddings, mock_search):
        # 一个检索器抛异常；健康检索器的结果仍应返回。
        mock_search.side_effect = [
            RuntimeError("provider down"),
            [{'title': 'B', 'body': 'b', 'href': 'http://b.com'}],
        ]

        researcher = GPTResearcher(query="test query")
        researcher.retrievers = [MagicMock(__name__='R1'), MagicMock(__name__='R2')]

        results = asyncio.run(
            researcher.quick_search("test query", all_retrievers=True)
        )

        self.assertEqual(len(results), 1)
        self.assertEqual(results[0]['href'], 'http://b.com')

    @patch('gpt_researcher.agent.get_search_results', new_callable=AsyncMock)
    @patch('langchain_openai.OpenAIEmbeddings')
    def test_quick_search_single_retriever_ignores_all_flag(self, mock_embeddings, mock_search):
        # 只有一个检索器时，all_retrievers=True 会回退到主路径。
        mock_search.return_value = [{'title': 'Test', 'body': 'x', 'href': 'http://test.com'}]

        researcher = GPTResearcher(query="test query")
        researcher.retrievers = [MagicMock(__name__='R1')]

        results = asyncio.run(
            researcher.quick_search("test query", all_retrievers=True)
        )

        self.assertEqual(mock_search.await_count, 1)
        self.assertEqual(len(results), 1)


if __name__ == '__main__':
    unittest.main()
