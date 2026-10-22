import os
import asyncio
import pytest
from unittest.mock import AsyncMock
from gpt_researcher.agent import GPTResearcher
from backend.server.server_utils import CustomLogsHandler
from typing import List, Dict, Any

# 定义要测试的报告类型
report_types = ["research_report", "subtopic_report"]

# 定义用于测试的通用查询与来源
query = "what is gpt-researcher"


@pytest.mark.asyncio
@pytest.mark.parametrize("report_type", report_types)
async def test_gpt_researcher(report_type):
    mock_websocket = AsyncMock()
    custom_logs_handler = CustomLogsHandler(mock_websocket, query)
    # 创建 GPTResearcher 实例
    researcher = GPTResearcher(
        query=query,
        query_domains=["github.com"],
        report_type=report_type,
        websocket=custom_logs_handler,
    )

    # 执行研究并撰写报告
    await researcher.conduct_research()
    report = await researcher.write_report()

    print(researcher.visited_urls)
    print(report)

    # 检查报告是否包含查询的一部分
    assert "gpt-researcher" in report

    # 检查是否至少有一个 URL 以 "github.com" 开头（因为已限定该域名）
    matching_urls = [
        url for url in researcher.visited_urls if url.startswith("https://github.com")
    ]
    assert len(matching_urls) > 0


if __name__ == "__main__":
    pytest.main()
