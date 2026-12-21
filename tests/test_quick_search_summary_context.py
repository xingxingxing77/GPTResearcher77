"""回归测试：quick_search 的聚合摘要必须包含真实结果数据。

所有 GPT-Researcher 搜索检索器返回的记录都以 ``href``（URL）
和 ``body``（内容）为键——从不使用 ``title``/``content``/``url``。
``quick_search`` 的聚合摘要路径过去用
``result.get('content')`` / ``result.get('url')`` 构造上下文，
导致对真实检索器输出而言所有字段都是空，LLM 实际在总结
``[1] :  ()``，完全没有来源数据。既有测试因为喂入了任何检索器都不会
产生的假 ``title``/``content``/``url`` 记录而掩盖了该问题。

本测试按真实检索器契约喂入数据，并断言 body/URL 确实进入了摘要提示词。
"""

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
        # 真实检索器的输出结构：href + body。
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
        # 有缺陷的旧行为会产生空上下文（"[1] :  () ]"）；现在这些内容必须出现。
        self.assertIn("Alpha finding about rust.", ctx)
        self.assertIn("Beta finding about async.", ctx)
        self.assertIn("https://example.com/a", ctx)
        self.assertIn("https://example.com/b", ctx)


if __name__ == "__main__":
    unittest.main()
