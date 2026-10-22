import os
import asyncio
import pytest
# 确保该路径正确
from gpt_researcher import GPTResearcher
from dotenv import load_dotenv
load_dotenv()

# 定义要测试的报告类型
report_types = [
    "research_report",
    "custom_report",
    "subtopic_report",
    "summary_report",
    "detailed_report",
    "quick_report"
]

# 定义用于测试的通用查询与来源
query = "What can you tell me about myself based on my documents?"

# 定义输出目录
output_dir = "./outputs"


@pytest.mark.asyncio
@pytest.mark.parametrize("report_type", report_types)
async def test_gpt_researcher(report_type):
    # 确保输出目录存在
    if not os.path.exists(output_dir):
        os.makedirs(output_dir)

    # 创建 report_source 为 "documents" 的 GPTResearcher 实例
    researcher = GPTResearcher(
        query=query, report_type=report_type, report_source="documents")

    # 执行研究并撰写报告
    await researcher.conduct_research()
    report = await researcher.write_report()

    # 定义预期的输出文件名
    pdf_filename = os.path.join(output_dir, f"{report_type}.pdf")
    docx_filename = os.path.join(output_dir, f"{report_type}.docx")

    # 检查 PDF 与 DOCX 文件是否已创建
    # assert os.path.exists(pdf_filename), f"未找到 {report_type} 的 PDF 文件"
    # assert os.path.exists(docx_filename), f"未找到 {report_type} 的 DOCX 文件"

    # 清理生成的文件（可选）
    # os.remove(pdf_filename)
    # os.remove(docx_filename)

if __name__ == "__main__":
    pytest.main()
