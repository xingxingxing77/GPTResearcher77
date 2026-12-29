import os
import asyncio
import pytest
from gpt_researcher import GPTResearcher
from dotenv import load_dotenv
load_dotenv()

report_types = [
    "research_report",
    "custom_report",
    "subtopic_report",
    "summary_report",
    "detailed_report",
    "quick_report"
]

query = "What can you tell me about myself based on my documents?"

output_dir = "./outputs"


@pytest.mark.asyncio
@pytest.mark.parametrize("report_type", report_types)
async def test_gpt_researcher(report_type):
    if not os.path.exists(output_dir):
        os.makedirs(output_dir)

    researcher = GPTResearcher(
        query=query, report_type=report_type, report_source="documents")

    await researcher.conduct_research()
    report = await researcher.write_report()

    pdf_filename = os.path.join(output_dir, f"{report_type}.pdf")
    docx_filename = os.path.join(output_dir, f"{report_type}.docx")



if __name__ == "__main__":
    pytest.main()
